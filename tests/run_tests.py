#!/usr/bin/env python3
"""
run_tests.py — regression checks for beamer_to_agu.py and beamer_to_manuscript.py

Runs both converters on tests/test_input.tex and asserts required strings/patterns
are present (or absent) in the output.  Exit code 0 = all pass, 1 = any failure.

Usage:
    python tests/run_tests.py          # from repo root
    python run_tests.py                # from tests/
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS_DIR   = Path(__file__).parent
SCRIPTS_DIR = TESTS_DIR.parent / 'scripts'
INPUT       = TESTS_DIR / 'test_input.tex'
EXTRACT_INPUT = TESTS_DIR / 'test_main_si.tex'
EXTRACT_AUX   = TESTS_DIR / 'test_main_si.aux'
EXTRACT_BBL   = TESTS_DIR / 'test_main_si.bbl'
PYTHON      = sys.executable


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_failures = []

def check(name, text, pattern, present=True, flags=0):
    found = bool(re.search(pattern, text, flags))
    ok    = found if present else not found
    if not ok:
        adj = 'present' if present else 'absent'
        _failures.append(f'  FAIL  {name}: expected {adj}: {pattern!r}')
    return ok


def run_converter(script, output_tex):
    result = subprocess.run(
        [PYTHON, str(SCRIPTS_DIR / script), str(INPUT), str(output_tex)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        _failures.append(f'  FAIL  {script} exited {result.returncode}:\n{result.stderr}')
        return False
    return True


def run_extract_main(outdir):
    result = subprocess.run(
        [PYTHON, str(SCRIPTS_DIR / 'extract_main.py'),
         str(EXTRACT_INPUT), str(EXTRACT_AUX),
         '--outdir', str(outdir), '--no-figures', '--no-compile'],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        _failures.append(f'  FAIL  extract_main.py exited {result.returncode}:\n{result.stderr}')
        return False
    return True


def _body(text):
    """Text after \\begin{document} (the preamble now carries user macro
    definitions, which may legitimately contain \\textcolor etc.)."""
    return text.split(r'\begin{document}', 1)[-1]


def check_user_macros(text):
    """Deck preamble macro definitions carried into the manuscript preamble
    (shared by both converters)."""
    pre = text.split(r'\begin{document}', 1)[0]
    check('macro: TODO def carried', pre,
          re.escape(r'\newcommand{\TODO}[1]{\textcolor{red}{\textbf{TODO:} #1}}'))
    check('macro: multi-line opt-arg def verbatim', pre,
          re.escape('\\newcommand{\\vect}[2][x]{%\n  \\mathbf{#1}_{#2}}'))
    check('macro: starred bare-name def', pre, re.escape(r'\newcommand*\Rset{\mathbb{R}}'))
    check('macro: DeclareMathOperator*', pre, re.escape(r'\DeclareMathOperator*{\argmax}{arg\,max}'))
    check('macro: commented def ignored', pre, r'commentedmacro', present=False)
    check('macro: alert-using def skipped', pre, r'\\hl\b', present=False)
    check('macro: Beamer-only def skipped', pre, r'startappendix|framenumber', present=False)
    check('macro: \\fig def not carried', pre, r'\\newcommand\{\\fig\}', present=False)
    check('macro: defs after packages', pre,
          r'\\usepackage\{amsmath\}[\s\S]*\\newcommand\{\\TODO\}')
    check('macro: TODO use kept in body', _body(text), r'\\TODO\{check this claim\}')


# ---------------------------------------------------------------------------
# AGU checks
# ---------------------------------------------------------------------------

def _check_list_comments(text):
    """Endmatter sentinel blocks get the body's comment stripping, so a
    comment never hides other text: the fixture's Acknowledgments list opens
    with a commented-out \\item and has an item ending in an inline comment
    (2026-12-10, slides-mjo-v6: the section came out empty)."""
    check('list: commented-out item dropped', text, r'Commented2025', present=False)
    check('list: item after comment-only line live', text,
          r'^[^%\n]*NSF grant AGS-0000000', flags=re.MULTILINE)
    check('list: item after inline comment live', text,
          r'^[^%\n]*The authors thank the NeuralGCM development team',
          flags=re.MULTILINE)


def _check_nested_lists(text):
    """The outer list is flattened, a list inside an item is kept whole
    (2026-12-25, slides-mjo-v9: the outer list was closed at the inner
    \\end{itemize}, leaving '\\begin{itemize}.' and a stray \\end{enumerate})."""
    check('nested list: kept as a list between flattened outer items', text,
          r'^Outer item before the nested list\. The nested choices are:\n\n'
          r'\\begin\{itemize\}\s*\\item first nested choice;\s*'
          r'\\item second nested choice:\s*'
          r'\\begin\{enumerate\}\s*\\item deepest choice\.\s*\\end\{enumerate\}\s*'
          r'\\end\{itemize\}\n\nOuter item after the nested list\.$',
          flags=re.MULTILINE)


def _check_agu_word_count(text):
    """What AGU counts (agu.org publication-fees page, 2026-12-28): abstract,
    body, captions, appendix and acknowledgments; not title, key points, PLS,
    Open Research, references or SI. Acknowledgments used to be excluded."""
    counted, ignored, on = [], [], True
    for line in text.split(r'\begin{document}', 1)[1].splitlines():
        if line.strip() in ('%TC:ignore', '%TC:endignore'):
            # an on/off toggle: a marker that changes nothing is a nested pair
            if on != (line.strip() == '%TC:ignore'):
                _failures.append('  FAIL  AGU word count: unpaired/nested TC marker')
            on = line.strip() == '%TC:endignore'
        else:
            (counted if on else ignored).append(line)
    counted, ignored = '\n'.join(counted), '\n'.join(ignored)
    for name, pat in [
            ('abstract',         r'\\begin\{abstract\}'),
            ('body',             r'\\section\{Introduction\}'),
            ('figure caption',   r'\\caption\{Spatial pattern of EOF-1'),
            ('table caption',    r'\\caption\{Comparison of forecast'),
            ('prebuilt caption', r'\\caption\{Prebuilt float caption'),
            ('appendix',         r'\\section\{Extended Derivation\}'),
            ('appendix caption', r'\\caption\{Field significance test'),
            ('acknowledgments',  r'\\acknowledgments\s+Supported by NSF grant')]:
        check(f'AGU word count includes {name}', counted, pat)
    for name, pat in [
            ('title',         r'\\title\{'),
            ('key points',    r'\\begin\{keypoints\}'),
            ('PLS',           r'\\section\*\{Plain Language Summary\}'),
            ('Open Research', r'\\section\*\{Open Research Section\}'),
            ('COI',           r'\\section\*\{Conflict of Interest\}'),
            ('references',    r'\\bibliography\{refs\}'),
            ('SI',            r'\\caption\{SI prebuilt caption')]:
        check(f'AGU word count excludes {name}', ignored, pat)
    check('AGU length note lists acknowledgments as counted', text,
          r'^%PU = words/500.*includes.*acknowledgments;.*excludes.*Open Research',
          flags=re.MULTILINE)


def check_agu(text):
    _check_agu_word_count(text)
    check('column env tags stripped', text, r'\\(begin|end)\{column\}', present=False)
    check('column env content kept',  text, r'Left column environment content')
    # --- preamble metadata ---
    check('AGU docclass',              text, r'\\documentclass.*agujournal2019')
    check('journal name',              text, r'\\journalname\{Geophysical Research Letters\}')
    check('author One affil 1',        text, r'Author One\\affil\{1\}')
    check('author Two affil 2',        text, r'Author Two\\affil\{2\}')
    check('author Three affil 1,2',    text, r'Author Three\\affil\{1,2\}')
    check('SI header author Three',    text, r'Author Three\$\^\{1,2\}\$')
    check('affiliation 1 text',        text, r'\\affiliation\{1\}\{Department of Atmospheric Science')
    check('affiliation 2 text',        text, r'\\affiliation\{2\}\{Institute of Oceanography')
    check('corresponding author name', text, r'\\correspondingauthor\{Author One\}')
    check('email sentinel',            text, r'author@university\.edu')
    check('amsmath pkg',               text, r'\\usepackage\{amsmath\}')
    check('amssymb pkg',               text, r'\\usepackage\{amssymb\}')
    check('bm pkg',                    text, r'\\usepackage\{bm\}')
    check('booktabs pkg',              text, r'\\usepackage\{booktabs\}')
    check('multirow pkg',              text, r'\\usepackage\{multirow\}')
    check('no appendixnumberbeamer',   text, r'appendixnumberbeamer', present=False)
    check('bibliographystyle absent',  text, r'\\bibliographystyle', present=False)

    # --- special AGU preamble sections ---
    check('keypoints block',           text, r'\\begin\{keypoints\}')
    check('keypoint 1',                text, r'Conversion pipeline correctly')
    check('PLS section',               text, r'\\section\*\{Plain Language Summary\}')
    check('PLS text',                  text, r'Scientific papers often begin')
    check('abstract block',            text, r'\\begin\{abstract\}')
    check('abstract text',             text, r'Beamer-to-manuscript conversion')

    # --- citation remapping (natbib → apacite) ---
    check('citet→citeA',               text, r'\\citeA\{wheeler2004\}')
    check('abstract citation remapped', text,
          r'extending \\citeA\{wheeler2004\}')
    check('citep→cite',                text, r'\\cite\{madden1971\}')
    check('citep[post]→cite[post]',    text, r'\\cite\[e\.g\.,\]\{vitart2017\}')
    check('citet[pre][post]→citeA<>',  text, r'\\citeA<see>\[their Fig')
    check('citet[][post]→citeA[post]', text, r'\\citeA\[p\.~5\]\{jones2019\}')
    check('citep[pre][post]→cite<>[]', text, r'\\cite<cf\.>\[Table~2\]\{brown2021\}')
    check('citealp→citeNP',            text, r'\(\\citeNP\{xie1963\}, as translated')
    check('citealp[post]→citeNP[post]', text, r'\\citeNP\[p\.~3\]\{li2018\}')
    check('citealp[pre][]→citeNP<>[]', text, r'\\citeNP<cf\.>\[\]\{zhang2005\}')
    check('no raw \\citealp',          text, r'\\citealp', present=False)
    check('citeauthor unchanged',      text, r'\\citeauthor\{lau2012\}')
    check('citeyear→citeyearNP',       text, r'\(\\citeyearNP\{lau2012\}\)')
    check('no citealp→\\cite',         text, r'\\cite\{xie1963\}', present=False)
    check('no raw \\citet',            text, r'\\citet\{', present=False)
    check('no raw \\citep',            text, r'\\citep\{', present=False)

    # --- equation wrapping (linenomath*) ---
    check('linenomath* + equation',    text, r'\\begin\{linenomath\*\}\s*\\begin\{equation\}')
    check('linenomath* + align',       text, r'\\begin\{linenomath\*\}\s*\\begin\{align\}')
    check('linenomath* + \\[',         text, r'\\begin\{linenomath\*\}\s*\\\[')

    # --- body content ---
    check('intro section',             text, r'\\section\{Introduction\}')
    check('methods section',           text, r'\\section\{Methods\}')
    check('results section',           text, r'\\section\{Results\}')
    check('nested-brace subsection',   text, r'\\subsection\{BSS\$_\\text\{c\}\$ by lead\}')
    check('beamer markup fully unwrapped', _body(text),
          r'\\(?:alert|structure|only|textcolor|framesubtitle)\b', present=False)
    check_user_macros(text)
    check('list display math: no period after \\]', text,
          r'R = a/b\\,\.\s*\\\]\s*(?:\\end\{linenomath\*\}\s*)?The labeled')
    check('list display math: no period after labeled equation', text,
          r'Q = c/d \.\\label\{eq:listratio\}\s*\\end\{equation\}\s*'
          r'(?:\\end\{linenomath\*\}\s*)?Ratio items end here\.')
    check('list item ending in closing quote: no extra period', text,
          r"not clear to us why\.'' *\n")
    check('framebreak stripped', _body(text), r'\\framebreak', present=False)
    check('side caption not loose after float', text,
          r'\\end\{figure\}\s*(?:%TC:ignore\s*)?\\caption\{Side caption', present=False)
    check('side caption moved into float', text,
          r'test_figure_4\.pdf\}\s*(?:%TC:ignore\s*)?\\caption\{Side caption\s+beside the '
          r'float\.\}\s*(?:%TC:endignore\s*)?\\label\{fig:side\}\s*\\end\{figure\}')
    check('framebreak: list items joined, no stray period', text,
          r'colored text are removed\. Overlay-only content is kept but tag is '
          r'stripped\. Structural markup')
    check('framesubtitle stripped whole', text, r'Subtitle with', present=False)
    check('no framesubtitle leftover', text, r'\}\$\}\s*(?:\\alert\{)?\\textbf\{Nested alert', present=False)
    check('nested alert kept',         text, r'\\textbf\{Nested alert\}')
    check('nested textcolor kept',     text, r'\$x\^\{2\}\$ colored')
    check('nested only kept',          text, r'\\emph\{overlay text\}')
    check('nested structure kept',     text, r'\\textit\{structured\}')
    check('escaped brace in arg',      text, r'open \\\{ brace\.')
    check('setlength both args gone',  text, r'\{1em\}', present=False)
    check('vspace* stripped',          text, r'\{2pt\}', present=False)
    check('conclusions section',       text, r'\\section\{Conclusions\}')
    check('figure environment',        text, r'\\begin\{figure\}')
    check('table environment',         text, r'\\begin\{tabular\}')
    # tabular wrapped in a table float, caption above (AGU: no [h], no centering)
    check('table float wrapper',       text,
          r'\\begin\{table\}\s*\\caption\{Comparison of forecast')
    check('table label kept',          text, r'\\label\{tab:summary\}')
    check('no bare caption after tabular', text,
          r'\\end\{tabular\}\s*\\caption', present=False)

    # --- appendix (2 sections -> auto-lettered A, B) ---
    check('appendix cmd',              text, r'^\\appendix\s*$', flags=re.MULTILINE)
    check('appendix A title',          text, r'\\section\{Extended Derivation\}')
    check('appendix A subsection',     text, r'\\subsection\{Boundary conditions\}')
    check('appendix B title (no "Appendix" prefix stripped -- none present)',
          text, r'\\section\{Statistical Significance Details\}')
    check('appendix figure',           text, r'test_appendix_figure\.pdf')
    check('appendix caption',          text, r'Field significance test results')
    check('no leaked "Appendix A:" prefix in section title', text,
          r'\\section\{Appendix', present=False)
    # AGU template order: body -> Appendix -> Open Research/COI/Acknowledgments
    # -> References (opposite side of the endmatter from AMS)
    app_pos  = text.find(r'\appendix')
    or_pos   = text.find(r'\section*{Open Research Section}')
    if app_pos == -1 or or_pos == -1:
        _failures.append('  FAIL  appendix-before-endmatter: markers not found')
    elif not (app_pos < or_pos):
        _failures.append('  FAIL  appendix-before-endmatter: \\appendix must '
                         'precede \\section*{Open Research Section}')

    # --- endmatter sentinels ---
    check('open research section',     text, r'\\section\*\{Open Research Section\}')
    check('open research content',     text, r'zenodo\.org/record/test')
    check('COI section',               text, r'\\section\*\{Conflict of Interest\}')
    check('acknowledgments cmd',       text, r'\\acknowledgments')
    check('acks content',              text, r'NSF grant AGS-0000000')
    _check_list_comments(text)
    _check_nested_lists(text)
    check('bibliography',              text, r'\\bibliography\{refs\}')
    n_bib = len(re.findall(r'\\bibliography\{refs\}', text))
    if n_bib != 1:
        _failures.append(f'  FAIL  bibliography count: expected 1, got {n_bib} '
                          '(source places \\bibliography{} outside a frame)')

    # --- SI header ---
    check('SI clearpage+counter',      text, r'\\clearpage\s+\\setcounter\{page\}\{1\}')
    check('SI title',                  text, r'Supporting Information for')
    # 3 SI figures: two \fig{} frames + one two-panel \includegraphics frame
    # (counts floats, not graphics -- the two panels are one figure)
    check('SI figures S1 to S4',       text, r'\\item Figures S1 to S4')
    check('SI checklist placeholder filled', text, r'SI_CHECKLIST_PLACEHOLDER',
          present=False)
    check('SI table S1 singular',      text, r'\\item Table S1')
    check('SI text commented out',     text, r'%\\item Text S1 to Sx')


# ---------------------------------------------------------------------------
# AMS checks
# ---------------------------------------------------------------------------

def _check_texcount_abstract_only(text):
    """texcount invariant for AMS output: the "words outside text" counter
    holds only the abstract (the _top_ subcount, before the first section),
    with no caption words in any other subcount, and no parse errors."""
    if shutil.which('texcount') is None:
        print('  SKIP  texcount not on PATH')
        return
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / 'm.tex'
        f.write_text(text)
        res = subprocess.run(['texcount', '-sum=1,1,0,0,0,1,1', '-sub', str(f)],
                             capture_output=True, text=True)
    out = res.stdout
    subs = re.findall(r'^\s+(\d+)\+(\d+)\+(\d+) \([^)]*\) (.*)$', out, re.MULTILINE)
    top = [int(c) for _, _, c, name in subs if name == '_top_']
    others = sum(int(c) for _, _, c, name in subs if name != '_top_')
    outside = re.search(r'Words outside text \(captions, etc\.\): (\d+)', out)
    if 'rror' in out or not top or not outside:
        _failures.append('  FAIL  texcount abstract-only: errors or missing '
                         f'counts in texcount output:\n{out}')
    elif top[0] == 0 or others or int(outside.group(1)) != top[0]:
        _failures.append(f'  FAIL  texcount abstract-only: _top_={top[0]}, '
                         f'caption words elsewhere={others}, '
                         f'outside-text total={outside.group(1)}')


def check_manuscript(text):
    check('column env tags stripped', text, r'\\(begin|end)\{column\}', present=False)
    check('column env content kept',  text, r'Left column environment content')
    # --- preamble metadata ---
    check('AMS docclass',              text, r'\\documentclass\{ametsocV6\.1\}')
    check('author One aff a',          text, r'Author One,\\aff\{a\}')
    check('author Two aff b',          text, r'Author Two,\\aff\{b\}')
    check('author Three aff a,b',      text, r'and Author Three\\aff\{a,b\}')
    check('affiliation aff{a} text',   text, r'\\aff\{a\}\{Department of Atmospheric Science')
    check('affiliation aff{b} text',   text, r'\\aff\{b\}\{Institute of Oceanography')
    check('corresponding author',      text, r'\\correspondingauthor\{')
    check('email sentinel',            text, r'author@university\.edu')
    check('amsmath pkg',               text, r'\\usepackage\{amsmath\}')
    check('bm pkg',                    text, r'\\usepackage\{bm\}')
    check('booktabs pkg',              text, r'\\usepackage\{booktabs\}')
    check('multirow pkg',              text, r'\\usepackage\{multirow\}')
    check('no appendixnumberbeamer',   text, r'appendixnumberbeamer', present=False)
    check('bibliographystyle kept',    text, r'\\bibliographystyle\{plainnat\}')
    n_bib = len(re.findall(r'\\bibliography\{refs\}', text))
    if n_bib != 1:
        _failures.append(f'  FAIL  bibliography count: expected 1, got {n_bib} '
                          '(source places \\bibliography{} outside a frame)')

    # --- abstract ---
    check('abstract command',          text, r'\\abstract\{')
    check('abstract text',             text, r'Beamer-to-manuscript conversion')

    # --- commented \statement from Plain Language Summary ---
    check('statement commented',       text, r'^%\\statement', flags=re.MULTILINE)
    check('statement PLS text',        text, r'^%  Scientific papers often begin',
          flags=re.MULTILINE)

    # --- AGU-only front matter consumed, not leaked into the body ---
    check('no Key points section',     text, r'\\section\*?\{Key points\}', present=False)
    check('no PLS section',            text, r'\\section\*?\{Plain Language', present=False)

    # --- endmatter from sentinels ---
    check('acknowledgments cmd',       text, r'^\\acknowledgments', flags=re.MULTILINE)
    check('acks content',              text, r'NSF grant AGS-0000000')
    _check_list_comments(text)
    _check_nested_lists(text)
    check('COI folded into acks',      text, r'declare no conflicts of interest')
    check('datastatement cmd',         text, r'^\\datastatement', flags=re.MULTILINE)
    check('datastatement content',     text, r'zenodo\.org/record/test')
    # endmatter must precede the bibliography
    ds_pos  = text.find(r'\datastatement')
    bib_pos = text.find(r'\bibliography{refs}')
    if ds_pos == -1 or bib_pos == -1 or not (ds_pos < bib_pos):
        _failures.append('  FAIL  endmatter-before-bib: \\datastatement must '
                         'precede \\bibliography{}')
    # AMS's word limit counts acknowledgments (and appendixes) -- confirms
    # the §2b fix removed the stray %TC:ignore that used to wrap this block
    check('acknowledgments NOT tc-ignored', text,
          r'%TC:ignore\s*\\acknowledgments', present=False)
    # abstract counted separately: routed to texcount's "outside text"
    # counter and left outside the front-matter ignore block
    check('abstract tc macro directive', text,
          r'^%TC:macro \\abstract \[other\]$', flags=re.MULTILINE)
    check('abstract outside tc-ignore', text,
          r'%TC:endignore\s*\\abstract\{.*?\}\s*%TC:ignore\s*\\maketitle\s*%TC:endignore',
          flags=re.DOTALL)
    # verbatim-passthrough float: caption still tc-ignored in main text...
    check('prebuilt float caption tc-ignored', text,
          r'^%TC:ignore\n\\caption\{Prebuilt float caption.*?\}\n%TC:endignore$',
          flags=re.MULTILINE)
    # ...but not inside the SI, where a per-caption pair would flip the
    # outer SI ignore toggle off
    check('SI prebuilt caption NOT re-wrapped', text,
          r'%TC:ignore\s*\\caption\{SI prebuilt caption', present=False)
    _check_texcount_abstract_only(text)

    # --- appendix (2 sections -> auto-lettered A, B) ---
    check('appendix[A] cmd',           text, r'\\appendix\[A\]')
    check('appendixtitle A',           text, r'\\appendixtitle\{Extended Derivation\}')
    check('appendix A subsection',     text, r'\\subsection\{Boundary conditions\}')
    check('appendix[B] cmd',           text, r'\\appendix\[B\]')
    check('appendixtitle B',           text,
          r'\\appendixtitle\{Statistical Significance Details\}')
    check('appendix figure',           text, r'test_appendix_figure\.pdf')
    check('appendix caption tc-ignored', text,
          r'%TC:ignore\s*\\caption\{Field significance test results.*?%TC:endignore',
          flags=re.DOTALL)
    check('appendix NOT tc-ignored',   text,
          r'%TC:ignore\s*\\appendix', present=False)
    # AMS template order: Acknowledgments -> Data statement -> Appendix ->
    # References (opposite side of the endmatter from AGU)
    app_pos = text.find(r'\appendix[A]')
    if ds_pos == -1 or app_pos == -1 or bib_pos == -1:
        _failures.append('  FAIL  datastatement-appendix-bib order: markers not found')
    elif not (ds_pos < app_pos < bib_pos):
        _failures.append('  FAIL  datastatement-appendix-bib order: \\appendix must '
                         'sit between \\datastatement and \\bibliography{}')

    # --- body ---
    check('intro section',             text, r'\\section\{Introduction\}')
    check('methods section',           text, r'\\section\{Methods\}')
    check('results section',           text, r'\\section\{Results\}')
    check('nested-brace subsection',   text, r'\\subsection\{BSS\$_\\text\{c\}\$ by lead\}')
    check('beamer markup fully unwrapped', _body(text),
          r'\\(?:alert|structure|only|textcolor|framesubtitle)\b', present=False)
    check_user_macros(text)
    check('list display math: no period after \\]', text,
          r'R = a/b\\,\.\s*\\\]\s*(?:\\end\{linenomath\*\}\s*)?The labeled')
    check('list display math: no period after labeled equation', text,
          r'Q = c/d \.\\label\{eq:listratio\}\s*\\end\{equation\}\s*'
          r'(?:\\end\{linenomath\*\}\s*)?Ratio items end here\.')
    check('list item ending in closing quote: no extra period', text,
          r"not clear to us why\.'' *\n")
    check('framebreak stripped', _body(text), r'\\framebreak', present=False)
    check('side caption not loose after float', text,
          r'\\end\{figure\}\s*(?:%TC:ignore\s*)?\\caption\{Side caption', present=False)
    check('side caption moved into float', text,
          r'test_figure_4\.pdf\}\s*(?:%TC:ignore\s*)?\\caption\{Side caption\s+beside the '
          r'float\.\}\s*(?:%TC:endignore\s*)?\\label\{fig:side\}\s*\\end\{figure\}')
    check('framebreak: list items joined, no stray period', text,
          r'colored text are removed\. Overlay-only content is kept but tag is '
          r'stripped\. Structural markup')
    check('framesubtitle stripped whole', text, r'Subtitle with', present=False)
    check('no framesubtitle leftover', text, r'\}\$\}\s*(?:\\alert\{)?\\textbf\{Nested alert', present=False)
    check('nested alert kept',         text, r'\\textbf\{Nested alert\}')
    check('nested textcolor kept',     text, r'\$x\^\{2\}\$ colored')
    check('nested only kept',          text, r'\\emph\{overlay text\}')
    check('nested structure kept',     text, r'\\textit\{structured\}')
    check('escaped brace in arg',      text, r'open \\\{ brace\.')
    check('setlength both args gone',  text, r'\{1em\}', present=False)
    check('vspace* stripped',          text, r'\{2pt\}', present=False)
    check('figure environment',        text, r'\\begin\{figure\}')
    check('table environment',         text, r'\\begin\{tabular\}')
    # tabular wrapped in a table float; AMS excludes table captions from the
    # word count, so the caption is %TC:ignore-wrapped like figure captions
    check('table float wrapper',       text,
          r'\\begin\{table\}\s*\\centering\s*%TC:ignore\s*'
          r'\\caption\{Comparison of forecast')
    # no [h] on generated AMS floats: a tall [h] figure blocks the float
    # queue and drifts pages from its first citation
    check('no [h] placement on floats', text,
          r'\\begin\{(figure|table)\}\[h\]', present=False)
    check('table label kept',          text, r'\\label\{tab:summary\}')
    check('bibliography',              text, r'\\bibliography\{refs\}')
    # bibliography must precede supplemental content (not end up after it)
    bib_pos  = text.find(r'\bibliography{refs}')
    si_pos   = text.find('test_si_figure_1')
    if bib_pos == -1 or si_pos == -1:
        _failures.append('  FAIL  bib-before-SI: markers not found for ordering check')
    elif not (bib_pos < si_pos):
        _failures.append('  FAIL  bib-before-SI: \\bibliography{} appears AFTER supplemental content')

    # --- Supplemental material title page (mirrors AGU's SI header) ---
    check('SI titlepage heading',      text, r'Supplemental material for:')
    check('SI titlepage title',        text, r'Full Test Title for Conversion Scripts')
    check('SI titlepage authors',      text,
          r'Author One\\aff\{a\}, Author Two\\aff\{b\}, and Author Three\\aff\{a,b\}')
    check('SI titlepage nested-brace aff', text,
          r"\\aff\{b\}Institute of Oceanography, Second Universit\{\\'e\}, Seattle")
    check('SI titlepage corr author',  text, r'Corresponding author\}: Author One, author@university\.edu')
    check('SI titlepage page reset',   text, r'\\setcounter\{page\}\{1\}')
    si_title_pos = text.find('Supplemental material for:')
    if si_title_pos == -1 or bib_pos == -1 or si_pos == -1:
        _failures.append('  FAIL  SI-titlepage-order: markers not found for ordering check')
    elif not (bib_pos < si_title_pos < si_pos):
        _failures.append('  FAIL  SI-titlepage-order: title page must sit between '
                         '\\bibliography{} and the SI content')

    # --- no AGU-specific transforms ---
    check('no \\citeA',                text, r'\\citeA\{',         present=False)
    check('no linenomath',             text, r'linenomath',         present=False)
    check('no keypoints env',          text, r'\\begin\{keypoints\}', present=False)
    check('no AGU journalname',        text, r'\\journalname\{',    present=False)


# ---------------------------------------------------------------------------
# extract_main.py checks
# ---------------------------------------------------------------------------

def check_extract_main(text):
    # --- SI removed ---
    check('SI section removed',       text, r'Supporting Information', present=False)
    check('SI figure removed',        text, r'si_plotA', present=False)
    check('second SI figure removed', text, r'si_plotB', present=False)
    check('SI equation removed',      text, r'\\begin\{equation\}', present=False)
    check('SI table removed',         text, r'\\begin\{table\}', present=False)
    check('SI sentinel consumed',     text, r'%%\s*SI_BEGIN', present=False)

    # --- exactly one trailing \end{document} ---
    n_end = len(re.findall(r'\\end\{document\}', text))
    if n_end != 1:
        _failures.append(f'  FAIL  single \\end{{document}}: expected 1, got {n_end}')

    # --- .bbl inlined, \bibliography{}/\bibliographystyle{} commented out ---
    check('bibliographystyle commented',  text, r'^%\\bibliographystyle\{plainnat\}', flags=re.MULTILINE)
    check('bibliography commented',       text, r'^%\\bibliography\{refs\}', flags=re.MULTILINE)
    check('bbl content inlined',          text, r'smith2020')
    n_thebib = len(re.findall(r'\\begin\{thebibliography\}', text))
    if n_thebib != 1:
        _failures.append(f'  FAIL  thebibliography count: expected 1, got {n_thebib}')

    # --- %TC:ignore re-closed (its %TC:endignore was inside the removed SI) ---
    n_ignore    = len(re.findall(r'^[ \t]*%TC:ignore[ \t]*$', text, re.MULTILINE))
    n_endignore = len(re.findall(r'^[ \t]*%TC:endignore[ \t]*$', text, re.MULTILINE))
    if n_ignore != n_endignore:
        _failures.append(
            f'  FAIL  TC:ignore balance: {n_ignore} %TC:ignore vs '
            f'{n_endignore} %TC:endignore')
    check('TC:endignore before \\end{document}', text,
          r'%TC:endignore\s*\\end\{document\}')
    # trailing \clearpage before the SI label block would put its \label
    # writes on an empty, never-shipped page (SI refs stay undefined)
    check('no dangling \\clearpage before SI label block', text,
          r'\\clearpage(?:\s|%TC:\w+)*\{\\renewcommand', present=False)

    # --- main-text figures retained ---
    check('main figure 1 retained',   text, r'plotA\.pdf')
    check('main figure 2 retained',   text, r'plotB1\.pdf')

    # --- appendix is main text: retained (unlike SI), its ref ("A1", not
    # "S...") is left unchanged rather than swept into the SI label block ---
    check('appendix figure retained', text, r'plotApp\.pdf')
    check('appendix cmd retained',    text, r'^\\appendix\s*$', flags=re.MULTILINE)
    check('appendix title retained',  text, r'\\appendixtitle\{Extended Derivation\}')
    check('ref to appendix fig unchanged (A1, not SI)', text,
          r'Figure~\\ref\{fig:app1\}')
    check('appendix label NOT reconstructed as SI', text,
          r'\\label\{fig:app1\}')
    check('no bogus SI reconstruction for A1 ref', text,
          r'\\refstepcounter\{figure\}\\label\{fig:app1\}', present=False)

    # --- \ref{}/\eqref{}/\Cref{} to SI labels left UNCHANGED in text ---
    check('ref to SI figure unchanged', text, r'Figure~\\ref\{fig:si1\}')
    check('ref to SI table unchanged',  text, r'Table~\\ref\{tab:si1\}')
    check('eqref to SI eq unchanged',   text, r'Eq\.~\\eqref\{eq:si1\}')
    check('Cref to SI label unchanged', text, r'\\Cref\{fig:si1\}')
    check('multi-label Cref unchanged', text, r'\\Cref\{fig:si1,fig:si2\}')
    check('mixed cref unchanged',       text, r'\\cref\{fig:main1,fig:si2\}')

    # --- \pageref{} to SI label flattened to literal page number ---
    check('pageref to SI fig -> 2',     text, r'page~2')
    check('no EMref wrapper left behind', text, r'\\EMref', present=False)

    # --- reconstructed \label{} block for SI refs, wrapped in %TC:ignore ---
    check('SI label reconstruction: fig:si1', text,
          r'\\renewcommand\\thefigure\{S1\}\\refstepcounter\{figure\}\\label\{fig:si1\}')
    check('SI label reconstruction: tab:si1', text,
          r'\\renewcommand\\thetable\{S1\}\\refstepcounter\{table\}\\label\{tab:si1\}')
    check('SI label reconstruction: eq:si1', text,
          r'\\renewcommand\\theequation\{S1\}\\refstepcounter\{equation\}\\label\{eq:si1\}')
    check('SI label reconstruction: fig:si2 (from multi-label ref)', text,
          r'\\renewcommand\\thefigure\{S2\}\\refstepcounter\{figure\}\\label\{fig:si2\}')

    # --- \ref{} to a main-text label left unchanged ---
    check('ref to main figure unchanged', text, r'\\ref\{fig:main1\}')

    # --- stale \ref left unchanged (warn-and-skip on missing .aux entry) ---
    check('stale ref unchanged',          text, r'\\ref\{fig:stale\}')


# ---------------------------------------------------------------------------
# extract_main.py figure-rewrite unit test (no pdflatex/pdfcrop required)
# ---------------------------------------------------------------------------

_FIGURE_REWRITE_SAMPLE = r"""
\begin{figure}
  \includegraphics[width=\linewidth]{plotA.pdf}
  \caption{A}
  \label{fig:a}
\end{figure}

\begin{figure}
  \includegraphics[width=0.49\linewidth]{plotB1.pdf}
  \includegraphics[width=0.49\linewidth]{plotB2.pdf}
  \caption{B}
  \label{fig:b}
\end{figure}

% \begin{figure}
% \includegraphics{template_example.pdf}
% \caption{C}
% \end{figure}
"""


def check_sentinel_aliases_unit():
    """Both sentinel spellings (generic canonical + legacy AGU_*) must be
    accepted.  The end-to-end runs cover generic DATA/EMAIL and legacy
    COI/ACKS; this covers the remaining combinations."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    from beamer_common import extract_sentinel_block, extract_email

    cases = [
        ('DATA', '%% DATA_BEGIN\nX\n%% DATA_END\n'),
        ('DATA', '%% AGU_OPENRESEARCH_BEGIN\nX\n%% AGU_OPENRESEARCH_END\n'),
        ('COI',  '%% COI_BEGIN\nX\n%% COI_END\n'),
        ('COI',  '%% AGU_COI_BEGIN\nX\n%% AGU_COI_END\n'),
        ('ACKS', '%% ACKS_BEGIN\nX\n%% ACKS_END\n'),
        ('ACKS', '%% AGU_ACKS_BEGIN\nX\n%% AGU_ACKS_END\n'),
    ]
    for label, src in cases:
        block = extract_sentinel_block(src, label)
        if block is None or 'X' not in block[2]:
            _failures.append(f'  FAIL  sentinel alias: {label} not extracted '
                             f'from {src.splitlines()[0]!r}')

    for src in ('%% EMAIL: a@b.edu\n', '%% AGU_EMAIL: a@b.edu\n'):
        if extract_email(src) != 'a@b.edu':
            _failures.append(f'  FAIL  email alias: not extracted from '
                             f'{src.strip()!r}')


_FIGURE_PASSTHROUGH_SAMPLE = (
    'abcd\\begin{figure}\n'
    '  \\includegraphics{existing.pdf}\n'
    '  \\caption{Existing}\n'
    '  \\label{fig:existing}\n'
    '\\end{figure}\n'
    '\n'
    '\\includegraphics{bare.pdf}\n'
    '\\caption{Bare}\n'
)


def check_restructure_figures_passthrough_unit():
    r"""A pre-existing hand-authored \begin{figure}...\end{figure} block must
    pass through _restructure_figures unchanged, and a bare \includegraphics
    after it must still get wrapped into a new figure environment.

    Regression test for the 2026-08-22 crash: the pass-through branch called
    re.search(pattern, text, fig_begin) with fig_begin (a match offset) as
    the third positional arg, which re.search interprets as `flags`, not a
    start position.  fig_begin=4 (the offset used here) has re.LOCALE's bit
    set, which raised `ValueError: cannot use LOCALE flag with a str
    pattern` under the old code -- this fixture is a real repro, not just
    coverage padding. See specs/beamer_to_ams_spec.md 2026-08-22 sync-log row.
    """
    sys.path.insert(0, str(SCRIPTS_DIR))
    import beamer_common as bc

    try:
        result = bc._restructure_figures(_FIGURE_PASSTHROUGH_SAMPLE)
    except ValueError as e:
        _failures.append(f'  FAIL  _restructure_figures raised on pre-existing '
                         f'figure block: {e}')
        return

    check('existing figure passed through unchanged', result,
          r'\\begin\{figure\}\n  \\includegraphics\{existing\.pdf\}\n'
          r'  \\caption\{Existing\}\n  \\label\{fig:existing\}\n\\end\{figure\}')
    check('bare includegraphics still wrapped', result,
          r'\\begin\{figure\}\[h\]\s*\\centering\s*\\includegraphics\{bare\.pdf\}'
          r'\s*\\caption\{Bare\}')


_NO_INST_SRC = r"""
\documentclass{beamer}
\title{No-inst Deck}
\author{First Author and Second Author}
\institute{Shared Institution, City}
\begin{document}
\begin{frame}{A}
Text.
\end{frame}
\end{document}
"""


def check_caption_move_unit():
    r"""A caption after a captionless float moves in safely (review 2026-12-25)."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    import beamer_common as bc

    def conv(src, tcignore=True):
        return bc.transform_content(src, {'caption_tcignore': tcignore})

    fig = '\\begin{figure}\n\\includegraphics{a.pdf}\n\\end{figure}\n'
    cap = '\\captionof{figure}{Cap}\\label{fig:a}\n'
    float_re = (r'^\\begin\{figure\}\n\\includegraphics\{a\.pdf\}\n%TC:ignore\n'
                r'\s*\\caption\{Cap\}\n%TC:endignore\n\s*\\label\{fig:a\}\n\\end\{figure\}$')

    # Text directly above the float: must not be joined onto the %TC lines
    check('caption move: text directly above float', conv('Intro text.\n' + fig + cap + 'After.'),
          float_re, flags=re.MULTILINE)
    check('caption move: float inside an item',
          conv('\\begin{itemize}\n\\item Text\n' + fig + cap + '\\end{itemize}'),
          float_re, flags=re.MULTILINE)
    check('bare graphic + caption on a text line: %TC flush-left',
          conv('Intro text. \\includegraphics{a.pdf}\\captionof{figure}{Cap}'),
          r'^%TC:ignore\n\s*\\caption\{Cap\}\n%TC:endignore$', flags=re.MULTILINE)

    # A table caption beside the float belongs to the table
    tab = '\\begin{tabular}{c}x\\end{tabular}\n'
    for name, c, t in [
            ('captionof{table}', '\\captionof{table}{Tcap}\\label{tab:x}\n', tab),
            ('plain caption', '\\caption{Tcap}\\label{tab:x}\n', tab),
            ('resizebox', '\\caption{Tcap}\\label{tab:x}\n',
             '\\resizebox{\\linewidth}{!}{' + tab.strip() + '}\n')]:
        out = conv(fig + c + t)
        check(f'table caption stays with table ({name})', out,
              r'\\begin\{table\}(?:(?!\\end\{table\}).)*\\caption\{Tcap\}'
              r'(?:(?!\\end\{table\}).)*\\label\{tab:x\}', flags=re.DOTALL)
        check(f'table caption not in figure ({name})', out,
              r'\\begin\{figure\}(?:(?!\\end\{figure\}).)*Tcap', present=False, flags=re.DOTALL)
    # Same rule for a bare \includegraphics
    bare = '\\includegraphics{a.pdf}\n'
    for name, c in [('captionof{table}', '\\captionof{table}{Tcap}\\label{tab:x}\n'),
                    ('plain caption', '\\caption{Tcap}\\label{tab:x}\n')]:
        out = conv(bare + c + tab)
        check(f'bare graphic: table caption stays with table ({name})', out,
              r'\\begin\{table\}(?:(?!\\end\{table\}).)*\\caption\{Tcap\}'
              r'(?:(?!\\end\{table\}).)*\\label\{tab:x\}', flags=re.DOTALL)
        check(f'bare graphic: table caption not in figure ({name})', out,
              r'\\begin\{figure\}(?:(?!\\end\{figure\}).)*Tcap', present=False, flags=re.DOTALL)
    check('bare graphic: captionof{figure} before tabular goes to figure', conv(bare + cap + tab),
          r'\\caption\{Cap\}\n%TC:endignore\n\s*\\label\{fig:a\}\n\\end\{figure\}')
    # An image of a table (no tabular in the frame) keeps its \captionof{table}
    for name, g in [('float', fig), ('bare', bare)]:
        check(f'image of a table keeps its caption ({name})',
              conv(g + '\\captionof{table}{Tcap}\\label{tab:x}\n'),
              r'\\caption\{Tcap\}\n%TC:endignore\n\s*\\label\{tab:x\}\n\\end\{figure\}')
    # ... but a \captionof{figure} is the figure's even with a tabular after it
    check('captionof{figure} before tabular goes to figure', conv(fig + cap + tab),
          float_re, flags=re.MULTILINE)

    # A label already in the float must follow the moved caption
    out = conv('\\begin{figure}\n\\includegraphics{a.pdf}\n\\label{fig:a}\n\\end{figure}\n'
               '\\captionof{figure}{Cap}')
    check('label in float moved after caption', out, float_re, flags=re.MULTILINE)
    check('label in float not duplicated', out, r'\\label.*\\label', present=False, flags=re.DOTALL)

    # An already captioned float is untouched
    done = '\\begin{figure}\n\\includegraphics{a.pdf}\n\\captionof{figure}{In}\n\\end{figure}'
    check('captioned float does not take a second caption', conv(done + '\n' + cap),
          r'\\caption\{In\}\n\\end\{figure\}')


def check_nested_list_markup_unit():
    r"""Beamer list syntax and wrapped nested lists (review 2026-12-25)."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    import beamer_common as bc

    out = bc.transform_content(
        '\\begin{itemize}[<+->]\n\\item<1-> Outer:\n'
        '\\begin{enumerate}[(a)]\n\\item<2-| alert@3> x\n\\item<3->[L] y $a<b$\n\\end{enumerate}\n'
        '\\item last\n\\end{itemize}')
    check('list overlay specs / Beamer options stripped', out,
          r'\AOuter:\n\n\\begin\{enumerate\}\n\\item x\n\\item\[L\] y \$a<b\$\n'
          r'\\end\{enumerate\}\n\nlast\.\Z')

    nested = '\\begin{itemize}\\item x\\end{itemize}'
    for name, body in [('block', '\\begin{block}{T}' + nested + '\\end{block}'),
                       ('center', '\\begin{center}\n' + nested + '\n\\end{center}'),
                       ('group', '{\\small ' + nested + '}')]:
        out = bc.transform_content(
            '\\begin{itemize}\\item a ' + body + ' \\item c\\end{itemize}')
        check(f'wrapped nested list ({name}): no stray period', out,
              r'(?:^|\})\s*\.', present=False, flags=re.MULTILINE)
        check(f'wrapped nested list ({name}): next item is a paragraph', out,
              r'\n\nc\.\Z')


def check_multi_inst_unit():
    r"""\inst{3,4}: the comma is not an author separator, and every
    affiliation is kept, for each author-list style."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    from beamer_to_ams import _parse_authors_affiliations
    from beamer_to_agu import _parse_authors_affiliations_agu

    institutes = (r'\institute{\inst{1} Aff One \and \inst{3} Aff Three '
                  r'\and \inst{4} Aff Four}')
    for style, byline in [
            ('and', r'A One\inst{1} and B Two\inst{3,4} and C Three\inst{4, 1}'),
            ('comma', r'A One\inst{1}, B Two\inst{3, 4}, and C Three\inst{4,1}'),
            ('Beamer and', r'A One\inst{1} \and B Two\inst{3,4} \and C Three\inst{4,1}'),
            ('repeated inst', r'A One\inst{1}, B Two\inst{3}\inst{4}, C Three\inst{4}\inst{1}')]:
        src = '\\author{' + byline + '}\n' + institutes
        # AMS letters are assigned by first appearance and listed in order
        authors, aff_block = _parse_authors_affiliations(src)
        if authors != [('A One', 'a'), ('B Two', 'b,c'), ('C Three', 'a,c')]:
            _failures.append(f'  FAIL  multi-inst AMS ({style}): got {authors}')
        check(f'multi-inst AMS affiliations ({style})', aff_block,
              r'\\aff\{a\}\{Aff One\}\\\\\s*\\aff\{b\}\{Aff Three\}\\\\\s*\\aff\{c\}\{Aff Four\}')
        block, lines, _ = _parse_authors_affiliations_agu(src)
        if block != r'\authors{A One\affil{1}, B Two\affil{3,4}, and C Three\affil{4,1}}':
            _failures.append(f'  FAIL  multi-inst AGU ({style}): got {block}')
        if lines != [r'\affiliation{1}{Aff One}', r'\affiliation{3}{Aff Three}',
                     r'\affiliation{4}{Aff Four}']:
            _failures.append(f'  FAIL  multi-inst AGU affiliations ({style}): got {lines}')


def check_noinst_fallback_unit():
    r"""\author{} without \inst{} markup: all authors share the single
    \institute{} text; the placeholder is used only when \institute{} is
    absent too."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    from beamer_to_ams import _parse_authors_affiliations
    from beamer_to_agu import _parse_authors_affiliations_agu

    authors, aff_block = _parse_authors_affiliations(_NO_INST_SRC)
    if [aff for _, aff in authors] != ['a', 'a']:
        _failures.append('  FAIL  no-inst AMS: both authors should share '
                         f'aff a, got {authors}')
    check('no-inst AMS institute kept', aff_block, r'Shared Institution, City')
    check('no-inst AMS no placeholder', aff_block,
          r'Department, Institution', present=False)

    authors_block, aff_lines, _corr = _parse_authors_affiliations_agu(_NO_INST_SRC)
    check('no-inst AGU shared affil 1', authors_block,
          r'First Author\\affil\{1\} and Second Author\\affil\{1\}')
    if len(aff_lines) != 1 or 'Shared Institution, City' not in aff_lines[0]:
        _failures.append('  FAIL  no-inst AGU: expected one shared '
                         f'affiliation, got {aff_lines}')

    # No \author{} at all: placeholder author in both formats (AGU used to
    # raise IndexError; AMS emitted an empty \authors{})
    no_author_src = '\\documentclass{beamer}\n\\title{T}\n\\begin{document}\n\\end{document}\n'
    try:
        authors, _ = _parse_authors_affiliations(no_author_src)
        if authors != [('First Last', 'a')]:
            _failures.append(f'  FAIL  no-author AMS: expected placeholder, got {authors}')
        authors_block, _, corr = _parse_authors_affiliations_agu(no_author_src)
        check('no-author AGU placeholder', authors_block,
              r'\\authors\{First Last\\affil\{1\}\}')
        if corr[0] != 'First Last':
            _failures.append(f'  FAIL  no-author AGU: corresponding author {corr}')
    except Exception as exc:
        _failures.append(f'  FAIL  no-author parse raised {exc!r}')


_NO_SI_DECK = r"""
\documentclass{beamer}
\title{No SI Deck}
\author{Solo Author}
\institute{Some Institute}
%% EMAIL: solo@example.edu
\begin{document}
\section{Results}
\begin{frame}{Result}
Body text.
\end{frame}

\bibliographystyle{plainnat}
\bibliography{refs}
\end{document}
"""


def check_default_packages_unit():
    r"""passthrough_preamble_block adds each default package the deck does
    not load itself, after the deck's own lines -- not only when the deck
    loads no allowlisted package at all."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    from beamer_common import passthrough_preamble_block
    dflt = r'\usepackage{amsmath,amssymb}'
    def block(pre):
        return passthrough_preamble_block(
            '\\documentclass{beamer}\n' + pre + '\\begin{document}\n', dflt)
    check('defaults: booktabs-only deck gets amsmath', block('\\usepackage{booktabs}\n'),
          r'\\usepackage\{booktabs\}\n\\usepackage\{amsmath,amssymb\}')
    check('defaults: deck amsmath options kept, only amssymb added',
          block('\\usepackage[fleqn]{amsmath}\n'),
          r'\A\\usepackage\[fleqn\]\{amsmath\}\n\\usepackage\{amssymb\}\Z')
    check('defaults: nothing added when both loaded',
          block('\\usepackage{amsmath,amssymb}\n'),
          r'\A\\usepackage\{amsmath,amssymb\}\Z')
    check('defaults: mathtools options precede added amsmath',
          block('\\usepackage[fleqn]{mathtools}\n'),
          r'\A\\usepackage\[fleqn\]\{mathtools\}\n\\usepackage\{amsmath,amssymb\}\Z')


def check_no_si_paths():
    """A deck without an SI section: the AGU converter must not emit the SI
    scaffold or %% SI_BEGIN, and extract_main --no-si must still package the
    resulting manuscript."""
    with tempfile.TemporaryDirectory() as tmpdir:
        deck = Path(tmpdir) / 'no_si.tex'
        deck.write_text(_NO_SI_DECK)
        out = Path(tmpdir) / 'no_si_agu.tex'
        result = subprocess.run(
            [PYTHON, str(SCRIPTS_DIR / 'beamer_to_agu.py'), str(deck), str(out)],
            capture_output=True, text=True)
        if result.returncode != 0:
            _failures.append(f'  FAIL  no-SI AGU convert exited '
                             f'{result.returncode}:\n{result.stderr}')
            return
        text = out.read_text()
        check('no-SI: scaffold absent', text,
              r'Supporting Information for', present=False)
        check('no-SI: sentinel absent', text, r'%% SI_BEGIN', present=False)
        check('no-SI: endmatter still emitted', text,
              r'\\section\*\{Open Research Section\}')
        # Beamer loads amsmath implicitly, so a deck that never loads it can
        # still use \text; the AGU class does not load it either.
        check('no-SI: AGU default amsmath', text, r'\\usepackage\{amsmath,amssymb\}')
        n_bib = len(re.findall(r'\\bibliography\{refs\}', text))
        if n_bib != 1:
            _failures.append(f'  FAIL  no-SI AGU: bibliography count expected 1, got {n_bib}')

        ams_out = Path(tmpdir) / 'no_si_manuscript.tex'
        result = subprocess.run(
            [PYTHON, str(SCRIPTS_DIR / 'beamer_to_ams.py'), str(deck), str(ams_out)],
            capture_output=True, text=True)
        if result.returncode != 0:
            _failures.append(f'  FAIL  no-SI AMS convert exited '
                             f'{result.returncode}:\n{result.stderr}')
        else:
            ams_text = ams_out.read_text()
            check('no-SI: AMS default amsmath', ams_text,
                  r'\\usepackage\{amsmath,amssymb\}')
            n_bib_ams = len(re.findall(r'\\bibliography\{refs\}', ams_text))
            if n_bib_ams != 1:
                _failures.append(f'  FAIL  no-SI AMS: bibliography count expected 1, got {n_bib_ams}')

        subdir = Path(tmpdir) / 'SUBMIT'
        result = subprocess.run(
            [PYTHON, str(SCRIPTS_DIR / 'extract_main.py'), str(out),
             '--outdir', str(subdir), '--no-figures', '--no-bib', '--no-si',
             '--no-compile'],
            capture_output=True, text=True)
        if result.returncode != 0:
            _failures.append(f'  FAIL  extract_main --no-si exited '
                             f'{result.returncode}:\n{result.stderr}')
            return
        main_tex = subdir / 'main.tex'
        if not main_tex.exists():
            _failures.append('  FAIL  extract_main --no-si: main.tex not written')
            return
        check('--no-si: body preserved', main_tex.read_text(), r'Body text')


_APPENDIX_NO_SI_DECK = r"""
\documentclass{beamer}
\title{Appendix No SI Deck}
\author{Solo Author}
\institute{Some Institute}
%% EMAIL: solo@example.edu
\begin{document}
\section{Results}
\begin{frame}{Result}
Body text.
\end{frame}

\section{Appendix}
\begin{frame}{Extra derivation}
Single unlettered appendix content.
\end{frame}

\bibliographystyle{plainnat}
\bibliography{refs}
\end{document}
"""


_TEXT_ONLY_SI_DECK = r"""
\documentclass{beamer}
\title{Text-only SI Deck}
\author{Solo Author}
\institute{Some Institute}
\begin{document}
\section{Results}
\begin{frame}{Result}
Body text.
\end{frame}

\section{Supplemental}
\begin{frame}{SI text}
Supplemental text only, no figures or tables.
\end{frame}
\end{document}
"""


def check_text_only_si():
    """AGU SI with no figure/table floats: every checklist item is commented
    out, so the enumerate must be commented out too (an empty enumerate is a
    LaTeX error)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        deck = Path(tmpdir) / 'text_si.tex'
        deck.write_text(_TEXT_ONLY_SI_DECK)
        out = Path(tmpdir) / 'text_si_agu.tex'
        result = subprocess.run(
            [PYTHON, str(SCRIPTS_DIR / 'beamer_to_agu.py'), str(deck), str(out)],
            capture_output=True, text=True)
        if result.returncode != 0:
            _failures.append(f'  FAIL  text-only SI AGU convert exited '
                             f'{result.returncode}:\n{result.stderr}')
            return
        text = out.read_text()
        check('text-only SI: scaffold present', text, r'Supporting Information for')
        check('text-only SI: no live enumerate', text,
              r'^\\begin\{enumerate\}', present=False, flags=re.MULTILINE)
        check('text-only SI: checklist kept as comment', text,
              r'^%\\begin\{enumerate\}', flags=re.MULTILINE)


def check_appendix_paths():
    """A deck with exactly one appendix section and no SI: both converters
    must emit an UNLETTERED \\appendix (not \\appendix[A]), and the appendix
    must survive extract_main.py's --no-si packaging since it is part of the
    main text, not stripped like SI."""
    with tempfile.TemporaryDirectory() as tmpdir:
        deck = Path(tmpdir) / 'appendix_no_si.tex'
        deck.write_text(_APPENDIX_NO_SI_DECK)

        ams_out = Path(tmpdir) / 'appendix_manuscript.tex'
        result = subprocess.run(
            [PYTHON, str(SCRIPTS_DIR / 'beamer_to_ams.py'), str(deck), str(ams_out)],
            capture_output=True, text=True)
        if result.returncode != 0:
            _failures.append(f'  FAIL  single-appendix AMS convert exited '
                             f'{result.returncode}:\n{result.stderr}')
            return
        ams_text = ams_out.read_text()
        check('single appendix AMS: unlettered \\appendix', ams_text,
              r'^\\appendix\s*$', flags=re.MULTILINE)
        check('single appendix AMS: no \\appendix[A]', ams_text,
              r'\\appendix\[', present=False)
        check('single appendix AMS: content kept', ams_text,
              r'Single unlettered appendix content')
        # bare \section{Appendix} (no title text) -> no \appendixtitle{} line
        # at all, not a placeholder (the class prints "APPENDIX" on its own;
        # \appendixtitle{} is authorial decoration, not required)
        check('single appendix AMS: no \\appendixtitle{}', ams_text,
              r'\\appendixtitle', present=False)
        check('single appendix AMS: no placeholder text', ams_text,
              r'Appendix title here', present=False)

        agu_out = Path(tmpdir) / 'appendix_agu.tex'
        result = subprocess.run(
            [PYTHON, str(SCRIPTS_DIR / 'beamer_to_agu.py'), str(deck), str(agu_out)],
            capture_output=True, text=True)
        if result.returncode != 0:
            _failures.append(f'  FAIL  single-appendix AGU convert exited '
                             f'{result.returncode}:\n{result.stderr}')
            return
        agu_text = agu_out.read_text()
        check('single appendix AGU: \\appendix', agu_text, r'^\\appendix\s*$',
              flags=re.MULTILINE)
        check('single appendix AGU: section title (marker prefix stripped)',
              agu_text, r'\\section\{Appendix\}', present=False)
        # bare \section{Appendix} (no title text) -> empty \section{}, not a
        # placeholder (\@seccntformat prints "Appendix A" + two spaces, no
        # colon, so an empty title is harmless, just trailing whitespace)
        check('single appendix AGU: empty \\section{}', agu_text,
              r'\\appendix\s*\\section\{\}')
        check('single appendix AGU: no placeholder text', agu_text,
              r'Appendix title here', present=False)
        check('single appendix AGU: content kept', agu_text,
              r'Single unlettered appendix content')

        # --- extract_main.py: appendix is main text, must survive --no-si ---
        subdir = Path(tmpdir) / 'SUBMIT'
        result = subprocess.run(
            [PYTHON, str(SCRIPTS_DIR / 'extract_main.py'), str(agu_out),
             '--outdir', str(subdir), '--no-figures', '--no-bib', '--no-si',
             '--no-compile'],
            capture_output=True, text=True)
        if result.returncode != 0:
            _failures.append(f'  FAIL  extract_main --no-si (appendix) exited '
                             f'{result.returncode}:\n{result.stderr}')
            return
        main_tex = subdir / 'main.tex'
        if not main_tex.exists():
            _failures.append('  FAIL  extract_main --no-si (appendix): main.tex not written')
            return
        check('extract_main retains appendix', main_tex.read_text(),
              r'Single unlettered appendix content')


_PACKAGE_COMBINED = r"""\documentclass{localclass}
\usepackage{localpkg}
% \usepackage{ghostpkg}
\begin{document}
Main text cites \cite{k1} and refers to Figure~\ref{fig:si1}.
\bibliographystyle{plain}
\bibliography{refs}
\clearpage
%% SI_BEGIN
\section*{Supporting Information}
\begin{figure}\caption{SI figure.}\label{fig:si1}\end{figure}
\end{document}
"""


_TODO_COMBINED = r"""\documentclass{article}
\newcommand{\TODO}[1]{\textcolor{red}{#1}}
\begin{document}
Main text. \TODO{fix this}
% \TODO{commented, not counted}
Second \TODO{one}.
%% SI_BEGIN
\section*{Supporting Information}
SI \TODO{not counted: stripped with the SI}
\end{document}
"""


def check_todo_gate():
    """extract_main refuses to write anything while live \\TODO{} uses remain
    in the main text (preamble definition, comments and SI don't count);
    --allow-todo builds anyway with a warning."""
    with tempfile.TemporaryDirectory() as tmpdir:
        src = Path(tmpdir) / 'combined.tex'
        src.write_text(_TODO_COMBINED)
        base = [PYTHON, str(SCRIPTS_DIR / 'extract_main.py'), str(src),
                '--no-figures', '--no-bib', '--no-compile']
        out = Path(tmpdir) / 'SUBMIT'
        r = subprocess.run(base + ['--outdir', str(out)], capture_output=True, text=True)
        if r.returncode == 0:
            _failures.append('  FAIL  TODO gate: expected nonzero exit')
        check('TODO gate: verdict names count and lines', r.stderr,
              r'FAIL: 2 \\TODO\{\} remain in the main text \(input line\(s\) 4, 6\)')
        if out.exists() and any(out.iterdir()):
            _failures.append('  FAIL  TODO gate: files written despite abort')
        out2 = Path(tmpdir) / 'SUBMIT2'
        r = subprocess.run(base + ['--outdir', str(out2), '--allow-todo'],
                           capture_output=True, text=True)
        if r.returncode != 0:
            _failures.append(f'  FAIL  TODO gate --allow-todo exited {r.returncode}:\n{r.stderr}')
        check('TODO gate: --allow-todo warns', r.stderr, r'Warning: 2 \\TODO\{\} remain')
        if not (out2 / 'main.tex').exists():
            _failures.append('  FAIL  TODO gate --allow-todo: main.tex not written')


def check_non_tex_input():
    """extract_main given a PDF (e.g. a split_pdf.py command line) exits with
    a one-line verdict instead of a UnicodeDecodeError traceback."""
    with tempfile.TemporaryDirectory() as tmpdir:
        pdf = Path(tmpdir) / 'paper.pdf'
        pdf.write_bytes(b'%PDF-1.7\n%\xd0\xd4\xc5\xd8\n')
        r = subprocess.run(
            [PYTHON, str(SCRIPTS_DIR / 'extract_main.py'), str(pdf), '18',
             '--no-figures', '--no-bib', '--no-compile'],
            capture_output=True, text=True)
        if r.returncode == 0:
            _failures.append('  FAIL  non-.tex input: expected nonzero exit')
        if 'Traceback' in r.stderr:
            _failures.append(f'  FAIL  non-.tex input: traceback\n{r.stderr}')
        check('non-.tex input: verdict names the file and split_pdf.py',
              r.stderr, r'FAIL: expected the combined \.tex file, got .*paper\.pdf'
              r' \(to split a PDF into main and SI, use split_pdf\.py\)')
        if (Path(tmpdir) / 'paper_SUBMIT').exists():
            _failures.append('  FAIL  non-.tex input: output dir created')


def _run_package(src, outdir, env=None):
    return subprocess.run(
        [PYTHON, str(SCRIPTS_DIR / 'extract_main.py'),
         str(src / 'combined.tex'), '--outdir', str(outdir), '--no-figures'],
        capture_output=True, text=True, env=env)


def check_compile_and_package():
    """Default packaging: local .cls/.sty copied into the output dir
    (commented \\usepackage ignored), main.tex test-compiled with TEXINPUTS
    unset, intermediates pruned; a compile failure exits 1 and keeps
    main.log."""
    if not shutil.which('pdflatex'):
        print('  (skipped: pdflatex not on PATH)')
        return
    with tempfile.TemporaryDirectory() as tmpdir:
        src = Path(tmpdir) / 'src'
        src.mkdir()
        (src / 'combined.tex').write_text(_PACKAGE_COMBINED)
        (src / 'combined.aux').write_text('\\newlabel{fig:si1}{{S1}{3}}\n')
        (src / 'combined.bbl').write_text(
            '\\begin{thebibliography}{1}\n\\bibitem{k1} A. Author, 2000.\n'
            '\\end{thebibliography}\n')
        (src / 'localclass.cls').write_text('\\LoadClass{article}\n')
        (src / 'localpkg.sty').write_text('\\ProvidesPackage{localpkg}\n')
        (src / 'ghostpkg.sty').write_text('\\ProvidesPackage{ghostpkg}\n')

        # --- success path ---
        out = Path(tmpdir) / 'SUBMIT'
        result = _run_package(src, out)
        if result.returncode != 0:
            _failures.append(f'  FAIL  package: exited {result.returncode}:\n'
                             f'{result.stdout}\n{result.stderr}')
            return
        for name in ('localclass.cls', 'localpkg.sty', 'main.pdf', 'main.tex'):
            if not (out / name).exists():
                _failures.append(f'  FAIL  package: {name} missing from output')
        for name in ('ghostpkg.sty', 'main.aux', 'main.log'):
            if (out / name).exists():
                _failures.append(f'  FAIL  package: {name} should not be in output')
        check('package: clean compile reported', result.stdout,
              r'Compiled main\.pdf with pdflatex \(\d+ pages, \d+ passes, TEXINPUTS unset\): '
              r'0 undefined ref\(s\), 0 undefined citation\(s\)')

        # --- TEXINPUTS is not passed through: a .sty reachable only via
        #     TEXINPUTS must make the compile fail ---
        elsewhere = Path(tmpdir) / 'elsewhere'
        elsewhere.mkdir()
        (src / 'localpkg.sty').rename(elsewhere / 'localpkg.sty')
        env = dict(os.environ, TEXINPUTS=f'{elsewhere}:')
        out2 = Path(tmpdir) / 'SUBMIT2'
        result = _run_package(src, out2, env=env)
        if result.returncode != 1:
            _failures.append(f'  FAIL  package (TEXINPUTS-only .sty): expected '
                             f'exit 1, got {result.returncode}')
        check('package: compile failure reported', result.stderr,
              r'test compile of .* failed')
        if not (out2 / 'main.log').exists():
            _failures.append('  FAIL  package: main.log not kept after failed compile')


def check_rebase_paths_unit():
    """Relative \\includegraphics paths must be rewritten to resolve from the
    output directory; absolute paths are untouched."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    import extract_main as em

    sample = (r'\includegraphics[width=\linewidth]{../plots/a.pdf}' '\n'
              r'\includegraphics{/abs/path/b.pdf}')
    new_text, n = em.rebase_graphics_paths(
        sample, Path('proj/tex'), Path('proj/tex/SUB'))
    if n != 1:
        _failures.append(f'  FAIL  rebase_graphics_paths: expected 1 rebased, got {n}')
    check('rebase relative path', new_text, r'\{\.\./\.\./plots/a\.pdf\}')
    check('rebase keeps options', new_text, r'\[width=\\linewidth\]\{\.\./\.\./plots/a\.pdf\}')
    check('rebase leaves absolute', new_text, r'\{/abs/path/b\.pdf\}')


def check_input_tables_unit():
    """GitHub issue #1: \\captionof{table} + \\input becomes a table float that
    keeps the \\input; slide-only \\resizebox wrappers around tables go."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    import beamer_common as bc

    float_re = (r'\\begin\{table\}\[h\]\n  \\centering\n  \\caption\{Cap\}\n'
                r'  \\label\{tab:a\}\n  \\input\{t\.tex\}\n\\end\{table\}')
    cap = '\\captionof{table}{Cap}\\label{tab:a}\n'
    inp = '\\input{t.tex}\n'
    box = '\\resizebox{0.55\\textwidth}{!}{\\input{t.tex}}\n'

    check('input table: caption before', bc.transform_content(cap + inp), float_re)
    check('input table: caption after', bc.transform_content(inp + cap), float_re)
    for name, src in [('before', cap + box), ('after', box + cap)]:
        out = bc.transform_content(src)
        check(f'input table: resizebox {name}', out, float_re)
        check(f'input table: resizebox {name} dropped', out, r'resizebox', present=False)

    # The issue's frame shape: minipages, with prose following the table
    out = bc.transform_content(
        '\\begin{minipage}[t]{0.52\\linewidth}\n' + cap + inp +
        '\\end{minipage}\\hfill\n\\begin{minipage}[t]{0.45\\linewidth}\n'
        'Prose after.\n\\end{minipage}\n')
    check('input table: minipage float', out, float_re)
    check('input table: prose outside float', out, r'\\end\{table\}\s*Prose after')

    out = bc.transform_content('\\captionof{table}{Cap}\n\nText between.\n\n' + inp)
    check('input table: non-adjacent not wrapped', out, r'\\begin\{table\}', present=False)
    out = bc.transform_content('Some text.\n' + inp)
    check('input alone: no float', out, r'\\begin\{table\}', present=False)
    out = bc.transform_content('\\captionof{figure}{Cap}\n' + inp)
    check('input + figure caption: no table float', out, r'\\begin\{table\}', present=False)

    out = bc.transform_content(
        cap + '\\resizebox{0.5\\textwidth}{!}{\\begin{tabular}{cc}a&b\\end{tabular}}\n')
    check('tabular resizebox: float outermost', out,
          r'\A\s*\\begin\{table\}\[h\]\n  \\centering\n  \\caption\{Cap\}\n'
          r'  \\label\{tab:a\}\n\\begin\{tabular\}')
    check('tabular resizebox: dropped', out, r'resizebox', present=False)

    out = bc._restructure_tables('\\resizebox{2in}{!}{\\includegraphics{a.pdf}}')
    check('graphics resizebox untouched', out,
          r'\\resizebox\{2in\}\{!\}\{\\includegraphics\{a\.pdf\}\}')

    existing = ('\\begin{table}\\resizebox{2in}{!}{\\begin{tabular}{c}a\\end{tabular}}'
                '\\end{table}')
    if bc._restructure_tables(existing) != existing:
        _failures.append('  FAIL  existing table float not passed through unchanged')


def check_inline_table_inputs_unit():
    """extract_main freezes \\input-ed tables into main.tex."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    import extract_main as em

    with tempfile.TemporaryDirectory() as td:
        table = '\\begin{tabular}{c}\n\\textbf{a} \\\\ 1\\%\n\\end{tabular}\n'
        (Path(td) / 'with_ext.tex').write_text(table)
        (Path(td) / 'no_ext.tex').write_text(table)
        sample = (
            '\\input{outside.tex}\n'
            '\\begin{table}\n\\input{with_ext.tex}\n\\end{table}\n'
            '\\begin{table*}\n\\input{no_ext}\n\\end{table*}\n'
            '\\begin{table}\n% \\input{commented.tex}\n\\end{table}\n'
            '% \\begin{table}\\input{dead.tex}\\end{table}\n'
            '\\begin{table}\n\\input{gone.tex}\n\\end{table}\n')
        new_text, n, missing = em.inline_table_inputs(sample, td)

    if n != 2:
        _failures.append(f'  FAIL  inline_table_inputs: expected 2 inlined, got {n}')
    if missing != ['gone.tex']:
        _failures.append(f'  FAIL  inline_table_inputs: missing was {missing}')
    if new_text.count('\\textbf{a} \\\\ 1\\%') != 2:
        _failures.append('  FAIL  inline_table_inputs: table contents not literal')
    check('inline: resolved inputs gone', new_text, r'\\input\{(with_ext|no_ext)', present=False)
    check('inline: outside float kept', new_text, r'\\input\{outside\.tex\}')
    check('inline: commented kept', new_text, r'% \\input\{commented\.tex\}')
    check('inline: commented float kept', new_text, r'\\input\{dead\.tex\}')
    check('inline: missing kept', new_text, r'\\input\{gone\.tex\}')


def check_choose_engine_unit():
    """Test-compile engine follows the journal's submission system: xelatex
    for the AMS class (AMS Editorial Manager builds with XeLaTeX), pdflatex
    for everything else; a commented-out \\documentclass is ignored."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    import extract_main as em

    cases = [
        ('\\documentclass{ametsocV6.1}\n', 'xelatex'),
        ('\\documentclass[draft]{agujournal2019}\n', 'pdflatex'),
        ('\\documentclass{article}\n', 'pdflatex'),
        ('%\\documentclass{ametsocV6.1}\n\\documentclass{article}\n', 'pdflatex'),
        ('no class here\n', 'pdflatex'),
    ]
    for text, want in cases:
        got = em.choose_engine(text)
        if got != want:
            _failures.append(f'  FAIL  choose_engine({text!r}): expected {want}, got {got}')


def check_figure_rewrite_unit():
    sys.path.insert(0, str(SCRIPTS_DIR))
    import extract_main as em

    n = em.count_figure_envs(_FIGURE_REWRITE_SAMPLE)
    if n != 2:
        _failures.append(f'  FAIL  count_figure_envs: expected 2 (commented block '
                          f'excluded), got {n}')

    new_text, n_rewritten = em.rewrite_figure_includes(_FIGURE_REWRITE_SAMPLE)
    if n_rewritten != 2:
        _failures.append(f'  FAIL  rewrite_figure_includes: expected 2 rewritten, '
                          f'got {n_rewritten}')

    check('rewrite fig1 (bare filename)',
          new_text, r'\\includegraphics\[width=\\linewidth\]\{fig1\.pdf\}')
    # No fig_dir -> composite can't be measured -> full \linewidth, never
    # the first panel's 0.49\linewidth (that squeezed the whole composite
    # into half the line).
    check('rewrite fig2 (unmeasured composite -> \\linewidth)',
          new_text, r'\\includegraphics\[width=\\linewidth\]\{fig2\.pdf\}')
    check('rewrite fig2 (second panel removed)',
          new_text, r'plotB2\.pdf', present=False)
    check('rewrite fig2 (no blank line left by removed panel)',
          new_text, r'fig2\.pdf\}\n  \\caption\{B\}')

    # Measured composite: a fake 0.6*textwidth-wide fig2.pdf (+ pdfcrop's
    # 1bp margins) must give width=0.6\linewidth.
    def measured_rewrite(frac):
        with tempfile.TemporaryDirectory() as td:
            w = frac * em.HARNESS_TEXTWIDTH_BP + 2 * em.PDFCROP_MARGIN_BP
            (Path(td) / 'fake.tex').write_text(
                '\\pdfpagewidth=%.3fbp \\pdfpageheight=100bp\n'
                '\\shipout\\hbox{}\\end\n' % w)
            subprocess.run(['pdftex', '-interaction=nonstopmode', 'fake.tex'],
                           cwd=td, capture_output=True)
            (Path(td) / 'fake.pdf').rename(Path(td) / 'fig2.pdf')
            return em.rewrite_figure_includes(_FIGURE_REWRITE_SAMPLE,
                                              fig_dir=td)[0]

    measured = measured_rewrite(0.6)
    check('rewrite fig2 (measured composite width)',
          measured, r'\\includegraphics\[width=0\.6\\linewidth\]\{fig2\.pdf\}')
    # 2 x 0.49\linewidth panels -> ~0.98: snapped to the full line.
    check('rewrite fig2 (near-full composite snaps to \\linewidth)',
          measured_rewrite(0.98),
          r'\\includegraphics\[width=\\linewidth\]\{fig2\.pdf\}')
    check('rewrite fig1 (single panel keeps its options)',
          measured, r'\\includegraphics\[width=\\linewidth\]\{fig1\.pdf\}')
    check('commented figure block preserved verbatim',
          new_text, r'% \\includegraphics\{template_example\.pdf\}')


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    if not INPUT.exists():
        sys.exit(f'Test input not found: {INPUT}')

    converters = [
        ('AGU',  'beamer_to_agu.py',        check_agu),
        ('AMS',  'beamer_to_ams.py',        check_manuscript),
    ]

    total_fail = 0

    for label, script, checker in converters:
        print(f'\n=== {label} ({script}) ===')

        with tempfile.NamedTemporaryFile(suffix='.tex', delete=False) as f:
            out = f.name

        before = len(_failures)
        if not run_converter(script, out):
            print(_failures[-1])
            total_fail += 1
            continue

        checker(Path(out).read_text())
        new_failures = _failures[before:]
        if new_failures:
            for msg in new_failures:
                print(msg)
            total_fail += len(new_failures)
        else:
            print('  all checks passed')

    # --- extract_main.py: SI strip + ref flattening, never-overwrite ---
    print('\n=== extract_main (extract_main.py) ===')
    if not EXTRACT_INPUT.exists() or not EXTRACT_AUX.exists() or not EXTRACT_BBL.exists():
        print(f'  FAIL  fixture not found: {EXTRACT_INPUT} / {EXTRACT_AUX} / {EXTRACT_BBL}')
        total_fail += 1
    else:
        input_hash_before = hashlib.sha256(EXTRACT_INPUT.read_bytes()).hexdigest()
        before = len(_failures)
        with tempfile.TemporaryDirectory() as tmpdir:
            if run_extract_main(tmpdir):
                out_tex = Path(tmpdir) / 'main.tex'
                if out_tex.exists():
                    check_extract_main(out_tex.read_text())
                else:
                    _failures.append('  FAIL  extract_main.py: main.tex not written')

        input_hash_after = hashlib.sha256(EXTRACT_INPUT.read_bytes()).hexdigest()
        if input_hash_before != input_hash_after:
            _failures.append(
                '  FAIL  extract_main.py: input file was modified '
                '(never-overwrite invariant violated)')

        new_failures = _failures[before:]
        if new_failures:
            for msg in new_failures:
                print(msg)
            total_fail += len(new_failures)
        else:
            print('  all checks passed')

    # --- sentinel spelling aliases (unit test) ---
    print('\n=== sentinel aliases (unit) ===')
    before = len(_failures)
    check_sentinel_aliases_unit()
    new_failures = _failures[before:]
    if new_failures:
        for msg in new_failures:
            print(msg)
        total_fail += len(new_failures)
    else:
        print('  all checks passed')

    # --- extract_main.py: \includegraphics rewrite (unit test) ---
    unit_sections = [
        ('input tables (unit)', check_input_tables_unit),
        ('extract_main inline tables (unit)', check_inline_table_inputs_unit),
        ('extract_main figure rewrite (unit)', check_figure_rewrite_unit),
        ('restructure_figures passthrough (unit)', check_restructure_figures_passthrough_unit),
        ('caption moved into float (unit)', check_caption_move_unit),
        ('nested list markup (unit)', check_nested_list_markup_unit),
        ('no-inst affiliation fallback (unit)', check_noinst_fallback_unit),
        ('multi-affiliation inst{1,2} (unit)', check_multi_inst_unit),
        ('default math packages (unit)', check_default_packages_unit),
        ('no-SI conversion + --no-si (e2e)', check_no_si_paths),
        ('single appendix + --no-si (e2e)', check_appendix_paths),
        ('text-only SI checklist (e2e)', check_text_only_si),
        ('graphics path rebasing (unit)', check_rebase_paths_unit),
        ('extract_main TODO gate (e2e)', check_todo_gate),
        ('extract_main non-.tex input (e2e)', check_non_tex_input),
        ('test-compile engine choice (unit)', check_choose_engine_unit),
        ('extract_main support files + test compile (e2e)', check_compile_and_package),
    ]
    for section, fn in unit_sections:
        print(f'\n=== {section} ===')
        before = len(_failures)
        fn()
        new_failures = _failures[before:]
        if new_failures:
            for msg in new_failures:
                print(msg)
            total_fail += len(new_failures)
        else:
            print('  all checks passed')

    print(f'\n{"All tests passed." if total_fail == 0 else f"{total_fail} failure(s) total."}')
    sys.exit(0 if total_fail == 0 else 1)


if __name__ == '__main__':
    main()
