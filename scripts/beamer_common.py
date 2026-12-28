#!/usr/bin/env python3
"""
beamer_common.py
----------------
Shared Beamer parsing and transformation utilities used by both
beamer_to_ams.py (AMS) and beamer_to_agu.py (AGU).
"""

import re
import sys


# ---------------------------------------------------------------------------
# Module-level compiled patterns
# ---------------------------------------------------------------------------

_FONTSIZE_SELECTFONT_RE = re.compile(
    r'\\fontsize\{[^}]*\}\{[^}]*\}\s*\\selectfont\b\s*'
)
_FONT_STYLE_RE = re.compile(
    r'\\(?:tiny|scriptsize|footnotesize|small|normalsize|'
    r'large|Large|LARGE|huge|Huge|'
    r'bfseries|itshape|mdseries|upshape|slshape|'
    r'ttfamily|rmfamily|sffamily|selectfont)\b\s*'
)
_BEAMER_BODY_CMDS_RE = re.compile(r'\\(?:titlepage|maketitle|tableofcontents)\b')
_BEAMER_SETUP_RE = re.compile(
    r'\\(?:title|author|institute|date|logo|titlegraphic|'
    r'usetheme|usecolortheme|usefonttheme|useinnertheme|'
    r'useoutertheme|setbeamertemplate|setbeamercolor|'
    r'setbeamerfont|setbeamersize)(?:\[[^\]]*\])?\{[^}]*\}'
)

# Separates entries in \author{...}. Three styles seen in the wild, all
# accepted: the Beamer '\and' command ("A\inst{1} \and B\inst{2}"), a
# comma-separated English list ("A, B, and C"), and a bare-'and' list with
# no commas ("A and B and C"). Alternatives are ordered so a comma (with or
# without a following "and") is preferred over the bare-'and' fallback.
# Apply through _split_authors, which ignores separators inside braces.
_AUTHOR_SEP_RE = re.compile(r'\s*\\and\b\s*|\s*,\s*and\s+|\s*,\s*|\s+and\s+')

# Affiliation marker: \inst{1} or \inst{1,2}
_INST_RE = re.compile(r'\\inst\{\s*(\d+(?:\s*,\s*\d+)*)\s*\}')

# Brace-balanced section-title body (up to two nesting levels), so titles like
# \subsection{BSS$_\text{c}$} are not truncated at the first '}'.
_TITLE = r'((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)'

# Section titles that mark the start of Supporting Information content.
# One matcher shared by both converters, consistent with extract_main.py's
# fallback patterns ("Supplemental", "Supplement", "Supporting Information").
_SI_SECTION_RE = re.compile(r'supplement|supporting\s+information', re.IGNORECASE)

# Section title that marks the start of appendix content. Anchored (unlike
# _SI_SECTION_RE's unanchored search) so a title like "Notes on the appendix"
# is not swallowed -- the author must lead the title with the word.
_APPENDIX_SECTION_RE = re.compile(r'^\s*appendix\b', re.IGNORECASE)

# Strips a leading "Appendix"/"Appendix A" marker (plus separator) off a
# section title, leaving the appendix's own title, e.g. "Appendix B: Derivation
# details" -> "Derivation details"; "Appendix" (bare) -> "".
_APPENDIX_PREFIX_RE = re.compile(
    r'^\s*appendix\b\s*[a-zA-Z0-9]{0,3}\s*(?:[:.]|--|–|—|-)?\s*',
    re.IGNORECASE,
)

# Endmatter sentinel names: canonical generic name -> accepted spellings.
# The AGU_* forms are the original (AGU-first) names, supported indefinitely
# so existing decks keep converting; new decks should use the generic names.
_SENTINEL_ALIASES = {
    'DATA': ('DATA', 'AGU_OPENRESEARCH'),
    'COI':  ('COI',  'AGU_COI'),
    'ACKS': ('ACKS', 'AGU_ACKS'),
}

# Curated allowlist for extract_passthrough_packages: packages that are safe
# and useful in both AMS and AGU manuscript classes.  Excludes packages already
# hardcoded in the converter preamble templates (graphicx, natbib, caption,
# url, hyperref) and beamer-only packages (appendixnumberbeamer, themes).
_PASSTHROUGH_PACKAGES = frozenset({
    # math
    'amsmath', 'amssymb', 'bm', 'mathtools',
    # tables
    'booktabs', 'multirow', 'array', 'tabularx',
    'makecell', 'threeparttable', 'dcolumn', 'longtable',
})


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def _extract_brace_group(text, start):
    """
    Extract content of balanced {...} starting at text[start], which must be '{'.
    Returns (content, end_index) where end_index is the position after closing '}'.
    Handles nested braces of any depth.
    """
    if start >= len(text) or text[start] != '{':
        return '', start
    depth = 0
    i = start
    while i < len(text):
        if text[i] == '\\':
            i += 2  # skip escaped char, so \{ and \} don't count
            continue
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
            if depth == 0:
                return text[start + 1:i], i + 1
        i += 1
    return text[start + 1:], len(text)  # unmatched opening brace


def _rewrite_command(text, cmd, n_args, keep=None, star=False):
    r"""
    Rewrite every \cmd[<overlay>][[opt]]{arg1}...{argN} in text, with
    brace-balanced argument matching (nested braces of any depth).

    keep : index of the argument whose content replaces the whole command,
           or None to delete the command entirely.
    star : also match \cmd*.

    An occurrence lacking all n_args brace groups is left untouched. The
    replacement is rescanned, so nested uses (\alert{\alert{x}}) unwrap too.
    """
    head_re = re.compile(
        r'\\' + re.escape(cmd) + (r'\*?' if star else '') +
        r'(?![a-zA-Z])(?:\s*<[^>]*>)?(?:\s*\[[^\]]*\])?')
    i = 0
    while True:
        m = head_re.search(text, i)
        if not m:
            return text
        pos = m.end()
        args = []
        for _ in range(n_args):
            while pos < len(text) and text[pos] in ' \t':
                pos += 1
            if pos >= len(text) or text[pos] != '{':
                break
            arg, pos = _extract_brace_group(text, pos)
            args.append(arg)
        if len(args) < n_args:
            i = m.end()
            continue
        repl = args[keep] if keep is not None else ''
        text = text[:m.start()] + repl + text[pos:]
        i = m.start()


def _strip_font_size_cmds(text):
    """
    Strip LaTeX font size and font selection commands that have no argument:
    tiny, scriptsize, fontsize{}{} selectfont, etc.
    """
    text = _FONTSIZE_SELECTFONT_RE.sub('', text)
    text = _FONT_STYLE_RE.sub('', text)
    return text


def _parse_caption(text, i):
    r"""
    If text[i:] starts a \caption command (not \captionof/\captionsetup),
    parse the optional [short] argument, the balanced {caption} argument, and
    an immediately following \label{}, if any.

    Returns (caption_content, label_cmd, end) where end is the index in text
    after everything consumed (caption_content has font-size commands
    stripped; label_cmd is '' or a full '\label{...}' string), or None if
    text[i:] is not a \caption command.
    """
    if not text.startswith(r'\caption', i):
        return None
    j = i + 8
    if j < len(text) and text[j] not in '{[ \t\n':
        return None  # \captionof, \captionsetup, ...
    while j < len(text) and text[j] in ' \t':
        j += 1
    if j < len(text) and text[j] == '[':
        bracket_end = text.find(']', j)
        if bracket_end == -1:
            return None
        j = bracket_end + 1
        while j < len(text) and text[j] in ' \t':
            j += 1
    if j >= len(text) or text[j] != '{':
        return None
    content, j = _extract_brace_group(text, j)
    content = _strip_font_size_cmds(content).strip()

    label_cmd = ''
    k = j
    while k < len(text) and text[k] in ' \t\n':
        k += 1
    if text.startswith(r'\label', k):
        lb = k + 6
        while lb < len(text) and text[lb] in ' \t':
            lb += 1
        if lb < len(text) and text[lb] == '{':
            lb_content, lb_end = _extract_brace_group(text, lb)
            label_cmd = r'\label{' + lb_content + '}'
            j = lb_end

    return content, label_cmd, j


def _convert_captionof(text):
    """
    Convert \\captionof{type}{caption text} -> \\caption{caption text}
    using balanced brace matching so nested braces in the caption are handled.
    """
    result = []
    i = 0
    pat = re.compile(r'\\captionof')
    while i < len(text):
        m = pat.search(text, i)
        if not m:
            result.append(text[i:])
            break
        result.append(text[i:m.start()])
        pos = m.end()
        # Skip optional whitespace
        while pos < len(text) and text[pos] in ' \t':
            pos += 1
        # First arg: {type} — extract and discard
        if pos < len(text) and text[pos] == '{':
            _, pos = _extract_brace_group(text, pos)
        # Skip whitespace/newlines between args
        while pos < len(text) and text[pos] in ' \t\n':
            pos += 1
        # Second arg: {caption} — extract and keep
        if pos < len(text) and text[pos] == '{':
            cap_content, pos = _extract_brace_group(text, pos)
            result.append(r'\caption{' + cap_content + '}')
        i = pos
    return ''.join(result)


# ---------------------------------------------------------------------------
# Legacy helpers
# ---------------------------------------------------------------------------

def strip_beamer_command(text, cmd):
    """Remove \\cmd{...} entirely (nested braces allowed)."""
    return _rewrite_command(text, cmd, 1)


def unwrap_beamer_command(text, cmd):
    """Replace \\cmd{content} with just content (nested braces allowed)."""
    return _rewrite_command(text, cmd, 1, keep=0)


def strip_environment(text, env):
    """Remove \\begin{env}...\\end{env} blocks entirely."""
    pattern = r'\\begin\{' + re.escape(env) + r'\}.*?\\end\{' + re.escape(env) + r'\}'
    return re.sub(pattern, '', text, flags=re.DOTALL)


def unwrap_environment(text, env):
    """Remove \\begin{env} and \\end{env} tags but keep the content."""
    text = re.sub(r'\\begin\{' + re.escape(env) + r'\}', '', text)
    text = re.sub(r'\\end\{' + re.escape(env) + r'\}', '', text)
    return text


# ---------------------------------------------------------------------------
# Frame parser
# ---------------------------------------------------------------------------

def extract_frames(body):
    """
    Return a list of dicts: {title: str, content: str}
    Handles \\begin{frame}{Title}, \\begin{frame}[opts]{Title},
    and \\frametitle{Title} inside \\begin{frame}.
    Uses balanced brace matching for title extraction to handle \\ref{} etc.
    """
    frames = []
    frame_pattern = re.compile(
        r'\\begin\{frame\}(.*?)\\end\{frame\}',
        re.DOTALL
    )
    for m in frame_pattern.finditer(body):
        raw = m.group(1)
        title = ''

        stripped = raw.lstrip()
        pos_in_stripped = 0

        # Option A: title given as argument to \begin{frame}
        #   \begin{frame}[opt]{Title}  or  \begin{frame}{Title}

        # First, skip optional [overlay spec]
        ol_m = re.match(r'\[[^\]]*\]\s*', stripped)
        if ol_m:
            pos_in_stripped = ol_m.end()

        # Try to extract {Title} using balanced braces
        if pos_in_stripped < len(stripped) and stripped[pos_in_stripped] == '{':
            title_content, end = _extract_brace_group(stripped, pos_in_stripped)
            # Accept as title only if it looks like a title (no double blank lines,
            # reasonable length, not the body of the frame)
            if len(title_content) < 300 and '\n\n' not in title_content:
                title = title_content.strip()
                # Remove the [option]{Title} prefix from raw; keep only the body
                leading_ws = len(raw) - len(stripped)
                raw = raw[leading_ws + end:]

        # Option B: \frametitle{...} inside the frame
        # Use balanced braces here too
        ft_pat = re.compile(r'\\frametitle')
        ft_m = ft_pat.search(raw)
        if ft_m:
            fp = ft_m.end()
            while fp < len(raw) and raw[fp] in ' \t':
                fp += 1
            if fp < len(raw) and raw[fp] == '{':
                ft_content, ft_end = _extract_brace_group(raw, fp)
                if not title:
                    title = ft_content.strip()
                raw = raw[:ft_m.start()] + raw[ft_end:]

        # Strip \framesubtitle
        raw = _rewrite_command(raw, 'framesubtitle', 1)

        frames.append({'title': title, 'content': raw})

    return frames


# ---------------------------------------------------------------------------
# Content transformer: one frame's content -> manuscript paragraph(s)
# ---------------------------------------------------------------------------

_BLOCK_CMD_RE = re.compile(
    r'^\\(?:begin|end|section\*?|clearpage|renewcommand|setcounter|bibliography)'
)


def _join_paragraph_lines(text):
    """Join internal line breaks within text paragraphs; leave block-level commands/environments intact."""
    out = []
    for block in re.split(r'\n{2,}', text):
        block = block.strip()
        if not block:
            continue
        if _BLOCK_CMD_RE.match(block):
            out.append(block)
        else:
            out.append(' '.join(line.strip() for line in block.splitlines() if line.strip()))
    return '\n\n'.join(out)


def transform_content(content, figure_opts=None):
    """
    Transform a single frame's content string into manuscript LaTeX.
    Returns a string of LaTeX paragraphs / figure environments.

    figure_opts: dict passed to _restructure_figures / _restructure_tables to
      control float format.
      Keys: placement (str), centering (bool), noindent (bool), default_width (str|None),
      caption_tcignore (bool)
      Defaults produce AMS-style floats: [h], \\centering, no \\noindent, caption counted.
    """
    # --- 1. Strip font size / selection commands first ----------------------
    content = _strip_font_size_cmds(content)

    # --- 2. Strip overlay/transition commands that produce no text ----------
    # (command, number of brace arguments)
    for cmd, n_args in [('pause', 0), ('framebreak', 0), ('newpage', 0),
                        ('medskip', 0),
                        ('bigskip', 0), ('smallskip', 0),
                        ('vspace', 1), ('hspace', 1), ('vfill', 0), ('hfill', 0),
                        ('centering', 0), ('noindent', 0),
                        ('raggedright', 0), ('raggedleft', 0),
                        ('setlength', 2), ('addtolength', 2),
                        ('bibliographystyle', 1), ('bibliography', 1)]:
        content = _rewrite_command(content, cmd, n_args, star=True)

    # Strip \only<...>{...}, \visible<...>{...}, etc. -> keep content
    for cmd in ['only', 'visible', 'uncover', 'onslide', 'temporal']:
        content = _rewrite_command(content, cmd, 1, keep=0)

    # \alert{x} -> x,  \textcolor{c}{x} -> x
    content = unwrap_beamer_command(content, 'alert')
    content = _rewrite_command(content, 'textcolor', 2, keep=1)

    # \structure{x} -> x
    content = unwrap_beamer_command(content, 'structure')

    # \column{width} and \columns environments -> strip tags
    content = re.sub(r'\\begin\{columns\}(\[[^\]]*\])?', '', content)
    content = re.sub(r'\\end\{columns\}', '', content)
    content = re.sub(r'\\column(\[[^\]]*\])?\{[^}]*\}', '', content)
    # environment form \begin{column}[opt]{width} ... \end{column}
    content = re.sub(r'\\begin\{column\}(\[[^\]]*\])?\{[^}]*\}', '', content)
    content = re.sub(r'\\end\{column\}', '', content)

    # --- 3. Strip minipage tags (keep content) ------------------------------
    content = re.sub(r'\\begin\{minipage\}(\[[^\]]*\])?\{[^}]*\}', '', content)
    content = re.sub(r'\\end\{minipage\}', '', content)

    # --- 3b. \input-ed tables: needs \captionof's type, so before step 4 -----
    opts = figure_opts or {}
    content = _restructure_input_tables(
        content,
        placement=opts.get('placement', 'h'),
        centering=opts.get('centering', True),
        caption_tcignore=opts.get('caption_tcignore', False),
    )

    # --- 4. Figures: restructure \includegraphics + \captionof/caption ------
    content = _restructure_figures(
        content,
        placement=opts.get('placement', 'h'),
        centering=opts.get('centering', True),
        noindent=opts.get('noindent', False),
        default_width=opts.get('default_width', None),
        caption_tcignore=opts.get('caption_tcignore', False),
    )

    # --- 4b. Tables: wrap bare tabular + \caption in a table float ----------
    content = _restructure_tables(
        content,
        placement=opts.get('placement', 'h'),
        centering=opts.get('centering', True),
        caption_tcignore=opts.get('caption_tcignore', False),
    )

    # --- 5. enumerate / itemize -> prose paragraphs -------------------------
    content = _flatten_lists(content)

    # --- 6. Block environments -> plain text --------------------------------
    for env in ['block', 'exampleblock', 'alertblock']:
        content = re.sub(
            r'\\begin\{' + re.escape(env) + r'\}\{([^}]*)\}',
            r'\n\\textbf{\1}\n',
            content
        )
        content = re.sub(r'\\end\{' + re.escape(env) + r'\}', '', content)

    # --- 7. center environment -> keep content, remove tags -----------------
    content = unwrap_environment(content, 'center')

    # --- 8. Clean up extra blank lines --------------------------------------
    content = re.sub(r'\n{3,}', '\n\n', content)
    content = content.strip()

    # --- 9. Join lines within text paragraphs ------------------------------
    content = _join_paragraph_lines(content)

    return content


# A \caption or \captionof (not \captionsetup) anywhere in a float's text.
_HAS_CAPTION_RE = re.compile(r'\\caption(?:of)?(?![a-zA-Z])')
# Whitespace and whole-line % comments between a float and a caption after it.
_GAP_RE = re.compile(r'(?:\s|%[^\n]*\n)*')


def _caption_lines(caption_cmd, caption_tcignore):
    r"""Indented caption line for a figure float, %TC:ignore-wrapped if asked."""
    if caption_tcignore:
        return '%TC:ignore\n  ' + caption_cmd + '\n%TC:endignore\n'
    return '  ' + caption_cmd + '\n'


def _pop_labels(body):
    r"""
    Remove each \label{} at brace depth 0 from a float body.
    Returns (body, labels).
    """
    labels = []
    pos = 0
    while True:
        m = re.compile(r'\s*(\\label\s*\{[^{}]*\})').search(body, pos)
        if not m:
            return body, labels
        head = re.sub(r'\\.', '', body[:m.start()], flags=re.DOTALL)
        if head.count('{') == head.count('}'):
            labels.append(m.group(1))
            body = body[:m.start()] + body[m.end():]
            pos = m.start()
        else:
            pos = m.end()


def _tabular_follows(text, i):
    r"""True if the next thing at text[i:] is a (\resizebox-ed) tabular."""
    i += re.match(r'\s*', text[i:]).end()
    if _RESIZEBOX_RE.match(text, i):
        parsed = _parse_resizebox(text, i)
        return bool(parsed and _TABULAR_BEGIN_RE.match(parsed[0].strip()))
    return bool(_TABULAR_BEGIN_RE.match(text, i))


def _parse_figure_caption(text, i):
    r"""
    _parse_caption for the \caption or \captionof{type} at text[i:], or None
    if there is none or it belongs to a table: an untyped \caption with a
    tabular right after it, or a \captionof{table} with a tabular anywhere
    after it.  (With no tabular, it captions an image of a table.)
    """
    typed = re.compile(r'\\captionof\s*\{(\w+)\*?\}\s*').match(text, i)
    if not typed:
        parsed = _parse_caption(text, i)
        return None if parsed and _tabular_follows(text, parsed[2]) else parsed
    prefix = r'\caption'
    parsed = _parse_caption(prefix + text[typed.end():], 0)
    if not parsed:
        return None
    content, label_cmd, end = parsed
    end += typed.end() - len(prefix)
    if typed.group(1) == 'table' and _TABULAR_BEGIN_RE.search(text, end):
        return None
    return content, label_cmd, end


def _move_captions_into_figures(text, caption_tcignore=False):
    r"""
    Move a caption (+ \label) that directly follows a captionless
    \begin{figure}...\end{figure} into that float.  Decks put the float in one
    minipage and \captionof in the next; once the minipage tags are stripped
    the caption would land after \end{figure} ("\caption outside float").

    Must run before _convert_captionof drops the caption type, which
    _parse_figure_caption uses to leave table captions alone.  Labels already in the float are
    moved after the caption, since \label must follow \caption to give the
    figure number.  The rebuilt float is set off by blank lines so that
    _join_paragraph_lines cannot join text onto its %TC lines.
    """
    result = []
    pos = 0
    for m in re.finditer(r'\\begin\{figure\}.*?\\end\{figure\}', text, re.DOTALL):
        if _HAS_CAPTION_RE.search(m.group(0)):
            continue
        cap_start = _GAP_RE.match(text, m.end()).end()
        parsed = _parse_figure_caption(text, cap_start)
        if not parsed:
            continue
        cap_content, label_cmd, end = parsed
        body, labels = _pop_labels(m.group(0)[:-len(r'\end{figure}')])
        if label_cmd:
            labels.append(label_cmd)
        result.append(text[pos:m.start()])
        result.append('\n\n' + body.rstrip() + '\n'
                      + _caption_lines(r'\caption{' + cap_content + '}',
                                       caption_tcignore)
                      + ''.join('  ' + lab + '\n' for lab in labels)
                      + '\\end{figure}\n\n')
        pos = end
    result.append(text[pos:])
    return ''.join(result)


def _restructure_figures(content, placement='h', centering=True,
                          noindent=False, default_width=None,
                          caption_tcignore=False):
    r"""
    Find \includegraphics blocks and wrap each group in a proper figure
    environment.  Skips \includegraphics that are already inside a
    \begin{figure}...\end{figure}.

    Groups consecutive \includegraphics into one figure.
    Attaches a following \caption{} (balanced-brace aware) if present.
    Also captures a \label{} immediately after \caption{}.

    placement: float placement option string (e.g. 'h', 'tbp', '' for none)
    centering: if True, add \centering inside the figure
    noindent: if True, prefix each \includegraphics with \noindent
    default_width: if set (e.g. r'\textwidth'), add width=... when no options present
    caption_tcignore: if True, wrap the emitted \caption{} in flush-left
      %TC:ignore / %TC:endignore markers so texcount excludes it (AMS rules
      exclude captions from the word count; AGU counts them, so this defaults off)
    """
    text = _move_captions_into_figures(content, caption_tcignore)

    result = []
    pos = 0
    n = len(text)

    inc_re = re.compile(r'\\includegraphics(\[[^\]]*\])?\{([^}]+)\}')
    fig_end_re = re.compile(r'\\end\{figure\}')

    while pos < n:
        # Look for next \begin{figure} and next bare \includegraphics
        fig_begin = text.find('\\begin{figure}', pos)
        inc_m = inc_re.search(text, pos)

        if inc_m is None:
            # No more \includegraphics — pass remainder through
            result.append(text[pos:])
            break

        # If an existing \begin{figure} comes first, pass it through unchanged
        # (_move_captions_into_figures has already completed captionless ones)
        if fig_begin != -1 and fig_begin < inc_m.start():
            result.append(text[pos:fig_begin])
            fig_end_m = fig_end_re.search(text, fig_begin)
            if fig_end_m:
                fig_text = text[fig_begin:fig_end_m.end()]
                pos = fig_end_m.end()
                result.append(fig_text)
            else:
                result.append(text[fig_begin:])
                pos = n
            continue

        # Process bare \includegraphics
        result.append(text[pos:inc_m.start()])

        # Collect consecutive \includegraphics (possibly side-by-side)
        graphics = []
        cur = inc_m.start()
        while True:
            im = inc_re.match(text, cur)
            if im:
                g = im.group(0)
                # Add default_width if no options present
                if default_width and not im.group(1):
                    g = r'\includegraphics[width=' + default_width + ']{' + im.group(2) + '}'
                graphics.append(g)
                cur = im.end()
                ws = re.match(r'\s*', text[cur:])
                cur += ws.end() if ws else 0
            else:
                break

        # Look for \caption{...} (with optional [short]) and optional \label{}
        # or \captionof{type}{...}, unless it belongs to a table
        caption_cmd = ''
        label_cmd = ''
        new_cur = cur

        ws_m = re.match(r'\s*', text[cur:])
        parsed_cap = _parse_figure_caption(text, cur + (ws_m.end() if ws_m else 0))
        if parsed_cap:
            cap_content, label_cmd, new_cur = parsed_cap
            caption_cmd = r'\caption{' + cap_content + '}'

        # Build the figure environment
        placement_str = f'[{placement}]' if placement else ''
        fig = f'\n\n\\begin{{figure}}{placement_str}\n'
        if centering:
            fig += '  \\centering\n'
        for g in graphics:
            prefix = '  \\noindent ' if noindent else '  '
            fig += prefix + g + '\n'
        if caption_cmd:
            fig += _caption_lines(caption_cmd, caption_tcignore)
        if label_cmd:
            fig += '  ' + label_cmd + '\n'
        fig += '\\end{figure}\n'

        result.append(fig)
        pos = new_cur if (caption_cmd or label_cmd) else cur

    # Convert any remaining \captionof{type}{...} -> \caption{...}
    return _convert_captionof(''.join(result))


_TABULAR_BEGIN_RE = re.compile(r'\\begin\{(tabular\*?|tabularx)\}')
_TABLE_BEGIN_RE = re.compile(r'\\begin\{table\*?\}')
_TABLE_END_RE = re.compile(r'\\end\{table\*?\}')
_RESIZEBOX_RE = re.compile(r'\\resizebox\*?(?![a-zA-Z])')
_CAPTIONOF_TABLE_RE = re.compile(r'\\captionof\s*\{table\}')
_INPUT_RE = re.compile(r'\\input\s*\{[^{}]+\}')


def _find_env_end(text, start, env):
    r"""
    Index just after the \end{env} matching an already-open \begin{env}.
    start points just past the opening \begin{env}. Handles same-name
    nesting. Returns len(text) if unmatched.
    """
    tok = re.compile(r'\\(begin|end)\{' + re.escape(env) + r'\}')
    depth = 1
    for m in tok.finditer(text, start):
        depth += 1 if m.group(1) == 'begin' else -1
        if depth == 0:
            return m.end()
    return len(text)


def _inside_table_float(text, i):
    r"""True if text[i] falls inside an already-open \begin{table}."""
    head = text[:i]
    return (len(_TABLE_BEGIN_RE.findall(head))
            > len(_TABLE_END_RE.findall(head)))


def _emit_table_float(body, caption_content, label_cmd, placement, centering,
                      caption_tcignore):
    r"""Build a table float: caption above body (journal convention)."""
    placement_str = f'[{placement}]' if placement else ''
    tbl = f'\n\n\\begin{{table}}{placement_str}\n'
    if centering:
        tbl += '  \\centering\n'
    if caption_content is not None:
        caption_cmd = r'\caption{' + caption_content + '}'
        if caption_tcignore:
            tbl += '%TC:ignore\n  ' + caption_cmd + '\n%TC:endignore\n'
        else:
            tbl += '  ' + caption_cmd + '\n'
    if label_cmd:
        tbl += '  ' + label_cmd + '\n'
    return tbl + body + '\n\\end{table}\n'


def _parse_resizebox(text, i):
    r"""
    If text[i:] starts \resizebox{w}{h}{body}, return (body, end) with end the
    index just past the command; otherwise None.
    """
    m = _RESIZEBOX_RE.match(text, i)
    if not m:
        return None
    pos = m.end()
    arg = None
    for _ in range(3):
        while pos < len(text) and text[pos] in ' \t\n':
            pos += 1
        if pos >= len(text) or text[pos] != '{':
            return None
        arg, pos = _extract_brace_group(text, pos)
    return arg, pos


def _unwrap_tabular_resizebox(text):
    r"""
    Replace \resizebox{w}{h}{\begin{tabular}...} with the tabular: the sizing
    is for slides, and left in place it would enclose the table float.  Other
    \resizebox uses, and any inside an existing table float, are untouched.
    """
    result = []
    pos = 0
    while True:
        m = _RESIZEBOX_RE.search(text, pos)
        if m is None:
            result.append(text[pos:])
            return ''.join(result)
        box = _parse_resizebox(text, m.start())
        if (box and _TABULAR_BEGIN_RE.match(box[0].strip())
                and not _inside_table_float(text, m.start())):
            result.append(text[pos:m.start()])
            result.append(box[0].strip())
            pos = box[1]
        else:
            result.append(text[pos:m.end()])
            pos = m.end()


def _parse_captionof_table(text, i):
    r"""
    If text[i:] starts \captionof{table}{...}, return _parse_caption's
    (caption_content, label_cmd, end); otherwise None.
    """
    m = _CAPTIONOF_TABLE_RE.match(text, i)
    if not m:
        return None
    pos = m.end()
    while pos < len(text) and text[pos] in ' \t\n':
        pos += 1
    prefix = r'\caption'
    parsed = _parse_caption(prefix + text[pos:], 0)
    if parsed is None:
        return None
    caption_content, label_cmd, end = parsed
    return caption_content, label_cmd, pos + end - len(prefix)


def _parse_table_input(text, i):
    r"""
    If text[i:] starts \input{file}, or \resizebox{w}{h}{\input{file}}, return
    (input_cmd, end) with the \resizebox dropped; otherwise None.
    """
    m = _INPUT_RE.match(text, i)
    if m:
        return m.group(0), m.end()
    box = _parse_resizebox(text, i)
    if box:
        m = _INPUT_RE.fullmatch(box[0].strip())
        if m:
            return m.group(0), box[1]
    return None


def _restructure_input_tables(content, placement='h', centering=True,
                              caption_tcignore=False):
    r"""
    Wrap \captionof{table}{...}[\label{}] + \input{file} in a table float,
    keeping the \input so the manuscript follows the generated table file
    (extract_main.py inlines it at submission).  The \input may come
    immediately before or after the caption and may be wrapped in a
    slide-sizing \resizebox, which is dropped.

    Runs before _restructure_figures converts \captionof to \caption, because
    the caption's type is what identifies the \input as a table.  An \input
    with no adjacent table caption is left alone.

    placement / centering / caption_tcignore behave as in
    _restructure_figures.
    """
    text = content
    result = []
    pos = 0

    while True:
        m = _CAPTIONOF_TABLE_RE.search(text, pos)
        if m is None:
            result.append(text[pos:])
            return ''.join(result)

        parsed = _parse_captionof_table(text, m.start())
        if parsed is None or _inside_table_float(text, m.start()):
            result.append(text[pos:m.end()])
            pos = m.end()
            continue
        caption_content, label_cmd, cap_end = parsed

        # \input immediately AFTER the caption
        ws_m = re.match(r'\s*', text[cap_end:])
        body = _parse_table_input(text, cap_end + ws_m.end())
        pre = text[pos:m.start()]
        end_pos = None
        if body:
            input_cmd, end_pos = body
        else:
            # \input immediately BEFORE the caption (try the outer \resizebox
            # first, since an \input inside one is also the last \input)
            trimmed = pre.rstrip()
            for cmd in (r'\resizebox', r'\input'):
                idx = trimmed.rfind(cmd)
                body = _parse_table_input(trimmed, idx) if idx != -1 else None
                if body and body[1] == len(trimmed):
                    input_cmd, end_pos = body[0], cap_end
                    pre = trimmed[:idx]
                    break

        if end_pos is None:
            result.append(text[pos:m.end()])
            pos = m.end()
            continue

        result.append(pre)
        result.append(_emit_table_float(
            '  ' + input_cmd, caption_content, label_cmd, placement,
            centering, caption_tcignore))
        pos = end_pos


def _restructure_tables(content, placement='h', centering=True,
                         caption_tcignore=False):
    r"""
    Wrap bare tabular/tabular*/tabularx blocks in a table float, mirroring
    what _restructure_figures does for \includegraphics.  Skips tabulars
    already inside \begin{table}...\end{table}.

    Attaches an adjacent \caption{} -- immediately before the tabular
    (separated only by whitespace) or immediately after it -- plus a
    \label{} following the caption, and emits the caption ABOVE the tabular
    (journal convention for tables).  \captionof was already converted to
    \caption by _restructure_figures.

    placement / centering / caption_tcignore behave as in
    _restructure_figures.
    """
    text = _unwrap_tabular_resizebox(content)
    n = len(text)
    result = []
    pos = 0

    while pos < n:
        tab_m = _TABULAR_BEGIN_RE.search(text, pos)
        if tab_m is None:
            result.append(text[pos:])
            break

        # If an existing \begin{table} comes first, pass the float through
        table_m = _TABLE_BEGIN_RE.search(text, pos)
        if table_m and table_m.start() < tab_m.start():
            result.append(text[pos:table_m.start()])
            end_m = _TABLE_END_RE.search(text, table_m.end())
            if end_m:
                result.append(text[table_m.start():end_m.end()])
                pos = end_m.end()
            else:
                result.append(text[table_m.start():])
                pos = n
            continue

        env = tab_m.group(1)
        tab_end = _find_env_end(text, tab_m.end(), env)
        tabular_block = text[tab_m.start():tab_end].strip()

        caption_content = None
        label_cmd = ''

        # \caption{} immediately BEFORE the tabular (whitespace only between)
        pre = text[pos:tab_m.start()]
        cap_idx = pre.rfind(r'\caption')
        if cap_idx != -1:
            parsed = _parse_caption(pre, cap_idx)
            if parsed and not pre[parsed[2]:].strip():
                caption_content, label_cmd, _end = parsed
                pre = pre[:cap_idx]
        result.append(pre)

        end_pos = tab_end
        if caption_content is None:
            # \caption{} immediately AFTER the tabular
            ws_m = re.match(r'\s*', text[tab_end:])
            parsed = _parse_caption(text, tab_end + ws_m.end())
            if parsed:
                caption_content, label_cmd, end_pos = parsed

        result.append(_emit_table_float(
            tabular_block, caption_content, label_cmd, placement, centering,
            caption_tcignore))
        pos = end_pos

    return ''.join(result)


_DISPLAY_MATH_CLOSE_RE = re.compile(
    r'(?:\\\]|\\end\{(?:equation|align|gather|multline|eqnarray)\*?\}|\$\$)\s*$'
)

_TRAILING_EQ_NUMBERING_RE = re.compile(
    r'(?:\s*\\(?:label|tag\*?)\{[^{}]*\}|\s*\\(?:nonumber|notag)\b)+\s*$'
)


def _item_needs_period(item):
    """
    True if `item` (already stripped) lacks terminal sentence punctuation.

    An item ending in a display-math closer (\\], \\end{equation}, $$, ...)
    is checked for punctuation *before* that closer, since the sentence-
    ending period conventionally sits inside the math (e.g. '\\,.\\]')
    rather than after it -- otherwise a period gets appended after the
    closer too, producing a doubled '.\\].'.  Trailing equation-numbering
    commands (\\label{}, \\tag{}, \\nonumber, \\notag) are skipped too, so
    '... .\\label{eq:x} \\end{equation}' is recognized as punctuated.
    Trailing closing quotes ('' ' ") are skipped as well: American style
    puts the period inside the quote, so '... why.''' is punctuated.
    """
    m = _DISPLAY_MATH_CLOSE_RE.search(item)
    if m:
        pre = _TRAILING_EQ_NUMBERING_RE.sub('', item[:m.start()]).rstrip()
        return not pre or pre[-1] not in '.!?:'
    pre = item.rstrip('\'"')
    return not pre or pre[-1] not in '.!?:'


_LIST_TOKEN_RE = re.compile(
    r'\\(?:(begin|end)\{(enumerate|itemize|description)\}|item\b)'
)
# Text ending in a list or float, whatever closes after it (\end{center},
# \end{block}, the '}' of a {\small ...} group).
_LIST_END_RE = re.compile(
    r'\\end\{(?:enumerate|itemize|description|figure\*?|table\*?)\}'
    r'(?:\s|\}|\\end\{[A-Za-z]+\*?\})*$'
)
# Beamer-only list syntax: \begin{itemize}[<+->], \begin{enumerate}[(a)],
# \item<2-| alert@3>.
_LIST_OPTION_RE = re.compile(
    r'(\\begin\{(?:enumerate|itemize|description)\})'
    r'\s*\[(?:[^\[\]{}]|\{[^{}]*\})*\]'
)
_ITEM_OVERLAY_RE = re.compile(r'(\\item)[ \t]*<[\w+\-.,:|@() ]*>')


def _split_list_items(content, start):
    """
    Split the list whose body begins at `start` into its own items.

    Returns (items, end), where end is the position after the matching
    \\end{...}, or None if the list is never closed.  Lists nested inside an
    item stay in that item verbatim, set off by blank lines (so that
    _join_paragraph_lines leaves them alone) and with inner blank lines removed.
    """
    items = ['']
    depth = 0
    pos = start
    for m in _LIST_TOKEN_RE.finditer(content, start):
        kind = m.group(1)
        if kind == 'begin':
            if depth == 0:
                items[-1] += content[pos:m.start()]
                pos = m.start()
            depth += 1
        elif kind == 'end' and depth == 0:
            items[-1] += content[pos:m.start()]
            return items, m.end()
        elif kind == 'end':
            depth -= 1
            if depth == 0:
                nested = re.sub(r'\n\s*\n', '\n', content[pos:m.end()])
                items[-1] = items[-1].rstrip() + '\n\n' + nested + '\n\n'
                pos = m.end()
        elif depth == 0:
            items[-1] += content[pos:m.start()]
            items.append('')
            pos = m.end()
    return None


def _flatten_lists(content):
    """
    Convert top-level enumerate and itemize environments to prose paragraphs.
    Each \\item becomes a sentence (appending '.' if needed).  A list nested
    inside an item is kept as a list; the text after it starts a new paragraph.
    Beamer-only list options and \\item overlay specs are dropped throughout.
    """
    content = _LIST_OPTION_RE.sub(r'\1', content)
    content = _ITEM_OVERLAY_RE.sub(r'\1', content)
    result = []
    pos = 0
    begin_pat = re.compile(r'\\begin\{(?:enumerate|itemize)\}')
    while True:
        m = begin_pat.search(content, pos)
        split = _split_list_items(content, m.end()) if m else None
        if split is None:
            break
        result.append(content[pos:m.start()])
        items, pos = split
        text = ''
        for item in items:
            item = item.strip()
            if not item:
                continue
            ends_with_list = _LIST_END_RE.search(item)
            if not ends_with_list and _item_needs_period(item):
                item += '.'
            text += item + ('\n\n' if ends_with_list else ' ')
        if text:
            result.append('\n' + text.rstrip() + '\n')
            if _LIST_END_RE.search(text.rstrip()):
                result.append('\n')
    result.append(content[pos:])
    return ''.join(result)


# ---------------------------------------------------------------------------
# Preamble metadata helpers
# ---------------------------------------------------------------------------

def _extract_preamble(src):
    """Return text before \\begin{document}, or full src if not found."""
    doc_start = src.find(r'\begin{document}')
    return src[:doc_start] if doc_start != -1 else src


def extract_passthrough_packages(src):
    r"""
    Return \\usepackage lines from the Beamer preamble whose packages are all in
    the curated ``_PASSTHROUGH_PACKAGES`` allowlist (math + table packages).

    A line like ``\usepackage[opts]{a,b}`` is passed through unchanged only if
    every package name (a, b) is in the allowlist.  Options are preserved.
    Deduplicates by exact line content. Returns a newline-joined string, or ''
    if none.
    """
    preamble = _extract_preamble(src)
    seen = set()
    lines = []
    for line in preamble.splitlines():
        s = line.strip()
        if not s.startswith(r'\usepackage'):
            continue
        # Extract the braced package list: \usepackage[...]{pkg1,pkg2}
        m = re.search(r'\{([^}]+)\}', s)
        if not m:
            continue
        pkg_names = {p.strip() for p in m.group(1).split(',')}
        if pkg_names and pkg_names <= _PASSTHROUGH_PACKAGES:
            if s not in seen:
                seen.add(s)
                lines.append(s)
    return '\n'.join(lines)


# User macro definitions carried from the Beamer preamble into the manuscript
# preamble by extract_passthrough_macros.  \renewcommand is deliberately not
# carried: in real decks it only retunes Beamer/template internals
# (\thesection etc.), which would override the journal class's own.
_MACRO_DEF_RE = re.compile(
    r'\\(newcommand|providecommand|DeclareMathOperator)(\*?)\s*'
    r'(?:\{\s*(\\[A-Za-z@]+)\s*\}|(\\[A-Za-z@]+))'
)
# A definition whose text mentions any of these only makes sense in Beamer.
_BEAMER_ONLY_RE = re.compile(
    r'\\(?:setbeamer\w*|usebeamer\w*|insert\w*|beamer\w*|usetheme|'
    r'use\w*theme|alert|structure|only|onslide|uncover|visible|invisible|'
    r'pause|temporal|alt|note|againframe|framezoom|frametitle|framesubtitle)'
    r'(?![A-Za-z])'
    r'|\bframenumber\b|\{frame\}'
)
# Macros the converter expands in the body itself (preprocess_body / the
# endmatter helpers), so their slide-sized definitions must not come along.
_EXPANDED_MACROS = frozenset({r'\fig'})


def _in_tex_comment(text, pos):
    """True if `pos` is preceded on its line by an unescaped '%'."""
    line = text[text.rfind('\n', 0, pos) + 1:pos]
    return re.search(r'(?<!\\)(?:\\\\)*%', line) is not None


def extract_passthrough_macros(src):
    r"""
    Return the user macro definitions from the Beamer preamble that are safe
    to carry into the manuscript preamble, and the names of those skipped.

    Carried: ``\newcommand``, ``\providecommand``, ``\DeclareMathOperator``
    (starred forms too), with optional ``[n][default]`` arguments and a
    brace-balanced body of any length, reproduced verbatim.  Skipped:
    definitions that use Beamer-only commands (``_BEAMER_ONLY_RE``) and
    macros the converter expands itself (``_EXPANDED_MACROS``).  Commented-out
    definitions are ignored.

    Returns (block, skipped): block is a newline-joined string ('' if none);
    skipped is a list of macro names.
    """
    preamble = _extract_preamble(src)
    defs, skipped = [], []
    pos = 0
    while True:
        m = _MACRO_DEF_RE.search(preamble, pos)
        if not m:
            break
        if _in_tex_comment(preamble, m.start()):
            pos = m.end()
            continue
        name = m.group(3) or m.group(4)
        i = m.end()
        # \newcommand: up to two [..] optional groups before the body
        while True:
            j = i
            while j < len(preamble) and preamble[j].isspace():
                j += 1
            if m.group(1) != 'DeclareMathOperator' and j < len(preamble) and preamble[j] == '[':
                close = preamble.find(']', j)
                if close == -1:
                    break
                i = close + 1
                continue
            break
        # body: the one brace group after the (braced or bare) name
        j = i
        while j < len(preamble) and preamble[j].isspace():
            j += 1
        if j >= len(preamble) or preamble[j] != '{':
            pos = m.end()          # malformed / \newcommand\x\y form: skip
            continue
        body, end = _extract_brace_group(preamble, j)
        text = preamble[m.start():end]
        pos = end
        if name in _EXPANDED_MACROS or _BEAMER_ONLY_RE.search(body):
            skipped.append(name)
            continue
        defs.append(text)
    return '\n'.join(defs), skipped


def passthrough_preamble_block(src, default_packages=''):
    r"""
    Packages (``extract_passthrough_packages``), then any package named in
    `default_packages` (a ``\usepackage{a,b}`` line) that the deck does not
    load itself, then user macro definitions (``extract_passthrough_macros``),
    as one newline-joined block for the manuscript preamble.  Defaults go
    after the deck's lines so the deck's options (e.g. ``[fleqn]{mathtools}``,
    which loads amsmath) win without an option clash.  Beamer loads amsmath
    implicitly, so decks often use ``\text`` without loading it.  Prints one
    stderr note naming Beamer-only definitions that were not carried.
    """
    pkgs = extract_passthrough_packages(src)
    m = re.search(r'\{([^}]+)\}', default_packages)
    if m:
        loaded = {p.strip()
                  for line in pkgs.splitlines()
                  for p in re.search(r'\{([^}]+)\}', line).group(1).split(',')}
        missing = [p.strip() for p in m.group(1).split(',')
                   if p.strip() not in loaded]
        if missing:
            pkgs = '\n'.join(x for x in [pkgs, r'\usepackage{%s}' % ','.join(missing)] if x)
    macros, skipped = extract_passthrough_macros(src)
    skipped = [n for n in skipped if n not in _EXPANDED_MACROS]
    if skipped:
        print('Note: Beamer-only macro definition(s) not carried to the '
              'manuscript preamble: ' + ', '.join(skipped), file=sys.stderr)
    parts = [pkgs]
    if macros:
        parts.append('%% User macros carried from the Beamer preamble\n' + macros)
    return '\n'.join(x for x in parts if x)


def _extract_bib_file(src):
    """Return the first bib filename from \\bibliography{...} in src, or 'references'."""
    m = re.search(r'\\bibliography\{([^}]+)\}', src)
    return m.group(1) if m else 'references'


def _extract_bib_style(src):
    """Return the \\bibliographystyle argument from src, or None if not present."""
    m = re.search(r'\\bibliographystyle\{([^}]+)\}', src)
    return m.group(1) if m else None


def _split_authors(author_raw):
    """Split an \\author{} argument on _AUTHOR_SEP_RE at brace depth 0 only,
    so the comma in \\inst{1,2} does not start a new author."""
    parts, start = [], 0
    for m in _AUTHOR_SEP_RE.finditer(author_raw):
        before = re.sub(r'\\[{}]', '', author_raw[:m.start()])
        if before.count('{') > before.count('}'):
            continue
        parts.append(author_raw[start:m.start()])
        start = m.end()
    parts.append(author_raw[start:])
    return [p.strip() for p in parts if p.strip()]


def _parse_inst_blocks(src):
    """Parse \\author{} and \\institute{} from Beamer source.

    Returns (parsed, inst_map, inst_nums):
      parsed:    [(clean_name, [inst_num, ...]), ...]; the list is empty
                 for an author without \\inst and has several entries for
                 \\inst{1,2} (or \\inst{1}\\inst{2})
      inst_map:  {inst_num: affiliation_text}
      inst_nums: ordered list of inst numbers referenced by authors
                 (empty when no \\inst markup is present)
    The caller handles the no-\\inst fallback (default text differs by format).
    parsed is never empty: a missing \\author{} yields [('First Last', [])].
    """
    author_raw = _extract_preamble_arg(src, 'author') or ''
    parsed = []
    for entry in _split_authors(author_raw):
        markers = list(_INST_RE.finditer(entry))
        name = entry[:markers[0].start()].strip() if markers else entry
        nums = [int(n) for m in markers for n in m.group(1).split(',')]
        parsed.append((name, nums))
    if not parsed:
        # No \author{} (or an empty one): placeholder, like the affiliation
        # placeholder callers emit when \institute{} is absent.
        parsed = [('First Last', [])]

    institute_raw = _extract_preamble_arg(src, 'institute') or ''
    institute_raw = re.sub(r'(?<!\\)%[^\n]*', '', institute_raw)
    inst_parts = re.split(r'\\and\b', institute_raw)
    inst_map = {}
    for part in inst_parts:
        part = part.strip()
        if not part:
            continue
        inst_m = re.search(r'\\inst\{(\d+)\}', part)
        if inst_m:
            inst_map[int(inst_m.group(1))] = part[inst_m.end():].strip()
        else:
            inst_map.setdefault(1, part)

    inst_nums = []
    seen = set()
    for _, nums in parsed:
        for num in nums:
            if num not in seen:
                inst_nums.append(num)
                seen.add(num)

    return parsed, inst_map, inst_nums


def _extract_preamble_arg(src, cmd):
    """
    Extract the main brace argument of \\cmd[opt]{arg} anywhere in src.
    Uses balanced brace matching so nested braces are handled.
    Returns the content string, or None if not found.
    """
    m = re.search(r'\\' + re.escape(cmd) + r'(\[[^\]]*\])?\s*\{', src)
    if not m:
        return None
    content, _ = _extract_brace_group(src, m.end() - 1)
    return content.strip()


def _abbreviate_name(full_name):
    """
    'Michael K. Tippett' -> 'M. K. Tippett'
    Each word before the last becomes its first letter + period.
    Words already ending in '.' are kept as-is.
    """
    parts = full_name.strip().split()
    if len(parts) <= 1:
        return full_name
    initials = [p if p.endswith('.') else p[0] + '.' for p in parts[:-1]]
    return ' '.join(initials) + ' ' + parts[-1]


# ---------------------------------------------------------------------------
# Pipeline helpers shared by both converters
# ---------------------------------------------------------------------------

def preprocess_body(src):
    """
    Extract the body between \\begin{document} and \\end{document},
    strip Beamer theme/display commands, and strip comment lines.
    Returns the cleaned body string.
    """
    doc_match = re.search(
        r'\\begin\{document\}(.*?)\\end\{document\}',
        src, re.DOTALL
    )
    body = doc_match.group(1) if doc_match else src

    body = _BEAMER_BODY_CMDS_RE.sub('', body)
    body = _BEAMER_SETUP_RE.sub('', body)

    # Strip beamer housekeeping outside frames, but NOT counter resets for
    # figure/table (\renewcommand\thefigure/\thetable and \setcounter{figure/table}
    # are passed through to the manuscript for supplemental numbering).
    body = re.sub(r'\\setcounter\{(?!(?:figure|table)\})[^}]*\}\{[^}]*\}', '', body)
    body = re.sub(r'\\renewcommand\\(?!the(?:figure|table)\b)[a-zA-Z]+(\[[^\]]*\])?\{[^}]*\}', '', body)

    # Strip comment lines — negative lookbehind preserves \%
    body = re.sub(r'(?<!\\)%[^\n]*', '', body)

    # Expand \fig{path} -> \includegraphics{path}
    # \fig is the standard Beamer shorthand defined in CLAUDE.md; slide-specific
    # size options are stripped here so _restructure_figures can apply
    # manuscript-appropriate widths.
    body = re.sub(r'\\fig\{([^}]+)\}', r'\\includegraphics{\1}', body)

    return body


def build_event_list(body, keep_bibliographystyle=True):
    """
    Scan preprocessed body and return a sorted list of
    (position, type, content) events.

    Types:
      'section'     — \\section{Title} or \\subsection{Title}
      'frame'       — frame content (transformed later)
      'passthrough' — figure-counter resets and bibliography commands

    keep_bibliographystyle: if False, \\bibliographystyle{} commands are
      omitted from passthrough events (AGU class sets this automatically).
    """
    events = []

    for m in re.finditer(r'\\(?:sub)?section\*?\{' + _TITLE + r'\}(?:\s*\\label\{[^}]*\})?', body):
        events.append((m.start(), 'section', m.group(0).strip()))

    frame_pat = re.compile(r'\\begin\{frame\}.*?\\end\{frame\}', re.DOTALL)
    frame_ranges = []
    for m in frame_pat.finditer(body):
        frame_ranges.append((m.start(), m.end()))
        raw_frames = extract_frames(m.group(0))
        if raw_frames:
            events.append((m.start(), 'frame', raw_frames[0]['content']))

    # Pass through verbatim: figure-counter resets and bibliography commands.
    # Only capture occurrences that are OUTSIDE frame environments.

    bib_style_pat = r'\\bibliographystyle\{[^}]*\}|' if keep_bibliographystyle else ''
    passthrough_pat = re.compile(
        r'\\renewcommand\\the(?:figure|table)\{(?:[^{}]|\{[^}]*\})*\}'
        r'|\\setcounter\{(?:figure|table)\}\{[^}]*\}'
        r'|\\clearpage\b'
        r'|' + bib_style_pat +
        r'\\bibliography\{[^}]*\}'
    )
    for m in passthrough_pat.finditer(body):
        if not any(start <= m.start() < end for start, end in frame_ranges):
            events.append((m.start(), 'passthrough', m.group(0)))

    events.sort(key=lambda x: x[0])
    return events


def extract_abstract(events):
    """
    Find \\section{Abstract} in events, consume the section header and all
    immediately following frame events, transform their content, and return
    (abstract_text, remaining_events).
    """
    abstract_text = 'Abstract text here.'
    i = 0
    while i < len(events):
        _pos, etype, content = events[i]
        sec_title_m = re.match(r'\\(?:sub)?section\*?\{' + _TITLE + r'\}', content)
        sec_title = sec_title_m.group(1).strip().lower() if sec_title_m else ''
        if etype == 'section' and sec_title == 'abstract':
            abstract_parts = []
            j = i + 1
            while j < len(events) and events[j][1] == 'frame':
                transformed = transform_content(events[j][2])
                if transformed.strip():
                    abstract_parts.append(transformed.strip())
                j += 1
            if abstract_parts:
                abstract_text = '\n  '.join(abstract_parts)
            remaining = events[:i] + events[j:]
            return abstract_text, remaining
        i += 1
    return abstract_text, events


def is_si_section(event_content):
    r"""True if a 'section' event's \section{...} string marks the SI boundary."""
    return bool(_SI_SECTION_RE.search(event_content))


def is_appendix_section(event_content):
    r"""
    True if a 'section' event's \section{...} string marks the start of
    appendix material. Only a top-level \section (never \subsection) can
    open the appendix, and the title must begin with "Appendix"
    (_APPENDIX_SECTION_RE) -- stricter than is_si_section's unanchored
    search, since "Appendix" is a common enough word that an unanchored
    match would misfire on ordinary section titles.
    """
    m = re.match(r'\\section\*?\{' + _TITLE + r'\}', event_content)
    if not m:
        return False
    return bool(_APPENDIX_SECTION_RE.match(m.group(1)))


def _appendix_title(section_content):
    r"""
    Title text for one appendix, stripped of its "Appendix"/"Appendix A"
    marker prefix: \section{Appendix B: Derivation details} -> "Derivation
    details". Returns '' when nothing is left (bare \section{Appendix} or
    \section{Appendix A}) -- callers supply a placeholder in that case.
    """
    m = re.match(r'\\section\*?\{' + _TITLE + r'\}', section_content)
    title = m.group(1).strip() if m else ''
    return _APPENDIX_PREFIX_RE.sub('', title, count=1).strip()


def extract_appendix(events):
    r"""
    Find the \section{...} event that opens the appendix (is_appendix_section),
    consume it and every following event up to the SI section marker (or the
    end of the list), and split that range into one or more appendices.

    Within the consumed range, each top-level \section{...} event (other than
    the SI marker, which ends the range) opens a new appendix, titled via
    _appendix_title. \subsection{...} 'section' events, 'frame' events, and
    ordinary 'passthrough' events (\clearpage, figure/table counter resets)
    all accumulate into the current appendix's own event list unchanged, to
    be assembled later with assemble_body.

    A bare \bibliography{}/\bibliographystyle{} passthrough is never
    appendix content -- decks commonly place these just before the SI
    section, which would otherwise land them inside the last appendix and
    duplicate the converter's own injected bibliography. Such events are
    left in remaining_events instead, for the caller's existing dedup pass.

    Returns (appendices, remaining_events):
      appendices: list of (title, events) tuples in document order; []
        when no appendix section is found.
      remaining_events: events with the consumed range removed (any bare
        bibliography passthrough within that range is kept, at the end).
    """
    i = 0
    while i < len(events):
        _pos, etype, content = events[i]
        if etype == 'section' and is_appendix_section(content):
            appendices = []
            cur_title = _appendix_title(content)
            cur_events = []
            leftover = []
            j = i + 1
            while j < len(events):
                _jpos, jtype, jcontent = events[j]
                if jtype == 'section' and not jcontent.startswith(r'\subsection'):
                    if is_si_section(jcontent):
                        break
                    appendices.append((cur_title, cur_events))
                    cur_title = _appendix_title(jcontent)
                    cur_events = []
                    j += 1
                    continue
                if jtype == 'passthrough' and re.search(r'\\bibliography(?:style)?\{', jcontent):
                    leftover.append(events[j])
                    j += 1
                    continue
                cur_events.append(events[j])
                j += 1
            appendices.append((cur_title, cur_events))
            return appendices, events[:i] + leftover + events[j:]
        i += 1
    return [], events


def extract_email(src):
    """Return email from the %% EMAIL: address sentinel (legacy alias
    %% AGU_EMAIL: also accepted), or placeholder."""
    m = re.search(r'^%%\s*(?:AGU_)?EMAIL:\s*(.+)$', src, re.MULTILINE)
    return m.group(1).strip() if m else 'email@institution.edu'


def extract_sentinel_block(body, label):
    r"""
    Return (start, end, inner_text) or None.

    label is a canonical name from _SENTINEL_ALIASES (DATA, COI, ACKS).
    inner_text has its comments stripped, as preprocess_body does for the body.
    Matches line-anchored sentinels under any accepted spelling:
        %% <NAME>_BEGIN
        ...inner_text...
        %% <NAME>_END
    e.g. %% DATA_BEGIN or the legacy %% AGU_OPENRESEARCH_BEGIN.
    """
    names = '|'.join(_SENTINEL_ALIASES[label])
    begin_pat = re.compile(r'^%+\s*(?:' + names + r')_BEGIN\s*$', re.MULTILINE)
    end_pat   = re.compile(r'^%+\s*(?:' + names + r')_END\s*$',   re.MULTILINE)
    m_begin = begin_pat.search(body)
    m_end   = end_pat.search(body)
    if m_begin and m_end and m_begin.end() < m_end.start():
        # The block is cut from the raw source, before preprocess_body strips
        # comments from the body, so strip them here too: otherwise a
        # commented-out line is joined into the paragraph and its "%" hides
        # everything after it (e.g. a commented "% \item" as the first
        # Acknowledgments item emptied the section; slides-mjo-v6).
        inner = re.sub(r'^[ \t]*(?<!\\)%[^\n]*\n?', '', body[m_begin.end():m_end.start()],
                       flags=re.MULTILINE)
        inner = re.sub(r'(?<!\\)%[^\n]*', '', inner)
        return m_begin.start(), m_end.end(), inner
    return None


def strip_frame_wrappers(text):
    r"""
    Remove \begin{frame}...(title line)...\end{frame} wrappers, keeping
    only the frame body.  Multiple frames are joined with a blank line.
    If no frames are found (sentinels inside a frame body), returns text
    stripped and unchanged.
    """
    pat = re.compile(r'\\begin\{frame\}[^\n]*\n(.*?)\\end\{frame\}', re.DOTALL)
    bodies = [m.group(1).strip() for m in pat.finditer(text)]
    return '\n\n'.join(bodies) if bodies else text.strip()


def extract_key_points(events):
    r"""
    Find \section*{Key points}, consume it and its following frames,
    return (items, remaining_events).

    items: list of item strings; [] when no Key points section is found
    (callers supply their own defaults or drop them).
    """
    i = 0
    while i < len(events):
        _pos, etype, content = events[i]
        if etype == 'section':
            m = re.match(r'\\section\*?\{' + _TITLE + r'\}', content)
            title = m.group(1).strip().lower() if m else ''
            if 'key point' in title:
                items = []
                j = i + 1
                while j < len(events) and events[j][1] == 'frame':
                    frame_content = events[j][2]
                    for item_m in re.finditer(r'\\item\s+(.*?)(?=\\item|\\end|$)',
                                              frame_content, re.DOTALL):
                        text = item_m.group(1).strip()
                        text = re.sub(r'\s+', ' ', text)
                        if text:
                            items.append(text)
                    j += 1
                return items, events[:i] + events[j:]
        i += 1
    return [], events


def extract_plain_language_summary(events):
    r"""
    Find \section*{Plain Language Summary}, consume it and its following
    frames, return (pls_text_or_None, remaining_events).
    Mirrors extract_abstract; returns None when no PLS section is found.
    """
    i = 0
    while i < len(events):
        _pos, etype, content = events[i]
        if etype == 'section':
            m = re.match(r'\\section\*?\{' + _TITLE + r'\}', content)
            title = m.group(1).strip().lower() if m else ''
            if 'plain language' in title:
                parts = []
                j = i + 1
                while j < len(events) and events[j][1] == 'frame':
                    transformed = transform_content(events[j][2])
                    if transformed.strip():
                        parts.append(transformed.strip())
                    j += 1
                pls_text = '\n  '.join(parts) if parts else None
                return pls_text, events[:i] + events[j:]
        i += 1
    return None, events


def assemble_body(events, figure_opts=None):
    """
    Iterate events, transform frames, and join into a manuscript body string.
    figure_opts is passed through to transform_content.
    """
    if not events:
        return ''
    parts = []
    for _pos, etype, content in events:
        if etype == 'section':
            parts.append(content)  # full \section{...} possibly with \label
        elif etype == 'passthrough':
            parts.append(content)
        else:
            transformed = transform_content(content, figure_opts=figure_opts)
            if transformed.strip():
                parts.append(transformed)
    return '\n\n'.join(parts)
