#!/usr/bin/env python3
"""
extract_main.py
----------------
Extract a main-text-only manuscript from a combined main+SI .tex file.

The Beamer-to-manuscript converters in this repo produce a single .tex file
containing both the main text and the Supporting Information (SI), so that
\\ref{} commands in the main text can resolve directly to SI figure/table
numbers (S1, S2, ...). At submission/revision, journals require the main text
as its own file, with the SI submitted separately.

This script takes that combined, already-compiled .tex (+ its .aux) and
writes a main-text-only manuscript to an output directory:

  - The SI is cut at a detected boundary (never touching the input file).
  - \\ref{}/\\eqref{}/\\autoref{}/\\cref{}/\\Cref{} pointing at an SI item are
    left UNCHANGED. A small block of \\label{}-reconstructions (built from
    the .aux's S1, S2, ... numbers) is inserted just before \\end{document},
    wrapped in %TC:ignore since it produces no visible text, so these \\ref{}
    commands resolve via LaTeX's normal two-pass mechanism -- no dangling
    references, and no inflation of texcount's word count.
    \\pageref{} to an SI item IS replaced with the literal page number from
    the .aux, since the SI's own page numbering doesn't exist in main.tex.
  - Each \\begin{figure}...\\end{figure} block is extracted into its own
    fig1.pdf, fig2.pdf, ... (via make_single_figure.sh) and the
    \\includegraphics path(s) in main.tex are rewritten to the bare
    "figN.pdf" filename (multi-panel figures collapse to one image,
    sized to the composite's measured width).
  - The compiled .bbl is inlined as a thebibliography environment in place
    of \\bibliography{}, and \\bibliography{}/\\bibliographystyle{} are
    commented out, so main.tex compiles with a single TeX engine and no
    bibtex (no .bib database needed on the publisher's machine).
  - Local .cls/.sty/.bst files that main.tex loads are copied into the
    output directory (looked up next to COMBINED.tex, then in this repo's
    ams/ and agu/); anything not found there is assumed installed.
  - main.tex is compiled twice in the output directory with TEXINPUTS
    unset, so a missing file fails here rather than at the publisher, and
    the log is summarized (undefined refs/citations, overfull boxes).
    The engine matches what the journal's submission system appears to
    use: xelatex for the AMS class (one AMS system PDF matched an xelatex
    build, which breaks lines differently from pdflatex; unconfirmed by
    AMS, whose template README says pdflatex), pdflatex otherwise.
    Override with --engine.
  - Build intermediates (make_single_figure.sh's main_figures.*, and
    main.aux/.out/.log) are deleted, leaving main.tex, figN.pdf, the support
    files, and main.pdf for checking. On a failed or unclean compile,
    main.log is kept.

Usage:
    python extract_main.py COMBINED.tex [COMBINED.aux] [--outdir DIR] \\
        [--no-figures] [--no-bib] [--bbl COMBINED.bbl] [--no-si] \\
        [--no-compile] [--keep-intermediates]

  COMBINED.aux defaults to <stem>.aux next to COMBINED.tex, and must be the
  .aux produced by compiling the *combined* document -- that's where the
  SI item numbers (S1, S2, ...) come from.

  --outdir defaults to <stem>_SUBMIT/.  All output (main.tex, figN.pdf, and
  make_single_figure.sh's intermediate files) is written there.  The input
  .tex (.aux, and .bbl) are never written to.

  --no-figures skips figure extraction/rewriting (SI strip + ref flattening
  only).

  --bbl defaults to <stem>.bbl next to COMBINED.tex, and must be the .bbl
  produced by running bibtex on the *combined* document.  --no-bib skips
  .bbl inlining and leaves \\bibliography{} live.

  --no-compile skips the test compile of main.tex.  --keep-intermediates
  skips deleting build intermediates.  Exit status is 1 if the test
  compile fails.
"""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
MAKE_SINGLE_FIGURE = SCRIPT_DIR / 'make_single_figure.sh'
# Where journal class files live when they aren't next to the input.
SUPPORT_SEARCH_DIRS = [SCRIPT_DIR.parent / 'ams', SCRIPT_DIR.parent / 'agu']


# ---------------------------------------------------------------------------
# SI boundary detection
# ---------------------------------------------------------------------------

# Primary: an explicit sentinel comment, emitted by the converters at the
# point where SI content begins.
_SENTINEL_RE = re.compile(r'^[ \t]*%%\s*SI_BEGIN.*$', re.MULTILINE)

# Fallback: the SI section header itself (covers hand-written combined files
# that predate the sentinel).
_SECTION_PATTERNS = [
    re.compile(r'\\section\*?\{\s*Supporting [Ii]nformation'),
    re.compile(r'\\section\*?\{\s*Supplement'),
]

# Last resort: the SI figure-numbering redefinition that both AMS and AGU
# SI sections use.
_THEFIGURE_RE = re.compile(r'\\renewcommand\\thefigure\{S\\arabic\{figure\}\}')

# texcount word-count markers. Both converters wrap the endmatter+bibliography
# +SI block in a single %TC:ignore (before the endmatter) / %TC:endignore
# (after the SI, just before \end{document}) pair -- so truncating at the SI
# boundary keeps the %TC:ignore but drops its %TC:endignore.
_TC_IGNORE_RE = re.compile(r'^[ \t]*%TC:ignore[ \t]*$', re.MULTILINE)
_TC_ENDIGNORE_RE = re.compile(r'^[ \t]*%TC:endignore[ \t]*$', re.MULTILINE)

# Page break(s) left dangling at the end of the main text once the SI is cut.
_TRAILING_PAGEBREAK_RE = re.compile(
    r'(?:\s*\\(?:clearpage|cleardoublepage|newpage)\b)+\s*\Z')


def find_si_start(text):
    """
    Return (offset, description) of the character where SI content begins,
    or (None, None) if no boundary marker is found.
    """
    m = _SENTINEL_RE.search(text)
    if m:
        return m.start(), 'sentinel (%% SI_BEGIN)'

    candidates = [m for m in (pat.search(text) for pat in _SECTION_PATTERNS) if m]
    if candidates:
        m = min(candidates, key=lambda m: m.start())
        return m.start(), 'section marker (' + m.group(0) + ')'

    m = _THEFIGURE_RE.search(text)
    if m:
        return m.start(), r'\thefigure{S\arabic{figure}} fallback'

    return None, None


def strip_si(text, si_start):
    """Return the text truncated before si_start, with a single trailing
    \\end{document} restored.

    If the truncation orphaned a %TC:ignore (its matching %TC:endignore was
    inside the removed SI), re-close it with a %TC:endignore before
    \\end{document} so texcount doesn't run off the end of the file.

    A trailing \\clearpage/\\newpage (the converters emit one just before
    %% SI_BEGIN) is dropped: it only separated main text from SI, and left in
    place it would push the SI label block (insert_si_label_block) onto an
    empty page that LaTeX never ships out, so its \\label writes never reach
    the .aux and every SI \\ref stays undefined."""
    main = _TRAILING_PAGEBREAK_RE.sub('', text[:si_start].rstrip()) + '\n'

    n_open = len(_TC_IGNORE_RE.findall(main))
    n_close = len(_TC_ENDIGNORE_RE.findall(main))
    if n_open > n_close:
        main += '%TC:endignore\n' * (n_open - n_close)

    if not re.search(r'\\end\{document\}\s*\Z', main):
        main += '\n\\end{document}\n'
    return main


# ---------------------------------------------------------------------------
# .aux parsing and \ref-family flattening
# ---------------------------------------------------------------------------

# \newlabel{label}{{ref}{page}...}  -- only ref and page are needed here.
_NEWLABEL_RE = re.compile(r'\\newlabel\{([^}]+)\}\{\{([^}]*)\}\{([^}]*)\}')


def parse_aux_labels(aux_text):
    """Parse \\newlabel entries into {label: {'ref': ..., 'page': ...}}."""
    labels = {}
    for line in aux_text.splitlines():
        m = _NEWLABEL_RE.search(line)
        if m:
            label, ref, page = m.groups()
            labels[label] = {'ref': ref, 'page': page}
    return labels


# \ref, \ref*, \eqref, \eqref*, \pageref, \pageref*, \autoref, \cref, \Cref
_REF_CMD_RE = re.compile(r'\\(ref|eqref|pageref|autoref|[Cc]ref)(\*?)\{([^}]+)\}')

# Label-name prefix -> LaTeX counter, used by build_si_label_block to guess
# which counter (\thefigure / \thetable / \theequation) a label belongs to.
_LABEL_COUNTER_PREFIXES = (
    (re.compile(r'^fig(?:ure)?:', re.IGNORECASE), 'figure'),
    (re.compile(r'^tab(?:le)?:', re.IGNORECASE), 'table'),
    (re.compile(r'^eq(?:uation)?:', re.IGNORECASE), 'equation'),
)


def _guess_counter(label):
    for pat, counter in _LABEL_COUNTER_PREFIXES:
        if pat.match(label):
            return counter
    return None


def flatten_refs(text, aux_labels):
    """
    \\ref{}/\\eqref{}/\\autoref{}/\\cref{}/\\Cref{} commands pointing at an SI
    label (an .aux \\newlabel whose ref text starts with "S") are left
    UNCHANGED -- build_si_label_block() reconstructs the label at the end of
    main.tex so LaTeX's normal two-pass \\ref resolution fills them in (0
    words in texcount, same as any other \\ref).

    \\pageref{} to an SI label IS flattened to the literal page number from
    the .aux: the SI's own page numbering (\\setcounter{page}{1}) doesn't
    exist in the SI-stripped main.tex, so there's no label to reconstruct.

    Returns (new_text, si_labels_used, n_pagerefs, warnings), where
    si_labels_used is {label: {'ref': ..., 'needs_noun': bool}} for
    build_si_label_block().
    """
    si_labels = {label: info for label, info in aux_labels.items()
                  if info['ref'].startswith('S')}

    si_labels_used = {}
    n_pagerefs = 0
    warnings = []
    missing_warned = set()

    def repl(m):
        nonlocal n_pagerefs
        cmd, star, label_group = m.groups()

        # \pageref{} doesn't support cleveref's comma-joined multi-label
        # syntax in standard LaTeX -- treat the whole group as one label.
        if cmd == 'pageref':
            label = label_group
            if label not in si_labels:
                if label not in aux_labels and label not in missing_warned:
                    missing_warned.add(label)
                    warnings.append(
                        f"label '{label}' not found in .aux "
                        "(stale .aux? \\ref will render as ??)")
                return m.group(0)
            n_pagerefs += 1
            return si_labels[label]['page']

        # \ref{}/\eqref{}/\autoref{}/\cref{}/\Cref{} may cite several labels
        # at once, e.g. \Cref{fig:si1,fig:si2}; resolve each independently.
        for label in label_group.split(','):
            if label not in si_labels:
                if label not in aux_labels and label not in missing_warned:
                    missing_warned.add(label)
                    warnings.append(
                        f"label '{label}' not found in .aux "
                        "(stale .aux? \\ref will render as ??)")
                continue
            info = si_labels[label]
            entry = si_labels_used.setdefault(
                label, {'ref': info['ref'], 'needs_noun': False})
            if cmd in ('autoref', 'cref', 'Cref'):
                entry['needs_noun'] = True
        return m.group(0)

    new_text = _REF_CMD_RE.sub(repl, text)
    return new_text, si_labels_used, n_pagerefs, warnings


def build_si_label_block(si_labels_used):
    """
    Return (block, warnings): a %TC:ignore-wrapped block of invisible
    \\label{} reconstructions, one per entry in si_labels_used, so
    \\ref{}/\\eqref{}/\\autoref{}/\\cref{}/\\Cref{} commands left unchanged
    by flatten_refs resolve correctly (via LaTeX's normal two-pass \\ref
    mechanism) once the SI -- and its labels -- are gone from main.tex.

    The block produces no visible output, so wrapping it in %TC:ignore is
    accurate (zero words of manuscript text), not a workaround.

    For labels whose counter can be guessed from a fig:/tab:/eq: prefix
    (_guess_counter), \\refstepcounter is used so \\autoref/\\cref/\\Cref
    also print the right noun. For other labels, only \\@currentlabel is
    set directly -- \\ref/\\eqref still resolve, but if \\autoref/\\cref/
    \\Cref was used on that label a warning is emitted (noun may be wrong).

    Returns ('', []) if si_labels_used is empty.
    """
    if not si_labels_used:
        return '', []

    warnings = []
    lines = ['%TC:ignore']
    for label, info in si_labels_used.items():
        ref = info['ref']
        counter = _guess_counter(label)
        if counter:
            lines.append(
                r'{\renewcommand\the' + counter + '{' + ref + '}'
                r'\refstepcounter{' + counter + '}'
                r'\label{' + label + '}}')
        else:
            lines.append(r'{\def\@currentlabel{' + ref + r'}\label{' + label + '}}')
            if info['needs_noun']:
                warnings.append(
                    f"label '{label}' is used with \\autoref/\\cref/\\Cref "
                    "but its type (figure/table/equation) couldn't be "
                    "guessed from its name (expected a fig:/tab:/eq: "
                    f"prefix); \\ref will resolve to '{ref}' but the "
                    "printed noun may be missing or wrong -- fix by hand.")
    lines.append('%TC:endignore')
    return '\n'.join(lines) + '\n', warnings


def insert_si_label_block(text, si_labels_used):
    """
    Insert build_si_label_block(si_labels_used) immediately before the
    trailing \\end{document} (strip_si guarantees exactly one, at the end).

    Returns (new_text, warnings); (text, []) unchanged if si_labels_used is
    empty.
    """
    block, warnings = build_si_label_block(si_labels_used)
    if not block:
        return text, warnings
    new_text, n = re.subn(r'\\end\{document\}\s*\Z',
                           lambda m: block + m.group(0), text)
    if n == 0:
        sys.exit(r'Could not find \end{document} to insert the SI label '
                 'reconstruction block.')
    return new_text, warnings


# ---------------------------------------------------------------------------
# Figure extraction and \includegraphics rewriting
# ---------------------------------------------------------------------------

_FIGURE_ENV_RE = re.compile(r'\\begin\{figure\}.*?\\end\{figure\}', re.DOTALL)
_INCLUDEGRAPHICS_RE = re.compile(r'\\includegraphics(\[[^\]]*\])?\{[^}]*\}')
_INCLUDEGRAPHICS_PATH_RE = re.compile(
    r'(\\includegraphics(?:\[[^\]]*\])?\{)([^}]+)(\})')


def rebase_graphics_paths(text, src_dir, outdir):
    """
    Rewrite relative \\includegraphics paths (which resolve against src_dir,
    where the combined .tex compiles) so they resolve from outdir instead.
    Absolute paths are left unchanged.

    Returns (new_text, n_rebased).
    """
    n_rebased = 0

    def repl(m):
        nonlocal n_rebased
        path = m.group(2).strip()
        if Path(path).is_absolute():
            return m.group(0)
        new_path = os.path.relpath(src_dir / path, outdir)
        if new_path == path:
            return m.group(0)
        n_rebased += 1
        return m.group(1) + new_path + m.group(3)

    return _INCLUDEGRAPHICS_PATH_RE.sub(repl, text), n_rebased


_TABLE_ENV_RE = re.compile(r'\\begin\{(table\*?)\}.*?\\end\{\1\}', re.DOTALL)
_INPUT_CMD_RE = re.compile(r'\\input\s*\{([^{}]+)\}')


def inline_table_inputs(text, src_dir):
    """
    Replace each live \\input{file} inside a table float with the file's
    contents, so main.tex freezes the generated table at submission (as
    figures are frozen into figN.pdf). The file resolves against src_dir,
    trying the name as given and then with .tex appended. \\input outside a
    table float, or commented out, is left alone.

    Returns (new_text, n_inlined, missing); missing lists files not found,
    whose \\input is left in place for the test compile to report.
    """
    n_inlined = 0
    missing = []

    def repl_env(env_m):
        nonlocal n_inlined
        env = env_m.group(0)
        if _is_commented(text, env_m.start()):
            return env

        def repl_input(m):
            nonlocal n_inlined
            if _is_commented(env, m.start()):
                return m.group(0)
            name = m.group(1).strip()
            path = Path(src_dir) / name
            src = next((p for p in (path, Path(str(path) + '.tex'))
                        if p.is_file()), None)
            if src is None:
                missing.append(name)
                return m.group(0)
            n_inlined += 1
            return src.read_text(encoding='utf-8').strip()

        return _INPUT_CMD_RE.sub(repl_input, env)

    return _TABLE_ENV_RE.sub(repl_env, text), n_inlined, missing


def _is_commented(text, pos):
    """True if position `pos` is preceded on its line by an unescaped '%'
    (i.e. `pos` falls inside a LaTeX comment)."""
    line_start = text.rfind('\n', 0, pos) + 1
    line_prefix = text[line_start:pos]
    i = 0
    while True:
        idx = line_prefix.find('%', i)
        if idx == -1:
            return False
        nbs = 0
        j = idx - 1
        while j >= 0 and line_prefix[j] == '\\':
            nbs += 1
            j -= 1
        if nbs % 2 == 0:
            return True
        i = idx + 1


_TODO_RE = re.compile(r'\\(?:TODO|todo)(?![A-Za-z@])')


def find_todos(text):
    """Line numbers (1-based) of live \\TODO / \\todo uses after
    \\begin{document} -- the definition in the preamble doesn't count, and
    neither does a use inside a % comment."""
    body_start = text.find(r'\begin{document}')
    body_start = 0 if body_start == -1 else body_start
    return [text.count('\n', 0, m.start()) + 1
            for m in _TODO_RE.finditer(text, body_start)
            if not _is_commented(text, m.start())]


def _live_figure_envs(text):
    """Iterate \\begin{figure}...\\end{figure} blocks, in document order,
    skipping any whose \\begin{figure} is commented out (e.g. leftover
    template boilerplate like '% \\begin{figure}...% \\end{figure}')."""
    for m in _FIGURE_ENV_RE.finditer(text):
        if not _is_commented(text, m.start()):
            yield m


def count_figure_envs(text):
    """Count live (non-commented) \\begin{figure}...\\end{figure} blocks --
    one per page produced by make_single_figure.sh's harness."""
    return sum(1 for _ in _live_figure_envs(text))


# make_single_figure.sh's harness: letter paper with 1in margins, so
# \textwidth = 6.5in = 468bp; pdfcrop --margins 1 adds 1bp on each side.
HARNESS_TEXTWIDTH_BP = 6.5 * 72
PDFCROP_MARGIN_BP = 1
# Side-by-side panels are conventionally sized just under half/third of the
# line (0.49, 0.32) only to keep them on one line; the composite has no line
# to break, so a near-full-width composite is snapped to \linewidth.
SNAP_TO_LINEWIDTH = 0.95


def pdf_width_bp(pdf_path):
    """Page width of a single-page PDF in bp (via pdfinfo), or None if it
    can't be determined."""
    try:
        out = subprocess.run(['pdfinfo', str(pdf_path)], capture_output=True,
                             text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    m = re.search(r'^Page size:\s*([\d.]+)\s*x', out, re.MULTILINE)
    return float(m.group(1)) if m else None


def composite_width_fraction(pdf_path):
    """Width of a cropped composite figN.pdf as a fraction of the harness
    \\textwidth (rounded to 2 decimals, capped at 1), or None if unknown."""
    w = pdf_width_bp(pdf_path)
    if w is None:
        return None
    frac = (w - 2 * PDFCROP_MARGIN_BP) / HARNESS_TEXTWIDTH_BP
    return 1.0 if frac >= SNAP_TO_LINEWIDTH else round(frac, 2)


def rewrite_figure_includes(text, fig_dir=None):
    """
    Within each \\begin{figure}...\\end{figure} block, in document order,
    replace the first \\includegraphics{...}'s path with a bare 'figN.pdf'
    (N = 1-based position among figure environments, matching the page
    order make_single_figure.sh produces).

    Single-panel figures keep their [options]: figN.pdf is the same image,
    cropped. Multi-panel figures (2+ \\includegraphics in one block) collapse
    to one include of the composite; the per-panel options (e.g.
    width=0.49\\linewidth) don't describe the composite, so they are
    replaced by width=F\\linewidth, F = the cropped composite's width over
    the harness \\textwidth (read from fig_dir/figN.pdf; \\linewidth if that
    can't be measured). Lines left empty by removing the extra includes are
    dropped.

    Returns (new_text, n_figs).
    """
    out_parts = []
    last_end = 0
    n = 0
    for m in _live_figure_envs(text):
        out_parts.append(text[last_end:m.start()])
        n += 1
        block = m.group(0)
        matches = list(_INCLUDEGRAPHICS_RE.finditer(block))
        if len(matches) > 1:
            frac = (composite_width_fraction(Path(fig_dir) / f'fig{n}.pdf')
                    if fig_dir is not None else None)
            if frac is None:
                print(f'Warning: could not measure fig{n}.pdf; using '
                      r'width=\linewidth for the multi-panel composite.',
                      file=sys.stderr)
                frac = 1.0
            width = r'\linewidth' if frac >= 1.0 else f'{frac:g}' + r'\linewidth'
            first_opts = '[width=' + width + ']'
        for im in reversed(matches):
            if im is matches[0]:
                opts = first_opts if len(matches) > 1 else (im.group(1) or '')
                repl = r'\includegraphics' + opts + '{fig' + str(n) + '.pdf}'
                block = block[:im.start()] + repl + block[im.end():]
            else:
                # Remove the include; drop its line too if nothing else is on it.
                ls = block.rfind('\n', 0, im.start()) + 1
                le = block.find('\n', im.end())
                le = len(block) if le == -1 else le
                if (block[ls:im.start()] + block[im.end():le]).strip() == '':
                    block = block[:ls] + block[le + 1:]
                else:
                    block = block[:im.start()] + block[im.end():]
        out_parts.append(block)
        last_end = m.end()
    out_parts.append(text[last_end:])
    return ''.join(out_parts), n


def make_single_figures(main_tex_path, n_figs):
    """Run make_single_figure.sh on main_tex_path (in its own directory),
    producing fig1.pdf, fig2.pdf, ... beside it. n_figs is passed explicitly
    so the script and count_figure_envs can never disagree on the count."""
    result = subprocess.run(
        ['bash', str(MAKE_SINGLE_FIGURE.resolve()), main_tex_path.name,
         str(n_figs)],
        cwd=main_tex_path.parent,
    )
    if result.returncode != 0:
        sys.exit(f'make_single_figure.sh failed (exit {result.returncode})')


# ---------------------------------------------------------------------------
# Bibliography inlining
# ---------------------------------------------------------------------------

# Line-anchored so a leading '%' (already-commented line) breaks the '^[ \t]*\'
# anchor and is skipped.
_BIBLIOGRAPHY_RE = re.compile(r'^([ \t]*)(\\bibliography\{[^}]*\})', re.MULTILINE)
_BIBSTYLE_RE = re.compile(r'^([ \t]*)(\\bibliographystyle\{[^}]*\})', re.MULTILINE)


def inline_bbl(text, bbl_text):
    """
    Replace the first live \\bibliography{...} with the inlined contents of
    bbl_text (a compiled .bbl, i.e. a thebibliography environment), preceded
    by the commented-out \\bibliography{...} line. Also comments out the
    first live \\bibliographystyle{...}, if present.

    Returns (new_text, status), where status is 'inlined' or
    'no-bibliography' (no live \\bibliography{} found; text is unchanged).
    """
    if not _BIBLIOGRAPHY_RE.search(text):
        return text, 'no-bibliography'

    text = _BIBSTYLE_RE.sub(r'\1%\2', text, count=1)

    def repl(m):
        indent, cmd = m.groups()
        return f'{indent}%{cmd}\n\n{bbl_text.strip()}\n'

    text = _BIBLIOGRAPHY_RE.sub(repl, text, count=1)
    return text, 'inlined'


# ---------------------------------------------------------------------------
# Support files, test compile, cleanup
# ---------------------------------------------------------------------------

_COMMENT_RE = re.compile(r'(?<!\\)%.*')
_DOCUMENTCLASS_RE = re.compile(r'\\documentclass\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}')
_USEPACKAGE_RE = re.compile(r'\\(?:usepackage|RequirePackage)\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}')
_LIVE_BIBSTYLE_RE = re.compile(r'\\bibliographystyle\s*\{([^}]+)\}')


def support_file_names(text):
    """
    Return (class_file, other_files): the .cls named by \\documentclass, and
    the .sty/.bst files named by live \\usepackage/\\RequirePackage and
    \\bibliographystyle commands, in order of appearance. Commented-out
    commands are ignored, so a \\bibliographystyle commented out by
    inline_bbl doesn't pull in its .bst.
    """
    live = _COMMENT_RE.sub('', text)
    m = _DOCUMENTCLASS_RE.search(live)
    class_file = m.group(1).strip() + '.cls' if m else None
    others = []
    for m in _USEPACKAGE_RE.finditer(live):
        others += [p.strip() + '.sty' for p in m.group(1).split(',') if p.strip()]
    for m in _LIVE_BIBSTYLE_RE.finditer(live):
        others.append(m.group(1).strip() + '.bst')
    return class_file, list(dict.fromkeys(others))


def copy_support_files(text, src_dir, outdir, search_dirs=SUPPORT_SEARCH_DIRS):
    """
    Copy each local file main.tex loads (support_file_names) into outdir,
    taking the first hit from src_dir, then search_dirs. Files found in
    none of them are assumed to be part of the TeX installation.

    Returns (copied, class_missing): copied is [(name, source_path), ...];
    class_missing is the .cls name if the class wasn't found locally (it may
    still be installed -- the test compile will tell), else None.
    """
    class_file, others = support_file_names(text)
    copied = []
    class_missing = None
    for name in ([class_file] if class_file else []) + others:
        src = next((d / name for d in [src_dir, *search_dirs]
                    if (d / name).is_file()), None)
        if src is None:
            if name == class_file:
                class_missing = name
            continue
        dest = outdir / name
        if not (dest.exists() and dest.resolve() == src.resolve()):
            shutil.copy2(src, dest)
        copied.append((name, src))
    return copied, class_missing


_UNDEF_REF_RE = re.compile(r"Reference [`']([^']+)' on page \S+ undefined")
_UNDEF_CITE_RE = re.compile(r"Citation [`']([^']+)' on page \S+ undefined")
_RERUN_RE = re.compile(r'Rerun to get|Label\(s\) may have changed')
_OVERFULL_RE = re.compile(r'^Overfull \\hbox', re.MULTILINE)
_PAGES_RE = re.compile(r'Output written on \S+ \((\d+) pages?')
_TEX_ERROR_RE = re.compile(r'^!.*(?:\n.*){0,2}', re.MULTILINE)


def summarize_log(log_text):
    """Pull the submission-relevant facts out of a pdflatex/xelatex .log."""
    m = _PAGES_RE.search(log_text)
    return {
        'pages': int(m.group(1)) if m else None,
        'undefined_refs': list(dict.fromkeys(_UNDEF_REF_RE.findall(log_text))),
        'undefined_cites': list(dict.fromkeys(_UNDEF_CITE_RE.findall(log_text))),
        'rerun': bool(_RERUN_RE.search(log_text)),
        'overfull': len(_OVERFULL_RE.findall(log_text)),
        'errors': _TEX_ERROR_RE.findall(log_text),
    }


MAX_PASSES = 4

# Engine each journal's submission system appears to compile with. AMS
# (Editorial Manager) built JAMC-D-26-0206_R1 with XeLaTeX: its system PDF
# matched a local xelatex build line for line and differed from pdflatex by
# up to 3 line numbers (2026-11-05). UNCONFIRMED: AMS documents nothing
# about XeLaTeX, its template README says pdflatex, and this may be a
# mistake on their side; AMS was emailed 2026-11-05. Revisit when they
# reply. Unlisted classes (AGU included, not yet checked) fall back to
# pdflatex.
ENGINE_BY_CLASS_PREFIX = (('ametsoc', 'xelatex'),)
DEFAULT_ENGINE = 'pdflatex'


def choose_engine(text):
    """Engine for the test compile, from main.tex's \\documentclass."""
    class_file, _ = support_file_names(text)
    if class_file:
        for prefix, engine in ENGINE_BY_CLASS_PREFIX:
            if class_file.startswith(prefix):
                return engine
    return DEFAULT_ENGINE


def compile_main(out_tex, engine=DEFAULT_ENGINE):
    """
    Run engine (pdflatex or xelatex) on out_tex in its own directory, with TEXINPUTS unset so
    only files in the output directory (plus the TeX installation) are
    found -- the same situation as the publisher's flat folder.

    At least two passes (the SI label block resolves on the second, spec
    §4.5), then more while LaTeX asks for a rerun, up to MAX_PASSES. A third
    pass is normal: citations print as '?' on the first pass, so filling
    them in on the second moves floats and changes label page numbers.

    Returns (ok, summary, n_passes): ok is False if the engine failed;
    summary is summarize_log() of the final pass, or None if no log was
    written.
    """
    env = os.environ.copy()
    env.pop('TEXINPUTS', None)
    env['max_print_line'] = '10000'  # unwrapped log lines, for the regexes
    cmd = [engine, '-interaction=nonstopmode', '-halt-on-error', out_tex.name]
    log = out_tex.with_suffix('.log')
    ok = True
    summary = None
    n_passes = 0
    while n_passes < MAX_PASSES:
        try:
            result = subprocess.run(cmd, cwd=out_tex.parent, env=env,
                                    capture_output=True)
        except FileNotFoundError:
            sys.exit(f'{engine} not found on PATH; rerun with --no-compile.')
        n_passes += 1
        summary = (summarize_log(log.read_text(encoding='utf-8', errors='replace'))
                   if log.exists() else None)
        if result.returncode != 0:
            ok = False
            break
        if n_passes >= 2 and not (summary and summary['rerun']):
            break
    return ok, summary, n_passes


def prune_intermediates(outdir, keep_log):
    """Delete build intermediates from outdir: make_single_figure.sh's
    main_figures.* and the engine's main.aux/.out (and main.log unless
    keep_log). Only these known names are touched. Returns the names
    removed."""
    names = [f'main_figures.{ext}' for ext in ('tex', 'pdf', 'log', 'aux')]
    names += ['main.aux', 'main.out'] + ([] if keep_log else ['main.log'])
    removed = []
    for name in names:
        p = outdir / name
        if p.is_file():
            p.unlink()
            removed.append(name)
    return removed


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def extract_main(combined_tex, aux_path=None, bbl_path=None, outdir=None,
                  make_figures=True, inline_bib=True, no_si=False,
                  compile_pdf=True, keep_intermediates=False, engine='auto',
                  allow_todo=False):
    """
    Write a main-text-only manuscript derived from combined_tex into outdir.

    combined_tex : path to the combined main+SI .tex (read-only)
    aux_path     : path to the combined document's .aux (default:
                   combined_tex with .aux suffix); used to flatten SI refs
    bbl_path     : path to the combined document's .bbl (default:
                   combined_tex with .bbl suffix); inlined in place of
                   \\bibliography{} if inline_bib is True
    outdir       : output directory (default: <combined_tex stem>_SUBMIT/)
    make_figures : if True, run make_single_figure.sh and rewrite
                   \\includegraphics to figN.pdf
    inline_bib   : if True, inline the .bbl and comment out
                   \\bibliography{}/\\bibliographystyle{}
    no_si        : the manuscript has no SI -- skip boundary detection and
                   SI stripping, but still do the submission packaging
                   (figure extraction, .bbl inlining, path rebasing)
    compile_pdf  : if True, test-compile main.tex in outdir (compile_main)
                   and exit with status 1 if that fails
    keep_intermediates : if True, skip prune_intermediates
    engine       : 'pdflatex', 'xelatex', or 'auto' (choose_engine: the
                   journal submission system's engine for this class)
    allow_todo   : if False (default), abort before writing anything when the
                   main text still has live \\TODO{}/\\todo{} uses

    Returns the path to the written main.tex.
    """
    combined_tex = Path(combined_tex)
    if not combined_tex.exists():
        sys.exit(f'Input not found: {combined_tex}')

    aux_path = Path(aux_path) if aux_path else combined_tex.with_suffix('.aux')
    bbl_path = Path(bbl_path) if bbl_path else combined_tex.with_suffix('.bbl')
    outdir = Path(outdir) if outdir else combined_tex.parent / f'{combined_tex.stem}_SUBMIT'
    out_tex = outdir / 'main.tex'

    if out_tex.resolve() == combined_tex.resolve():
        sys.exit('Refusing to write main.tex over the input file '
                 f'({combined_tex}); choose a different --outdir.')

    input_bytes = combined_tex.read_bytes()
    input_hash = hashlib.sha256(input_bytes).hexdigest()
    text = input_bytes.decode('utf-8')

    if no_si:
        print('SI stripping skipped (--no-si)')
        main_text = text
    else:
        si_start, how = find_si_start(text)
        if si_start is None:
            sys.exit(
                'Could not locate the SI boundary: no %% SI_BEGIN sentinel, '
                'no \\section*{Supporting Information.../\\section{Supplement...} '
                'header, and no \\renewcommand\\thefigure{S\\arabic{figure}}. '
                'If the manuscript has no SI, rerun with --no-si. '
                'Aborting -- nothing written.')
        print(f'SI boundary found via {how}')
        main_text = strip_si(text, si_start)

    todo_lines = find_todos(main_text)
    if todo_lines:
        where = ', '.join(map(str, todo_lines[:10])) + (' ...' if len(todo_lines) > 10 else '')
        msg = (f'{len(todo_lines)} \\TODO{{}} remain in the main text '
               f'(input line(s) {where})')
        if not allow_todo:
            sys.exit(f'FAIL: {msg}. Resolve them, or rerun with --allow-todo '
                     'for a preview build. Aborting -- nothing written.')
        print(f'Warning: {msg}; continuing (--allow-todo).', file=sys.stderr)

    if aux_path.exists():
        aux_labels = parse_aux_labels(aux_path.read_text(encoding='utf-8'))
    else:
        aux_labels = {}
        print(f'Warning: .aux not found ({aux_path}); SI \\ref{{}}s will not '
              'be flattened and will render as ?? if referenced.',
              file=sys.stderr)

    main_text, si_labels_used, n_pagerefs, warnings = flatten_refs(main_text, aux_labels)
    for w in warnings:
        print(f'Warning: {w}', file=sys.stderr)

    if inline_bib:
        if bbl_path.exists():
            main_text, bib_status = inline_bbl(main_text, bbl_path.read_text(encoding='utf-8'))
            if bib_status == 'inlined':
                print(f'Inlined {bbl_path} '
                      r'(\bibliography{}/\bibliographystyle{} commented out)')
            else:
                print(f'Warning: no \\bibliography{{}} found in main text; '
                      f'{bbl_path} not inlined.', file=sys.stderr)
        else:
            print(f'Warning: .bbl not found ({bbl_path}); '
                  r'\bibliography{} left live -- main.tex will need bibtex '
                  'to compile.', file=sys.stderr)

    main_text, label_warnings = insert_si_label_block(main_text, si_labels_used)
    for w in label_warnings:
        print(f'Warning: {w}', file=sys.stderr)

    # Relative graphics paths resolve against the combined .tex's directory;
    # main.tex lives in outdir, so rebase them or neither the figure-harness
    # compile nor main.tex itself would find the graphics.
    if outdir.resolve() != combined_tex.parent.resolve():
        main_text, n_rebased = rebase_graphics_paths(
            main_text, combined_tex.parent, outdir)
        if n_rebased:
            print(f'Rebased {n_rebased} relative \\includegraphics path(s) '
                  f'to resolve from {outdir}/')

    # \input-ed tables are frozen here: a submission is a snapshot, and
    # main.tex compiles in outdir, where the table files don't exist.
    main_text, n_inlined, missing_tables = inline_table_inputs(
        main_text, combined_tex.parent)
    if n_inlined:
        print(f'Inlined {n_inlined} \\input table(s) into main.tex')
    for name in missing_tables:
        print(f'Warning: \\input table file not found: {name} '
              f'(left as \\input)', file=sys.stderr)

    outdir.mkdir(parents=True, exist_ok=True)
    out_tex.write_text(main_text, encoding='utf-8')
    print(f'Wrote {out_tex} ({len(si_labels_used)} SI ref(s) preserved via '
          f'reconstructed \\label, {n_pagerefs} \\pageref flattened)')

    if make_figures:
        n_figs = count_figure_envs(main_text)
        if n_figs == 0:
            print('No figure environments found; skipping figure extraction.')
        else:
            make_single_figures(out_tex, n_figs)
            final_text, n_rewritten = rewrite_figure_includes(
                out_tex.read_text(encoding='utf-8'), fig_dir=out_tex.parent)
            out_tex.write_text(final_text, encoding='utf-8')
            print(f'Generated fig1.pdf ... fig{n_figs}.pdf '
                  f'({n_rewritten} figure environment(s) rewritten)')

    final_text = out_tex.read_text(encoding='utf-8')
    copied, class_missing = copy_support_files(final_text, combined_tex.parent, outdir)
    for name, src in copied:
        print(f'Copied {name} (from {src.parent.resolve()})')
    if class_missing:
        print(f'Note: {class_missing} not found next to the input or in '
              f'{SCRIPT_DIR.parent}/ams|agu; assuming it is installed.')

    compile_failed = False
    clean = True
    if compile_pdf:
        if engine == 'auto':
            engine = choose_engine(final_text)
        ok, summary, n_passes = compile_main(out_tex, engine)
        if not ok:
            compile_failed, clean = True, False
            print(f'ERROR: test compile of {out_tex} failed on {engine} pass '
                  f'{n_passes} (TEXINPUTS unset):', file=sys.stderr)
            for err in (summary or {}).get('errors', [])[:3]:
                print('  ' + err.replace('\n', '\n  '), file=sys.stderr)
            print(f'  Full log: {out_tex.with_suffix(".log")}', file=sys.stderr)
        elif summary is None:
            print(f'Warning: {engine} succeeded but wrote no main.log; '
                  'compile not checked.', file=sys.stderr)
        else:
            problems = []
            if summary['undefined_refs']:
                problems.append('undefined reference(s): '
                                + ', '.join(summary['undefined_refs']))
            if summary['undefined_cites']:
                cite_note = (' (\\bibliography{} is live -- run bibtex)'
                             if _BIBLIOGRAPHY_RE.search(final_text) else '')
                problems.append('undefined citation(s): '
                                + ', '.join(summary['undefined_cites']) + cite_note)
            if summary['rerun']:
                problems.append(f'LaTeX still asks for a rerun after {n_passes} passes')
            clean = not problems
            print(f'Compiled main.pdf with {engine} ({summary["pages"]} pages, '
                  f'{n_passes} passes, TEXINPUTS unset): '
                  f'{len(summary["undefined_refs"])} undefined ref(s), '
                  f'{len(summary["undefined_cites"])} undefined citation(s), '
                  f'{summary["overfull"]} overfull \\hbox(es)')
            for p in problems:
                print(f'Warning: {p}', file=sys.stderr)
            if not clean:
                print(f'  main.log kept: {out_tex.with_suffix(".log")}', file=sys.stderr)

    if not keep_intermediates:
        removed = prune_intermediates(outdir, keep_log=not clean)
        if removed:
            print(f'Removed intermediates: {" ".join(removed)}')

    # Never-overwrite-input invariant.
    if hashlib.sha256(combined_tex.read_bytes()).hexdigest() != input_hash:
        sys.exit(f'ERROR: input file {combined_tex} was modified during '
                 'extraction. This should never happen.')

    if compile_failed:
        sys.exit(1)

    return out_tex


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('combined_tex', help='Combined main+SI .tex (read-only)')
    parser.add_argument('combined_aux', nargs='?',
                         help='Combined document .aux (default: <stem>.aux)')
    parser.add_argument('--outdir', help='Output directory (default: <stem>_SUBMIT/)')
    parser.add_argument('--no-figures', action='store_true',
                         help='Skip figure extraction and \\includegraphics rewriting')
    parser.add_argument('--bbl', help='Combined document .bbl (default: <stem>.bbl)')
    parser.add_argument('--no-bib', action='store_true',
                         help='Skip .bbl inlining; leave \\bibliography{} live')
    parser.add_argument('--no-si', action='store_true',
                         help='Manuscript has no SI: skip boundary detection '
                              'and SI stripping, do the rest of the packaging')
    parser.add_argument('--no-compile', action='store_true',
                         help='Skip the test compile of main.tex')
    parser.add_argument('--keep-intermediates', action='store_true',
                         help='Keep main_figures.* and main.aux/.out/.log')
    parser.add_argument('--engine', choices=('auto', 'pdflatex', 'xelatex'),
                         default='auto',
                         help='TeX engine for the test compile (default auto: '
                              'xelatex for the AMS class, which matched one AMS '
                              'system PDF but is unconfirmed by AMS; pdflatex '
                              'otherwise)')
    parser.add_argument('--allow-todo', action='store_true',
                         help='Build even if \\TODO{} uses remain in the main '
                              'text (preview only; not for submission)')
    args = parser.parse_args()

    suffix = Path(args.combined_tex).suffix.lower()
    if suffix != '.tex':
        hint = (' (to split a PDF into main and SI, use split_pdf.py)'
                if suffix == '.pdf' else '')
        sys.exit(f'FAIL: expected the combined .tex file, got '
                 f'{args.combined_tex}{hint}')

    extract_main(args.combined_tex, args.combined_aux, args.bbl, args.outdir,
                  make_figures=not args.no_figures,
                  inline_bib=not args.no_bib,
                  no_si=args.no_si,
                  compile_pdf=not args.no_compile,
                  keep_intermediates=args.keep_intermediates,
                  engine=args.engine,
                  allow_todo=args.allow_todo)


if __name__ == '__main__':
    main()
