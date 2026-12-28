#!/usr/bin/env python3
"""
beamer_to_ams.py
----------------
Convert a Beamer slide deck (.tex) to an AMS manuscript skeleton
(documentclass{ametsocV6.1}).

Usage:
    python beamer_to_ams.py slides.tex [output.tex]

If no output file is given, writes to <input_stem>_manuscript.tex.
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
    _extract_brace_group,
    _extract_bib_file,
    _extract_bib_style,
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


# ---------------------------------------------------------------------------
# AMS-specific: author/affiliation parsing
# ---------------------------------------------------------------------------

def _parse_authors_affiliations(src):
    """
    Parse beamer \\author{} and \\institute{} into AMS-ready structures.

    Returns:
      authors  : [(name_str, aff_letters), ...]  first author is corresponding;
                 aff_letters is 'a', or 'a,b' for several affiliations
      aff_block: the full \\affiliation{...} string
    """
    aff_letters = 'abcdefghijklmnopqrstuvwxyz'
    parsed, inst_map, inst_nums = _parse_inst_blocks(src)

    if not inst_nums:
        # No \inst{} markup: every author shares the single \institute{}
        # (Beamer semantics). Placeholder only when \institute{} is absent too.
        inst_nums = [1]
        inst_map.setdefault(1, 'Department, Institution, City, State')
        parsed = [(name, [1]) for name, _ in parsed]

    inst_to_aff = {num: aff_letters[i] for i, num in enumerate(inst_nums)}
    authors = [(name, ','.join(sorted(inst_to_aff[n] for n in nums)) or aff_letters[0])
               for name, nums in parsed]

    entries = []
    for num in inst_nums:
        letter = inst_to_aff[num]
        text = inst_map.get(num, 'Department, Institution, City, State')
        entries.append(r'  \aff{' + letter + '}{' + text + '}')
    aff_block = '\\affiliation{\n' + '\\\\\n'.join(entries) + '\n}'

    return authors, aff_block


def _build_si_titlepage(title, authors, aff_block, email):
    r"""
    Build a manual "Supplemental material for:" title page, mirroring AMS's
    own \@maketitle layout (ametsocV6.1.cls) since \maketitle self-destructs
    after the first call (\global\let\maketitle\relax) and cannot be reused
    for the SI. Analogous to beamer_to_agu.py's _build_si_header(), but styled
    after the AMS title page rather than AGU's SI header.

    authors  : [(name_str, aff_letters), ...] from _parse_authors_affiliations;
               first author is corresponding.
    aff_block: the \affiliation{ \aff{a}{...}\\ \aff{b}{...} } string from
               _parse_authors_affiliations.
    """
    last = len(authors) - 1
    author_parts = []
    for idx, (name, letters) in enumerate(authors):
        part = name + r'\aff{' + letters + '}'
        if idx != last:
            part += ','
        if idx == last and last > 0:
            part = 'and ' + part
        author_parts.append(part)
    authors_line = ' '.join(author_parts)

    aff_entries = []
    for m in re.finditer(r'\\aff\{([a-z])\}(?=\{)', aff_block):
        text, _ = _extract_brace_group(aff_block, m.end())
        aff_entries.append((m.group(1), text))
    aff_lines = [r'\aff{' + letter + '}' + re.sub(r'\s+', ' ', text).strip()
                 for letter, text in aff_entries]
    aff_block_text = '\\\\\n'.join(aff_lines)

    corr_name = authors[0][0] if authors else 'First Last'

    return '\n'.join([
        r'\setcounter{page}{1}',
        r'\begin{center}',
        r'{\large\bfseries Supplemental material for:\par}',
        r'\vskip 12pt',
        r'{\large\bfseries ' + title + r'\par}',
        r'\vskip 12pt',
        r'{\normalsize ' + authors_line + r'\par}',
        r'\vskip 6pt',
        r'{\it ' + aff_block_text + r'\par}',
        r'\end{center}',
        r'\vskip 12pt',
        r'\noindent{\it Corresponding author}: ' + corr_name + ', ' + email,
        r'\clearpage',
    ])


# ---------------------------------------------------------------------------
# AMS-specific: preamble and postamble
# ---------------------------------------------------------------------------

def _build_preamble(title, authors_block, affiliation_block, abstract_text,
                    statement_block,
                    pkg_ams=r'\usepackage{amsmath,amssymb}'):
    # No \journal{}-equivalent directive: AMS removed the per-journal
    # macro from ametsoc.cls in package v5.0 (2020) -- see
    # ams/AMS LaTeX Package V6.1/README.txt, "Removed option to select
    # journal name for two-column". Neither the current standalone
    # ametsocV6.1.cls nor templateV6.1.tex has any journal-selection
    # command left to target, live or commented.
    return rf"""\documentclass{{ametsocV6.1}}

%% ametsocV6.1.cls loads mathptmx/newtxtext (Times-like PostScript fonts)
%% but never loads fontenc itself. Without T1, non-ASCII text-mode
%% commands like \l fall back to OT1 Computer Modern glyphs mid-font
%% family, producing broken spacing -- e.g. a Polish surname like
%% Plotka renders as two words instead of one. T1 must come first.
\usepackage[T1]{{fontenc}}

%% AMS packages (ametsoc.sty is already loaded by the class)
\usepackage{{graphicx}}
{pkg_ams}
\usepackage{{natbib}}
\usepackage{{caption}}

%% texcount: the \abstract{{}} argument goes to the "words outside text"
%% counter (every main-text caption is %TC:ignore-wrapped, so it holds
%% only the abstract). Count with  texcount -sum=1,1,0,0,0,1,1  -> Sum = body,
%% "Words outside text" = abstract. Plain -sum would add the abstract in.
%TC:macro \abstract [other]

\begin{{document}}

%TC:ignore
\title{{{title}}}

{authors_block}

{affiliation_block}
%TC:endignore

\abstract{{
  {abstract_text}
}}

%TC:ignore
\maketitle
%TC:endignore

{statement_block}
"""


def _build_statement_block(pls_text):
    r"""
    Commented \statement block, mirroring the optional significance-statement
    stub in the official templateV6.1.tex (all AMS journals except BAMS;
    max 120 words).

    When the slides carry a Plain Language Summary, its text is included
    (commented) as a starting point.  Emitted commented-out rather than live
    because a PLS is typically longer than 120 words -- the author trims,
    then uncomments.
    """
    lines = [
        '%% Significance statement (optional, max 120 words): trim the text',
        r'%% below, then uncomment \statement and the text lines.',
        r'%\statement',
    ]
    if pls_text:
        for line in pls_text.splitlines():
            lines.append('%  ' + line.strip())
    else:
        lines.append('%  Enter significance statement here, no more than 120 words.')
    return '\n'.join(lines)


# AMS word-count rules exclude figure/table captions (unlike AGU, which counts
# them) -- caption_tcignore=True wraps each generated \caption{} in
# %TC:ignore/%TC:endignore so texcount -sum excludes it.
#
# placement='' (no [h]): AMS asks for floats near first citation, after a
# paragraph. [h] gets demoted to [ht]; a tall figure then fits neither here
# nor at a page top, cannot go to a float page, and holds every later float
# in the queue until a \clearpage (Fig. 7 slid 10 pages in neuralGCM-TC,
# 2026-11-02). The default tbp lets it go to a float page instead.
_AMS_FIGURE_OPTS = {
    'placement': '',
    'caption_tcignore': True,
}


_TC_TOGGLE_RE = re.compile(r'^%TC:(ignore|endignore)[ \t]*$', re.MULTILINE)
_CAPTION_CMD_RE = re.compile(r'\\caption(of)?(?![A-Za-z])')


def _caption_end(text, i, is_captionof):
    r"""
    End index of the \caption[short]{...} or \captionof{type}[short]{...}
    starting at text[i], or None if it doesn't parse.
    """
    j = i + len(r'\captionof' if is_captionof else r'\caption')
    n_groups = 2 if is_captionof else 1
    for g in range(n_groups):
        while j < len(text) and text[j] in ' \t\n':
            j += 1
        if g == n_groups - 1 and j < len(text) and text[j] == '[':
            close = text.find(']', j)
            if close == -1:
                return None
            j = close + 1
            while j < len(text) and text[j] in ' \t\n':
                j += 1
        if j >= len(text) or text[j] != '{':
            return None
        _, j = _extract_brace_group(text, j)
    return j


def _tcignore_all_captions(text):
    r"""
    Wrap every \caption / \captionof in `text` that texcount would still
    count in flush-left %TC:ignore / %TC:endignore lines.

    _AMS_FIGURE_OPTS already wraps the captions of floats the converter
    builds; this catches the rest -- floats the deck already wrote as
    figure/table environments, passed through verbatim (found 2026-11-15:
    512 caption words in neuralGCM-TC/slides-clim-v1, which landed in the
    "words outside text" counter alongside the abstract).

    The %TC:ignore markers are an on/off toggle, not a nesting counter, so
    the pass tracks the toggle state and leaves alone any caption already
    inside an ignored region (including the generated per-caption pairs and
    the SI region) -- wrapping it would flip ignoring off mid-region.
    Captions on commented-out lines are skipped: the inserted newline would
    uncomment them.
    """
    events = sorted(
        [(m.start(), 'toggle', m) for m in _TC_TOGGLE_RE.finditer(text)]
        + [(m.start(), 'caption', m) for m in _CAPTION_CMD_RE.finditer(text)],
        key=lambda e: e[0])
    out, pos, ignoring = [], 0, False
    for start, kind, m in events:
        if start < pos:
            continue  # inside a caption already wrapped
        if kind == 'toggle':
            ignoring = m.group(1) == 'ignore'
            continue
        if ignoring:
            continue
        line = text[text.rfind('\n', 0, start) + 1:start]
        if re.search(r'(?<!\\)%', line):
            continue
        end = _caption_end(text, start, bool(m.group(1)))
        if end is None:
            continue
        pre = text[pos:start].rstrip(' \t')
        out.append(pre)
        lead = '' if (pre.endswith('\n') or not pre) else '\n'
        out.append(lead + '%TC:ignore\n' + text[start:end] + '\n%TC:endignore\n')
        pos = end
        # drop the line break the inserted one replaces
        if text.startswith('\n', pos):
            pos += 1
    out.append(text[pos:])
    return ''.join(out)

# Endmatter sentinel labels shared with beamer_to_agu.py (%% <LABEL>_BEGIN/END
# around normal Beamer frames; canonical labels from
# beamer_common._SENTINEL_ALIASES, legacy AGU_* spellings accepted).
# AMS mapping: DATA -> the required \datastatement, ACKS -> \acknowledgments;
# COI has no AMS section of its own, so its text is appended to the
# acknowledgments paragraph.
_ENDMATTER_STUBS = {
    'ACKS': 'Enter acknowledgments here.',
    'DATA': ('Data availability statement here: where the data '
             'supporting the findings can be accessed (repository '
             'and DOI/URL). If access is restricted, state that '
             'here.'),
}


def _sentinel_content(sentinel_inner, label):
    """Frame body of a sentinel block, transformed to manuscript prose,
    or None if the sentinel is absent."""
    inner = sentinel_inner.get(label)
    if inner is None:
        return None
    frame_body = strip_frame_wrappers(inner)
    frame_body = re.sub(r'\\fig\{([^}]+)\}', r'\\includegraphics{\1}', frame_body)
    return transform_content(frame_body, figure_opts=_AMS_FIGURE_OPTS).strip()


def _build_endmatter(sentinel_inner):
    r"""
    \acknowledgments + \datastatement block, emitted immediately before the
    bibliography.  NOT wrapped in %TC:ignore -- AMS's published word-limit
    rule counts body text, acknowledgments, and appendixes toward the 7500-word
    limit, and excludes only the title page, abstract, references, captions,
    tables, and figures. (The data availability statement isn't named on
    either side of that list; treated as counted here -- the conservative
    reading, since over-counting costs an author a trim, not a bounced
    submission. See specs/beamer_to_ams_spec.md §3.)
    """
    acks = _sentinel_content(sentinel_inner, 'ACKS') or _ENDMATTER_STUBS['ACKS']
    coi = _sentinel_content(sentinel_inner, 'COI')
    if coi:
        acks += '\n\n' + coi
    data = (_sentinel_content(sentinel_inner, 'DATA')
            or _ENDMATTER_STUBS['DATA'])
    return '\n'.join([
        r'\acknowledgments',
        acks,
        '',
        r'\datastatement',
        data,
    ])


def _build_appendix_block(appendices):
    r"""
    \appendix / \appendix[A] blocks (ams/ametsocV6.1.cls, templateV6.1.tex)
    for the appendix(es) extracted by extract_appendix. A single appendix is
    unlettered, matching the template's "if only one appendix, use \appendix";
    two or more get \appendix[A], \appendix[B], ....

    NOT wrapped in %TC:ignore -- appendixes count toward AMS's word limit,
    same as the rest of the main body (see _build_endmatter). Captions still
    get per-caption %TC:ignore wrapping via _AMS_FIGURE_OPTS, same as
    everywhere else in the main text.

    \appendixtitle{} is emitted only when the author gave the appendix an
    actual title beyond "Appendix"/"Appendix A" (e.g. bare \section{Appendix}
    has none) -- the class prints "APPENDIX"/"APPENDIX A" from \appendix
    itself either way, and \appendixtitle{} is authorial decoration, not a
    class requirement, so there's nothing to placeholder-fill when it's
    absent.
    """
    if not appendices:
        return ''
    lettered = len(appendices) > 1
    parts = []
    for idx, (title, ev) in enumerate(appendices):
        parts.append(r'\appendix[' + string.ascii_uppercase[idx] + ']'
                     if lettered else r'\appendix')
        if title:
            parts.append(r'\appendixtitle{' + title + '}')
        body = assemble_body(ev, figure_opts=_AMS_FIGURE_OPTS)
        if body.strip():
            parts.append(body)
    return '\n\n'.join(parts)


def _build_postamble(bib_style, bib_file):
    lines = []
    if bib_style:
        lines.append(r'\bibliographystyle{' + bib_style + '}')
    lines.append(r'\bibliography{' + bib_file + '}')
    lines.append(r'\end{document}')
    return '\n'.join(lines) + '\n'


# ---------------------------------------------------------------------------
# Main converter
# ---------------------------------------------------------------------------

def convert(input_path, output_path):
    src = Path(input_path).read_text(encoding='utf-8')

    title_text = _extract_preamble_arg(src, 'title') or 'TITLE'

    # --- Extract endmatter sentinel blocks BEFORE preprocessing --------------
    # Same %% <LABEL>_BEGIN/END convention as beamer_to_agu.py: the sentinel
    # comment lines are stripped by preprocess_body, so detection must run on
    # the original source, and the wrapped frames are removed from src so
    # they never enter the manuscript event list.
    sentinel_inner = {}   # label -> raw inner text (frame + content)
    sentinel_regions = [] # (start, end) in src
    for label in ('DATA', 'COI', 'ACKS'):
        block = extract_sentinel_block(src, label)
        if block:
            start, end, inner = block
            sentinel_inner[label] = inner
            sentinel_regions.append((start, end))

    src_for_body = src
    for start, end in sorted(sentinel_regions, reverse=True):
        src_for_body = src_for_body[:start] + src_for_body[end:]

    authors, affiliation_block = _parse_authors_affiliations(src)

    email = extract_email(src)
    author_parts = []
    last = len(authors) - 1
    for idx, (name, aff) in enumerate(authors):
        part = name
        if idx != last:
            part += ','
        part += r'\aff{' + aff + '}'
        if idx == 0:
            abbrev = _abbreviate_name(name)
            part += r'\correspondingauthor{' + abbrev + ',\n    ' + email + '}'
        if idx == last and last > 0:
            part = 'and ' + part
        author_parts.append(part)
    authors_block = r'\authors{' + ' '.join(author_parts) + '}'

    body = preprocess_body(src_for_body)
    events = build_event_list(body, keep_bibliographystyle=False)
    abstract_text, events = extract_abstract(events)

    # AGU-oriented front matter has no AMS slot: Key points are dropped;
    # the Plain Language Summary feeds the commented \statement block.
    _keypoints, events = extract_key_points(events)
    pls_text, events = extract_plain_language_summary(events)
    statement_block = _build_statement_block(pls_text)

    appendices, events = extract_appendix(events)
    appendix_block = _build_appendix_block(appendices)

    endmatter = _build_endmatter(sentinel_inner)

    bib_style = _extract_bib_style(src)
    bib_file = _extract_bib_file(src)

    # Drop any \bibliography{} passthrough events already parsed from the body
    # (e.g. one placed outside a frame) to avoid duplication when we inject
    # it explicitly below, in either branch.
    events = [e for e in events
              if not (e[1] == 'passthrough' and
                      re.search(r'\\bibliography\{', e[2]))]

    # Move endmatter + bibliography before any supplemental section,
    # mirroring AGU logic.
    supp_idx = next(
        (i for i, (_, etype, content) in enumerate(events)
         if etype == 'section' and is_si_section(content)),
        None
    )
    if supp_idx is not None:
        supp_idx = next(
            (i for i, (_, etype, content) in enumerate(events)
             if etype == 'section' and is_si_section(content)),
            None
        )
        bib_lines = [endmatter, '']
        if appendix_block:
            bib_lines.append(appendix_block)
            bib_lines.append('')
        if bib_style:
            bib_lines.append(r'\bibliographystyle{' + bib_style + '}')
        bib_lines.append(r'\bibliography{' + bib_file + '}')
        bib_lines.append(r'\clearpage')
        bib_lines.append(r'%% SI_BEGIN')
        # SI is not counted against the AMS word limit -- open the ignore
        # region here; extract_main.py closes/rebalances it when it later
        # strips the SI back out for a main-only submission.
        bib_lines.append(r'%TC:ignore')
        # Supplemental material title page (title/authors/affiliations),
        # mirroring beamer_to_agu.py's _build_si_header -- otherwise the SI
        # starts right after the bibliography with no indication of what's
        # going on.
        bib_lines.append(_build_si_titlepage(title_text, authors,
                                             affiliation_block, email))
        events.insert(supp_idx, (0, 'passthrough', '\n'.join(bib_lines)))
        events = [e for e in events
                  if not (e[1] == 'section' and is_si_section(e[2]))]
        postamble = '%TC:endignore\n' + r'\end{document}' + '\n'
        # Everything from the SI_BEGIN marker onward already sits inside the
        # outer %TC:ignore/%TC:endignore region opened above. texcount's
        # ignore markers are an on/off toggle, not a nesting counter, so
        # wrapping individual SI captions in their own %TC:ignore pair (as
        # _AMS_FIGURE_OPTS does for main-body figures) would flip the
        # toggle back off mid-SI and desync it from the actual
        # \begin{figure}/\end{figure} pairs. Split events at the marker and
        # assemble the SI portion without per-caption ignore wrapping.
        si_marker_idx = next(
            i for i, e in enumerate(events)
            if e[1] == 'passthrough' and 'SI_BEGIN' in e[2]
        )
        main_events = events[:si_marker_idx + 1]
        si_events = events[si_marker_idx + 1:]
    else:
        postamble_parts = [endmatter]
        if appendix_block:
            postamble_parts.append(appendix_block)
        postamble_parts.append(_build_postamble(bib_style, bib_file))
        postamble = '\n\n'.join(postamble_parts)
        main_events = events
        si_events = []

    if not events:
        print("Warning: no frames or sections found; writing body as-is.",
              file=sys.stderr)
        manuscript_body = _tcignore_all_captions(
            transform_content(body, figure_opts=_AMS_FIGURE_OPTS))
    else:
        manuscript_body = _tcignore_all_captions(
            assemble_body(main_events, figure_opts=_AMS_FIGURE_OPTS))
        if si_events:
            si_body = assemble_body(si_events, figure_opts={'placement': '', 'caption_tcignore': False})
            if si_body.strip():
                manuscript_body += '\n\n' + si_body

    pkg_ams = passthrough_preamble_block(src, r'\usepackage{amsmath,amssymb}')
    preamble = _build_preamble(title_text, authors_block, affiliation_block, abstract_text,
                               statement_block, pkg_ams=pkg_ams)
    out = preamble + '\n' + manuscript_body + '\n' + postamble
    Path(output_path).write_text(out, encoding='utf-8')
    print(f"Written: {output_path}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', help='Beamer .tex file')
    parser.add_argument('output', nargs='?', help='Output .tex file (default: <input>_manuscript.tex)')
    args = parser.parse_args()

    output_file = args.output or str(Path(args.input).stem) + '_manuscript.tex'
    convert(args.input, output_file)
