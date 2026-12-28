#!/usr/bin/env python3
"""
beamer_to_agu.py
----------------
Convert a Beamer slide deck (.tex) to an AGU journal manuscript skeleton
(documentclass{agujournal2019}).

Usage:
    python beamer_to_agu.py slides.tex [output.tex]

If no output file is given, writes to <input_stem>_agu.tex.
"""

import re
import string
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from beamer_common import (
    _parse_inst_blocks,
    _extract_preamble_arg,
    _abbreviate_name,
    _extract_bib_file,
    passthrough_preamble_block,
    preprocess_body,
    build_event_list,
    extract_abstract,
    extract_appendix,
    extract_email,
    extract_key_points,
    extract_plain_language_summary,
    extract_sentinel_block,
    is_si_section,
    strip_frame_wrappers,
    assemble_body,
    transform_content,
)

_KP_DEFAULTS = [
    'Key point 1 here (under 140 characters)',
    'Key point 2 here (under 140 characters)',
    'Key point 3 here (under 140 characters)',
]


# ---------------------------------------------------------------------------
# AGU-specific: author/affiliation parsing
# ---------------------------------------------------------------------------

def _parse_authors_affiliations_agu(src):
    """
    Parse beamer \\author{} and \\institute{} into AGU-ready structures.

    AGU uses numeric \\affil{N} (not letter-based like AMS), so \\inst{N}
    numbers map directly (\\inst{1,2} -> \\affil{1,2}).

    Returns:
      authors_block      : \\authors{...} string
      affiliation_lines  : list of \\affiliation{N}{text} strings
      corresponding      : (full_name, abbreviated_name) for first author
    """
    parsed, inst_map, inst_nums = _parse_inst_blocks(src)

    if not inst_nums:
        # No \inst{} markup: every author shares the single \institute{}
        # (Beamer semantics). Placeholder only when \institute{} is absent too.
        inst_nums = [1]
        inst_map.setdefault(1, 'Department, Institution, City, Country')
        parsed = [(name, [1]) for name, _ in parsed]

    author_parts = []
    for name, nums in parsed:
        marker = ','.join(str(n) for n in nums or inst_nums[:1])
        author_parts.append(name + r'\affil{' + marker + '}')

    if len(author_parts) == 1:
        authors_block = r'\authors{' + author_parts[0] + '}'
    elif len(author_parts) == 2:
        authors_block = (r'\authors{' + author_parts[0] + ' and ' +
                         author_parts[1] + '}')
    else:
        authors_block = (r'\authors{' + ', '.join(author_parts[:-1]) +
                         ', and ' + author_parts[-1] + '}')

    affiliation_lines = []
    for num in inst_nums:
        text = inst_map.get(num, 'Department, Institution, City, Country')
        affiliation_lines.append(r'\affiliation{' + str(num) + '}{' + text + '}')

    first_name = parsed[0][0] if parsed else 'First Last'
    corresponding = (first_name, _abbreviate_name(first_name))

    return authors_block, affiliation_lines, corresponding


# ---------------------------------------------------------------------------
# AGU-specific: citation remapping (natbib -> apacite)
# ---------------------------------------------------------------------------

def _remap_citations_to_apacite(text):
    r"""
    Convert natbib citation commands to apacite equivalents required by AGU.

    Mappings:
      \citet{key}               -> \citeA{key}
      \citet[post]{key}         -> \citeA[post]{key}   (approximate)
      \citep{key}               -> \cite{key}
      \citep[post]{key}         -> \cite[post]{key}
      \citep[pre][post]{key}    -> \cite<pre>[post]{key}
      \citealp{key}             -> \citeNP{key}         (no parentheses)
      \citealp[post]{key}       -> \citeNP[post]{key}
      \citealp[pre][post]{key}  -> \citeNP<pre>[post]{key}
      \citeauthor{key}          -> \citeauthor{key}    (unchanged; apacite has it)
      \citeyear{key}            -> \citeyearNP{key}    (apacite's \citeyear adds parentheses)
    """
    # \citet[pre][post]{key} -> \citeA<pre>[post]{key} or \citeA[post]{key}
    def _citet_two_args(m):
        pre, post = m.group(1), m.group(2)
        if pre.strip():
            return r'\citeA<' + pre + '>[' + post + ']{'
        else:
            return r'\citeA[' + post + ']{'
    text = re.sub(r'\\citet\[([^\]]*)\]\[([^\]]*)\]\{', _citet_two_args, text)
    # \citet[post]{key} -> \citeA[post]{key}  (one optional arg)
    text = re.sub(r'\\citet\[([^\]]*)\]\{', r'\\citeA[\1]{', text)
    # \citet{key} -> \citeA{key}
    text = re.sub(r'\\citet\{', r'\\citeA{', text)

    # \citep[pre][post]{key} -> \cite<pre>[post]{key}  (two optional args)
    text = re.sub(r'\\citep\[([^\]]*)\]\[([^\]]*)\]\{', r'\\cite<\1>[\2]{', text)
    # \citep[post]{key} -> \cite[post]{key}  (one optional arg)
    text = re.sub(r'\\citep\[([^\]]*)\]\{', r'\\cite[\1]{', text)
    # \citep{key} -> \cite{key}
    text = re.sub(r'\\citep\{', r'\\cite{', text)

    # \citealp -> \citeNP  (apacite's no-parentheses form: "Author, Year")
    text = re.sub(r'\\citealp\[([^\]]*)\]\[([^\]]*)\]\{', r'\\citeNP<\1>[\2]{', text)
    text = re.sub(r'\\citealp\[([^\]]*)\]\{', r'\\citeNP[\1]{', text)
    text = re.sub(r'\\citealp\{', r'\\citeNP{', text)

    # \citeauthor is left as is: apacite defines it (author names only).

    # \citeyear -> \citeyearNP  (apacite's \citeyear prints "(1963)")
    text = re.sub(r'\\citeyear(?=[\[{<])', r'\\citeyearNP', text)

    return text


# ---------------------------------------------------------------------------
# AGU-specific: equation wrapping for line numbers
# ---------------------------------------------------------------------------

def _wrap_equations_linenomath(text):
    r"""
    Wrap display math environments in \begin{linenomath*}...\end{linenomath*}
    as required by AGU when line numbers are active.
    Skips environments already inside linenomath*.
    """
    envs = ['equation', 'equation*', 'eqnarray', 'eqnarray*',
            'align', 'align*', 'multline', 'multline*', 'gather', 'gather*']

    for env in envs:
        pat = re.compile(
            r'(\\begin\{' + re.escape(env) + r'\}.*?\\end\{' + re.escape(env) + r'\})',
            re.DOTALL
        )
        result = []
        pos = 0
        depth = 0
        for m in pat.finditer(text):
            before = text[pos:m.start()]
            result.append(before)
            depth += (before.count('\\begin{linenomath*}') -
                      before.count('\\end{linenomath*}'))
            if depth > 0:
                result.append(m.group(0))
            else:
                result.append(
                    '\\begin{linenomath*}\n' + m.group(0) + '\n\\end{linenomath*}'
                )
            pos = m.end()
        result.append(text[pos:])
        text = ''.join(result)

    # Display math \[...\] (not already in linenomath*)
    disp_pat = re.compile(r'(\\\[.*?\\\])', re.DOTALL)
    result = []
    pos = 0
    depth = 0
    for m in disp_pat.finditer(text):
        before = text[pos:m.start()]
        result.append(before)
        depth += (before.count('\\begin{linenomath*}') -
                  before.count('\\end{linenomath*}'))
        if depth > 0:
            result.append(m.group(0))
        else:
            result.append(
                '\\begin{linenomath*}\n' + m.group(0) + '\n\\end{linenomath*}'
            )
        pos = m.end()
    result.append(text[pos:])
    text = ''.join(result)

    return text


# ---------------------------------------------------------------------------
# AGU-specific: preamble and postamble
# ---------------------------------------------------------------------------


def _make_si_checklist(n_figs, n_tables):
    """Build the Contents of this file enumerate block for the SI header."""
    lines = [
        r'\noindent\textbf{Contents of this file}',
        r'%%%Remove or add items as needed%%%',
        r'\begin{enumerate}',
        r'%\item Text S1 to Sx',   # commented out — no SI text example
    ]
    if n_figs == 0:
        lines.append(r'%\item Figures S1 to Sx')
    elif n_figs == 1:
        lines.append(r'\item Figure S1')
    else:
        lines.append(r'\item Figures S1 to S' + str(n_figs))
    if n_tables == 0:
        lines.append(r'%\item Tables S1 to Sx')
    elif n_tables == 1:
        lines.append(r'\item Table S1')
    else:
        lines.append(r'\item Tables S1 to S' + str(n_tables))
    lines.append(r'%if Tables are larger than 1 page, upload as separate excel file')
    lines.append(r'\end{enumerate}')
    if n_figs == 0 and n_tables == 0:
        # Every item is commented out; an empty enumerate is a LaTeX error,
        # so leave the whole checklist as a commented scaffold.
        lines = [l if l.startswith('%') else '%' + l for l in lines]
    return '\n'.join(lines)


_SI_CHECKLIST_PLACEHOLDER = '%% SI_CHECKLIST_PLACEHOLDER'


def _fill_si_checklist(body):
    """Replace the SI checklist placeholder with counts of the figure and
    table floats that actually follow %% SI_BEGIN in the assembled body.

    Counting floats (not raw \\includegraphics / tabular in the frames) keeps
    a multi-panel frame -- one figure, several \\includegraphics -- at one.
    """
    if _SI_CHECKLIST_PLACEHOLDER not in body:
        return body
    si_text = body.split('%% SI_BEGIN', 1)[1]
    n_figs = len(re.findall(r'\\begin\{figure\*?\}', si_text))
    n_tables = len(re.findall(r'\\begin\{table\*?\}', si_text))
    return body.replace(_SI_CHECKLIST_PLACEHOLDER,
                        _make_si_checklist(n_figs, n_tables))


def _build_si_header(title, authors_block, affiliation_lines):
    """Build the SI section header appended after \\bibliography{}.

    Uses $^N$ superscripts for affiliation markers (matching AGU SI style).
    The Contents checklist is left as a placeholder; _fill_si_checklist()
    fills it once the SI body has been assembled.
    """
    # \affil{N} -> $^{N}$ for SI-style inline superscripts
    si_authors = re.sub(r'\\affil\{([\d,]+)\}', lambda m: '$^{' + m.group(1) + '}$', authors_block)

    aff_items = []
    for line in affiliation_lines:
        m = re.match(r'\\affiliation\{(\d+)\}\{(.+)\}', line, re.DOTALL)
        if m:
            text = re.sub(r'\s+', ' ', m.group(2)).strip()
            aff_items.append(r'\noindent $^' + m.group(1) + r'${' + text + '}')
    aff_block = '\n\n'.join(aff_items)

    return '\n'.join([
        r'%% SI_BEGIN',
        r'\clearpage',
        r'\setcounter{page}{1}',
        '',
        r"\section*{Supporting Information for ``" + title + "''}",
        r'\begin{center}',
        r'\noindent',
        si_authors,
        '',
        aff_block,
        '',
        r'\end{center}',
        '',
        _SI_CHECKLIST_PLACEHOLDER,
        '',
        r'\clearpage',
    ])


def _extract_journal_name(src):
    """
    Return journal name from a commented directive in the Beamer source, e.g.:
      % target journal for AGU conversion:
      %\\journalname{Geophysical Research Letters}
    Falls back to 'JGR: Atmospheres' if not found.
    """
    m = re.search(r'^%\\journalname\{([^}]+)\}', src, re.MULTILINE)
    return m.group(1) if m else 'JGR: Atmospheres'


def _build_agu_preamble(title, authors_block, affiliation_lines,
                         corresponding, abstract_text,
                         pls_text='Enter plain language summary here.',
                         journal='JGR: Atmospheres',
                         keypoints_items=None,
                         pkg_ams='',
                         email='email@institution.edu'):
    """
    Build the AGU manuscript preamble.

    corresponding: (full_name, abbreviated_name) tuple for first author.
    """
    full_name, _abbrev = corresponding
    aff_lines = '\n'.join(affiliation_lines)
    kp = list((keypoints_items or _KP_DEFAULTS)[:3])
    while len(kp) < 3:
        kp.append(_KP_DEFAULTS[len(kp)])
    kp_lines = '\n'.join(r'\item ' + p for p in kp)

    pkg_ams_block = ('\n' + pkg_ams) if pkg_ams else ''
    return rf"""\documentclass[draft]{{agujournal2019}}
\usepackage{{url}}
\usepackage{{lineno}}{pkg_ams_block}
\linenumbers

%% Journal name — change to match target journal
%% Options: JGR Atmospheres, JGR Oceans, GRL, GC Cubed, etc.
\journalname{{{journal}}}

%For most journals, Research Articles are allowed to be up to 25 publication units (PU), where 1 PU is 500 words or 1 display element (figure or table). Research Letters for Geophysical Research Letters have a maximum length of 12 publication units. Longer papers are not considered in GRL and will be returned for shortening.

%PU = words/500 + number of figures + number of tables. Word count includes the abstract, text (and in-text citations), figure and table captions, appendices, and acknowledgments; an equation counts as one word. It excludes the title, authors, affiliations, keywords, key points, plain language summary, table text, Open Research section, references, and supporting information. Longer papers are assessed an excess page fee. For most journals, Commentaries are limited to 6 publication units (recommended length is about 2000 words and 1-2 figures).

%Count words with: texcount -sum (shell alias tc_agu). It counts \cite as 0 words and \citeA as 1, so the true count is higher by about 4 words per cited paper.

\begin{{document}}

%TC:ignore
\title{{{title}}}

{authors_block}

{aff_lines}

\correspondingauthor{{{full_name}}}{{{email}}}

\begin{{keypoints}}
{kp_lines}
\end{{keypoints}}
%TC:endignore

\begin{{abstract}}
{abstract_text}
\end{{abstract}}

%TC:ignore
\section*{{Plain Language Summary}}
{pls_text}
%TC:endignore

"""


_AGU_CLOSE = r"""
%TC:endignore
\end{document}
"""

# Per-section stubs (fallback when sentinel not present in source).
# Each stub includes the AGU header so it can be emitted standalone.
_STUBS = {
    'DATA': (
        '\\section*{Open Research Section}\n'
        'Data and code availability statement here. Data cannot be listed as\n'
        "``available from the authors.''"
    ),
    'COI': (
        '\\section*{Conflict of Interest}\n'
        'The authors declare no conflicts of interest.'
    ),
    'ACKS': (
        '\\acknowledgments\n'
        'Enter acknowledgments here.'
    ),
}

# AGU headers injected by the converter for each sentinel label
# (canonical labels from beamer_common._SENTINEL_ALIASES).
_SENTINEL_HEADERS = {
    'DATA': r'\section*{Open Research Section}',
    'COI':  r'\section*{Conflict of Interest}',
    'ACKS': r'\acknowledgments',
}


# ---------------------------------------------------------------------------
# Main converter
# ---------------------------------------------------------------------------

_AGU_FIGURE_OPTS = {
    'placement': '',        # no [h]; AGU default float is tbp
    'centering': False,     # no \centering
    'noindent': True,       # \noindent before \includegraphics
    'default_width': r'\textwidth',  # add width=\textwidth when no options
}


def _build_appendix_block(appendices):
    r"""
    \appendix + one \section{Title} per appendix (agujournal2019.cls), for
    the appendix(es) extracted by extract_appendix. The class auto-letters
    every section under \appendix mode ("Appendix A: Title", "Appendix B:
    ..."), even for a single appendix -- unlike AMS, AGU has no unlettered
    form, so a single appendix still renders as "Appendix A".

    When the author gave no title beyond "Appendix"/"Appendix A" (e.g. bare
    \section{Appendix}), \section{} is emitted with an empty argument --
    agujournal2019.cls's \@seccntformat prints \thesection followed by two
    spaces, no colon or other separator, so an empty title just renders as
    "Appendix A" with harmless trailing space; no placeholder needed.
    """
    if not appendices:
        return ''
    parts = [r'\appendix']
    for title, ev in appendices:
        parts.append(r'\section{' + title + '}')
        body = assemble_body(ev, figure_opts=_AGU_FIGURE_OPTS)
        if body.strip():
            parts.append(body)
    return '\n\n'.join(parts)


def convert(input_path, output_path, journal=None):
    src = Path(input_path).read_text(encoding='utf-8')

    # --- Extract title and authors from beamer preamble ---------------------
    title_text = _extract_preamble_arg(src, 'title') or 'TITLE'

    authors_block, affiliation_lines, corresponding = \
        _parse_authors_affiliations_agu(src)

    # --- Extract sentinel blocks from src BEFORE preprocessing ---------------
    # Sentinel comment lines (%% <LABEL>_BEGIN/END) are stripped by
    # preprocess_body, so detection must run on the original source.
    # The sentinel-wrapped content is removed from src before preprocessing
    # so those frames never enter the manuscript event list.
    sentinel_inner = {}   # label -> raw inner text (frame + content)
    sentinel_regions = [] # (start, end) in src
    for label in _SENTINEL_HEADERS:
        block = extract_sentinel_block(src, label)
        if block:
            start, end, inner = block
            sentinel_inner[label] = inner
            sentinel_regions.append((start, end))

    src_for_body = src
    for start, end in sorted(sentinel_regions, reverse=True):
        src_for_body = src_for_body[:start] + src_for_body[end:]

    # --- Preprocess body (sentinel-stripped source) -------------------------
    body = preprocess_body(src_for_body)

    # --- Build event list (AGU: strip \bibliographystyle) -------------------
    events = build_event_list(body, keep_bibliographystyle=False)

    # --- Appendix (template order: body -> Appendix -> Open Research/COI/
    # Acknowledgments -> References -- opposite side of the endmatter from
    # AMS) -------------------------------------------------------------------
    appendices, events = extract_appendix(events)
    appendix_block = _build_appendix_block(appendices)

    # --- Assemble endmatter from sentinel blocks (or stubs) -----------------
    # Each sentinel wraps a Beamer frame that renders in slides normally;
    # the converter strips the frame wrappers and injects the AGU section header.
    endmatter_pieces = []
    for label, agu_header in _SENTINEL_HEADERS.items():
        if label in sentinel_inner:
            frame_body = strip_frame_wrappers(sentinel_inner[label])
            frame_body = re.sub(r'\\fig\{([^}]+)\}', r'\\includegraphics{\1}', frame_body)
            processed = transform_content(frame_body, figure_opts=_AGU_FIGURE_OPTS)
            endmatter_pieces.append(agu_header + '\n' + processed.strip())
        else:
            endmatter_pieces.append(_STUBS[label])
        # AGU counts acknowledgments but not Open Research or references, so
        # step out of the endmatter's %TC:ignore region (a toggle, not nested)
        # for this one piece.
        if label == 'ACKS':
            endmatter_pieces[-1] = ('%TC:endignore\n\n' + endmatter_pieces[-1]
                                    + '\n\n%TC:ignore')

    bib_file = _extract_bib_file(src)
    bib_line = r'\bibliography{' + bib_file + '}'

    _supp_i = next(
        (i for i, (_, etype, content) in enumerate(events)
         if etype == 'section' and is_si_section(content)),
        None
    )

    # SI scaffold (cover page + checklist) only when the deck has an SI
    # section; a no-SI paper gets endmatter + bibliography and no %% SI_BEGIN
    # (run extract_main.py with --no-si on such a manuscript).
    # Appendix goes ahead of the leading %TC:ignore -- unlike Open Research/
    # COI/bibliography, it counts toward AGU's word count same as the main body
    # (as do the acknowledgments, which carry their own markers, see above).
    em_text = '%TC:ignore\n\n' + '\n\n'.join(endmatter_pieces) + '\n\n' + bib_line
    if appendix_block:
        em_text = appendix_block + '\n\n' + em_text
    if _supp_i is not None:
        si_header = _build_si_header(title_text, authors_block, affiliation_lines)
        em_text += '\n\n' + si_header

    # Drop any \bibliography{} passthrough events already parsed from the body
    # (e.g. one placed outside a frame) to avoid duplication -- em_text above
    # injects the single canonical copy.
    events = [e for e in events
              if not (e[1] == 'passthrough' and
                      re.search(r'\\bibliography\{', e[2]))]

    # Append at end of body; the Supplemental reorder below repositions it.
    events.append((len(body) + 1, 'passthrough', em_text))
    events.sort(key=lambda x: x[0])

    # Move end-matter before any Supplemental section so references
    # appear before the SI in the output. (The appendix itself was already
    # extracted above and lives ahead of em_text -- unaffected by this move.)
    supp_idx = next(
        (i for i, (_, etype, content) in enumerate(events)
         if etype == 'section' and is_si_section(content)),
        None
    )
    # em_text was appended with position len(body)+1 — always sorts last
    em_idx = len(events) - 1
    if supp_idx is not None and em_idx > supp_idx:
        em_event = events.pop(em_idx)
        events.insert(supp_idx, em_event)

    # Strip the supplemental section marker (keep its content frames).
    events = [e for e in events
              if not (e[1] == 'section' and is_si_section(e[2]))]

    postamble = _AGU_CLOSE

    # --- Extract preamble blocks from events --------------------------------
    abstract_text, events = extract_abstract(events)
    pls_text, events = extract_plain_language_summary(events)
    if pls_text is None:
        pls_text = 'Enter plain language summary here.'
    keypoints_items, events = extract_key_points(events)

    # Front matter bypasses the body-wide post-processing below, so remap
    # citations here too -- natbib commands are undefined under apacite.
    abstract_text = _remap_citations_to_apacite(abstract_text)
    pls_text = _remap_citations_to_apacite(pls_text)
    keypoints_items = [_remap_citations_to_apacite(k) for k in keypoints_items]

    # --- Build manuscript body ----------------------------------------------
    if not events:
        print("Warning: no frames or sections found; writing body as-is.",
              file=sys.stderr)
        manuscript_body = transform_content(body, figure_opts=_AGU_FIGURE_OPTS)
    else:
        manuscript_body = assemble_body(events, figure_opts=_AGU_FIGURE_OPTS)

    # --- AGU post-processing ------------------------------------------------
    manuscript_body = _remap_citations_to_apacite(manuscript_body)
    manuscript_body = _wrap_equations_linenomath(manuscript_body)
    manuscript_body = _fill_si_checklist(manuscript_body)

    # --- Write output -------------------------------------------------------
    journal_name = journal or _extract_journal_name(src)
    pkg_ams = passthrough_preamble_block(src, r'\usepackage{amsmath,amssymb}')
    preamble = _build_agu_preamble(
        title_text, authors_block, affiliation_lines,
        corresponding, abstract_text, pls_text, journal_name, keypoints_items,
        pkg_ams=pkg_ams,
        email=extract_email(src),
    )
    out = preamble + manuscript_body + '\n' + postamble
    Path(output_path).write_text(out, encoding='utf-8')
    print(f"Written: {output_path}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', help='Beamer .tex file')
    parser.add_argument('output', nargs='?', help='Output .tex file (default: <input>_agu.tex)')
    parser.add_argument('--journal', metavar='NAME',
                        help='Journal name for \\journalname{}; overrides %\\journalname{} in source')
    args = parser.parse_args()

    output_file = args.output or str(Path(args.input).stem) + '_agu.tex'
    convert(args.input, output_file, journal=args.journal)
