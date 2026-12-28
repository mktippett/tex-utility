# Spec: beamer_to_ams.py

## 1. Purpose

Convert a Beamer slide deck (`.tex`) to a draft AMS journal manuscript
(`\documentclass{ametsocV6.1}`) suitable for sharing with coauthors.
The script restructures slide content into prose paragraphs and figure
environments, extracts metadata (title, authors, affiliations, abstract)
from the Beamer preamble, and emits a compilable `.tex` file.

---

## 2. Inputs

| File | Relevant content | Notes |
|------|-----------------|-------|
| `slides.tex` | Full Beamer source | Preamble + `\begin{document}...\end{document}` |

Key preamble commands parsed:

| Command | Extracted field |
|---------|----------------|
| `\title[short]{Long title}` | AMS `\title{}` |
| `\author[short]{Name\inst{N} \and Name\inst{N}}` or `\author[short]{Name\inst{N}, Name\inst{N}, and Name\inst{N}}` | AMS `\authors{}` with `\aff{}` and `\correspondingauthor{}` |
| `\institute[]{...}` | AMS `\affiliation{\aff{a}{...}\\...}` |

---

## 3. Outputs

| File | Contents | Format |
|------|----------|--------|
| `<stem>_manuscript.tex` | AMS manuscript skeleton | UTF-8 LaTeX |

Output preamble includes: `\usepackage[T1]{fontenc}` (first line after
`\documentclass` — `ametsocV6.1.cls` loads Times-like fonts via
`mathptmx`/`newtxtext` but never loads `fontenc` itself, and without T1 the
default OT1 encoding silently mis-substitutes non-ASCII text-mode commands
like `\l`, breaking word spacing; see 2026-08-20 in §7), `\title{}`,
`\authors{}` (corresponding-author
email from the `%% EMAIL:` sentinel, shared with the AGU converter; legacy
`%% AGU_EMAIL:` accepted; placeholder if absent), `\affiliation{}`,
`\abstract{}` (populated from
`\section{Abstract}` frame content), and — after `\maketitle` — a commented
`%\statement` block (see §4.8).

No journal-name/journal-key directive is emitted at all: AMS removed the
per-journal macro from `ametsoc.cls` in package v5.0 (2020; see
`ams/AMS LaTeX Package V6.1/README.txt`, "Removed option to select journal
name for two-column") and neither `ametsocV6.1.cls` nor `templateV6.1.tex`
retains any journal-selection command, live or commented. This differs from
AGU, where `\journalname{}` is a real, live macro (see §4.1b history below
and `specs/beamer_to_agu_spec.md`).

Endmatter (`\acknowledgments` + `\datastatement`, see §4.9) is emitted
immediately before the bibliography in both postamble variants:
- **No supplemental section**: endmatter + `\bibliographystyle{...}` + `\bibliography{...}` + `\end{document}` — bib commands built from raw source, not from passthrough events.
- **Supplemental section present**: endmatter + bib commands are injected into the event list before the supplemental content (see §4.5); postamble is `\end{document}` only.

### `%TC:ignore` / `%TC:endignore` markers (texcount, 2026-07-02; word-count
scope corrected 2026-09-15)

AMS's published word-limit rule (7500 words) **counts** body text,
acknowledgments, and appendixes, and excludes the title page, abstract,
references, captions, tables, and figures — confirmed on two independent
searches of AMS author guidance (`ametsoc.org` returns 403 to direct
fetches, so this is search-sourced, not quoted from the primary page).
Unlike AGU's word-count rule, it also excludes **captions**. Verified against
`texcount -sum` behavior directly (no file-level directive short of
`%TC:ignore` wrapping reliably zeroes a region; `%TC:macro \caption 0` was
tested and has no effect on `-sum`):

- Front matter (`_build_preamble`, revised 2026-11-15): two ignore blocks —
  `%TC:ignore` after `\begin{document}` through `%TC:endignore` after the
  affiliation block (title/authors/affiliation), and a second pair around
  `\maketitle` alone. The `\abstract{}` between them is **not** ignored;
  instead a preamble directive `%TC:macro \abstract [other]` sends its
  argument to texcount's "words outside text" counter (counter 3), which is
  otherwise empty because every main-text caption — generated or verbatim passthrough — is `%TC:ignore`-wrapped
  and SI is ignored. The intended command is
  `texcount -sum=1,1,0,0,0,1,1` (default `-sum` weights with counter 3
  zeroed; user alias `tc_ams`, named `tc` until 2026-12-28): Sum = body count under AMS's limit, "Words
  outside text" = abstract count. Plain `-sum` now **includes** the
  abstract — a deliberate trade for getting the abstract count from one
  run. `-sum=1,1` is not equivalent: unspecified weights become 0, dropping
  the math counters that default `-sum` includes. Verified on
  `enso-global-temperature-slides-v5.tex`: weighted Sum 2614 (identical to
  the pre-change `-sum`), outside text 103 = abstract, zero errors.
- Captions: every generated `\caption{...}` — figure **and** table — is
  individually wrapped in `%TC:ignore`/`%TC:endignore`
  (`_restructure_figures`/`_restructure_tables`, gated by the
  `caption_tcignore` option threaded through `figure_opts`; AMS sets
  `_AMS_FIGURE_OPTS = {'placement': '', 'caption_tcignore': True}`, AGU leaves it `False` so
  its captions still count per AGU's rule) — **except** captions inside the
  Supplemental Information section (see below), which must not get this
  per-caption wrapping.
- Verbatim-passthrough captions (added 2026-11-15): floats the deck already
  wrote as `figure`/`table` environments bypass `_restructure_figures`, so
  their captions got no markers and were counted (512 caption words in
  `neuralGCM-TC/slides-clim-v1`, plus 13 caption inline-math items that
  default `-sum` weights count as body). `_tcignore_all_captions` runs on
  the assembled main body (not the SI body) and wraps every remaining
  `\caption`/`\captionof` in flush-left `%TC:ignore`/`%TC:endignore` lines.
  It tracks the toggle state and skips any caption already inside an
  ignored region (the generated per-caption pairs, the SI region opened at
  `%% SI_BEGIN`), and skips captions on commented-out lines (the inserted
  newline would uncomment them). It omits the leading newline when the
  caption already starts a line, so no blank line (`\par`) is introduced;
  verified the regenerated clim-v1 PDF is byte-size identical.
- texcount's `%TC:ignore`/`%TC:endignore` markers are an on/off **toggle**,
  not a nesting counter: a `%TC:endignore` while already ignoring turns
  ignoring off, even if it was meant to close an "inner" pair. SI content
  already sits inside the outer SI `%TC:ignore` (see below), so if its
  figures/tables were also given the per-caption `caption_tcignore`
  wrapping, the first caption's `%TC:endignore` would flip ignoring off
  mid-SI and desync the toggle from the actual `\begin{figure}`/`\end{figure}`
  pairs for the rest of the document — texcount then reports `Environment
  \begin{document} ended with \end{figure}` and a stray `%TC:endignore
  without corresponding %TC:ignore` (found 2026-07-08). Fixed by splitting
  the event list at the `%% SI_BEGIN` marker (`convert()`) and assembling
  the SI portion with `figure_opts={'caption_tcignore': False}` — SI figures
  get no per-caption ignore markers since the outer SI ignore already covers
  them.
- Endmatter: the `\acknowledgments` + `\datastatement` block is **NOT**
  wrapped in `%TC:ignore` (fixed 2026-09-15; previously it was, which
  under-counted every manuscript against AMS's real policy — see §7). The
  data availability statement isn't named on either side of AMS's exclusion
  list; treated as counted here, the conservative reading, since
  over-counting costs an author a trim rather than a bounced submission at
  the limit.
- Appendix (added 2026-09-15, see §4.10): also **NOT** wrapped in
  `%TC:ignore` — appendixes count toward the word limit same as the main
  body. Appendix captions still get the normal per-caption
  `caption_tcignore` wrapping via `_AMS_FIGURE_OPTS`, same as everywhere
  else in the main text.
- Supplemental Information: when a supplemental section is present, the
  injected bib block opens `%TC:ignore` right after `%% SI_BEGIN`; the
  postamble closes it with `%TC:endignore` immediately before
  `\end{document}`. This mirrors AGU's SI wrapping and lets `extract_main.py`'s
  existing orphan-`%TC:ignore` rebalancing (see `specs/extract_main_spec.md`)
  handle the split cleanly — validated end-to-end: `texcount -total -sum` on
  the combined file and on the `extract_main.py`-split `main.tex` both report
  the same Sum, zero "words outside text," and zero errors.
- All markers are emitted flush-left on their own line (required by
  texcount). `%TC:macro` directives were tried and rejected as a way to
  *zero* a region — they didn't change `-sum`; only `%TC:ignore` wrapping
  (or a runtime `-sum=` flag, not file-bakeable) works. `%TC:macro` *is*
  used (2026-11-15) to *reroute* the abstract into counter 3, paired with
  the `-sum=` weights that drop that counter — see Front matter above.

---

## 4. Algorithm

### 4.1 Metadata extraction (from full source before `\begin{document}`)

1. **Title**: regex for `\title[opt]{...}`, extract with `_extract_brace_group`.
2. **Authors / affiliations**: call `_parse_inst_blocks(src)` (shared,
   `beamer_common.py`) to parse `\author{...}` and
   `\institute{\inst{N} text \and \inst{N} text}`.  The author list is split
   on either the Beamer `\and` command or a comma-separated English list
   (`_AUTHOR_SEP_RE` in `beamer_common.py`), so both
   `Name\inst{N} \and Name\inst{N}` and
   `Name\inst{N}, Name\inst{N}, and Name\inst{N}` are accepted. Map `\inst{N}`
   numbers to `aff` letters (a, b, …) in order of first appearance. Separators
   inside braces are ignored (`_split_authors`), so `\inst{1,2}` stays with its
   author and gives `\aff{a,b}`, letters in alphabetical order.  Build:
   - `\authors{}` joined per the AMS template byline convention: a comma
     immediately after each name (before `\aff{}`) except the last author,
     and a literal `and ` prefix on the last author only — e.g.
     `\authors{Name\aff{a}\correspondingauthor{Abbrev.,\n    email} Name\aff{b} and Name\aff{c}}`
     (not `and`-joined between every pair)
   - `\affiliation{\n  \aff{a}{text}\\\n  \aff{b}{text}\n}`
   First author is assumed corresponding; abbreviated name uses initials
   for all words except the last (`_abbreviate_name`).
3. **Packages and user macros** (shared, `passthrough_preamble_block`):
   allowlisted `\usepackage` lines (`extract_passthrough_packages`), then
   `\usepackage{…}` naming whichever of `amsmath`, `amssymb` the deck does not
   load itself (added after the deck's lines so its options win; since
   2026-11-20 — previously only when the deck loaded no allowlisted package at
   all), then user macro definitions.
   Rules as in `beamer_to_agu_spec.md` §4.6:

   `extract_passthrough_macros` (in `beamer_common.py`, added 2026-11-14) copies
   user macro definitions from the Beamer preamble into the manuscript preamble,
   verbatim, after the passthrough packages (via `passthrough_preamble_block`,
   under a `%% User macros carried from the Beamer preamble` comment). Carried:
   `\newcommand`, `\providecommand`, `\DeclareMathOperator`, starred or not,
   braced (`{\x}`) or bare (`\x`) name, up to two `[...]` optional groups, and a
   brace-balanced body of any length (multi-line `{%` bodies kept byte for byte).
   Not carried:
   - definitions inside a `%` comment (`_in_tex_comment`);
   - macros the converter expands itself (`_EXPANDED_MACROS` = `\fig`);
   - definitions whose body uses a Beamer-only command (`_BEAMER_ONLY_RE`:
     `\setbeamer*`, `\usebeamer*`, `\insert*`, `\beamer*`, `\alert`,
     `\structure`, `\only`, `\onslide`, `\uncover`, `\visible`, `\pause`,
     `\note`, `\frametitle`, …, `framenumber`, `{frame}`) — e.g. the template's
     `\startappendix`. One stderr `Note:` names these (not `\fig`);
   - `\renewcommand`, by decision: in every real deck it only retunes Beamer
     template internals (`\renewcommand{\thesection}`), which would override the
     journal class. The figure/table counter resets in the body are a separate
     mechanism (passthrough events) and are unaffected.
   Motivation: a deck's `\TODO{}` (or any user macro) used in the body reached
   the manuscript undefined and stopped the compile. Both journal classes load
   `xcolor`, so a red `\TODO` needs nothing more. A definition that still fails
   in the article class shows up in `extract_main`'s test compile.

### 4.2 Body preprocessing

Operates on the text between `\begin{document}` and `\end{document}`:

1. Strip beamer display commands (`\titlepage`, `\maketitle`, etc.).
2. Strip beamer theme commands (`\usetheme`, `\setbeamercolor`, etc.).
3. Strip `\setcounter` and `\renewcommand` **except** `\thefigure`/`\thetable` resets.
4. Strip comment lines with `(?<!\\)%[^\n]*` (negative lookbehind preserves `\%`).

### 4.3 Event list

Scan the preprocessed body and build a sorted list of `(position, type, content)`:

| Type | Source pattern | Output |
|------|---------------|--------|
| `section` | `\section{Title}`, `\section*{Title}`, `\subsection{Title}`, or `\subsection*{Title}` | Same command, unchanged (`\section{Title}` or `\subsection{Title}`) |
| `frame` | `\begin{frame}...\end{frame}` | transformed prose/figures |
| `passthrough` | `\renewcommand\thefigure{...}`, `\setcounter{figure}{...}`, `\renewcommand\thetable{...}`, `\setcounter{table}{...}`, `\clearpage` outside frames | verbatim |

`build_event_list(body, keep_bibliographystyle=False)` — `\bibliographystyle`
and `\bibliography` are **not** captured as passthrough events; they are
injected explicitly into the postamble (see §4.5).

Passthrough events are filtered to positions **outside** frame ranges to
avoid duplicating commands that also appear inside frame content.

### 4.4 Abstract extraction

Before emitting the body, scan the event list for `section: Abstract`.
Consume the section header and all immediately following `frame` events;
transform their content and join as the `\abstract{}` text.  Remove these
events from the body event list.

### 4.5 Bibliography extraction and supplemental reordering

`_extract_bib_file(src)` and `_extract_bib_style(src)` (both in `beamer_common.py`)
scan the **full raw source** with `re.search`, so they find `\bibliography{...}` and
`\bibliographystyle{...}` regardless of whether those commands appear inside or
outside a Beamer frame.

After extracting the abstract (and consuming Key points / PLS, §4.8), the
event list is scanned for a section matching `is_si_section` (shared matcher
in `beamer_common.py`: `supplement` or `supporting information`,
case-insensitive — one matcher for both converters, consistent with
`extract_main.py`'s fallback patterns):

- **No supplemental section**: `_build_postamble(bib_style, bib_file)` emits:
  ```latex
  \bibliographystyle{<style>}   % omitted if not found in source
  \bibliography{<file>}
  \end{document}
  ```
- **Supplemental section found**:
  1. Any `\bibliography{...}` passthrough events already parsed from the body are
     removed (prevents duplication).
  2. A new passthrough event is inserted immediately before the supplemental section:
     ```latex
     \acknowledgments
     ...
     \datastatement
     ...

     \appendix[A]                  % omitted / unlettered if 0 or 1 appendices (§4.10)
     \appendixtitle{...}
     ...
     \appendix[B]
     \appendixtitle{...}
     ...

     \bibliographystyle{<style>}   % if present
     \bibliography{<file>}
     \clearpage
     %% SI_BEGIN
     %TC:ignore
     \setcounter{page}{1}
     \begin{center}
     {\large\bfseries Supplemental material for:\par}
     \vskip 12pt
     {\large\bfseries <title>\par}
     \vskip 12pt
     {\normalsize <authors with \aff{} letters>\par}
     \vskip 6pt
     {\it <affiliations, one per \aff{} letter>\par}
     \end{center}
     \vskip 12pt
     \noindent{\it Corresponding author}: <first author full name>, <email>
     \clearpage
     ```
     The title page is built by `_build_si_titlepage(title, authors, aff_block,
     email)`, reusing the same `title_text`, `authors` (`(name, letter)` list from
     `_parse_authors_affiliations`), `affiliation_block`, and `email` already
     computed for the main title page — no re-parsing. `\maketitle` cannot be
     reused for this second title page: `ametsocV6.1.cls` does
     `\global\let\maketitle\relax`/`\global\let\@maketitle\relax` at the end of
     its first (and only) call, so the layout is hand-built to mirror
     `\@maketitle` (title in bold, authors normal weight, affiliations italic,
     all centered). Mirrors `beamer_to_agu.py`'s `_build_si_header`, styled after
     the AMS title page rather than AGU's SI header/checklist. Sits inside the
     `%TC:ignore` opened here (word-count exempt, like the main title page).
  3. The `\section{Supplemental…}` event is stripped (its following frame events
     remain, so the SI content appears after the title page's trailing `\clearpage`).
  4. Postamble is reduced to `\end{document}`.
  5. The event list is split at the `%% SI_BEGIN` passthrough marker: events
     before and including it (`main_events`) are assembled with
     `_AMS_FIGURE_OPTS` (`caption_tcignore=True`, per-caption ignore
     wrapping); events after it (`si_events`, the SI frames themselves) are
     assembled separately with `caption_tcignore=False`, since they already
     sit inside the outer SI `%TC:ignore` block opened in step 2 — see the
     toggle-desync note under §3.

This ensures references always precede supplemental content in the output, mirroring
the explicit reorder logic in `beamer_to_agu.py`. The `%% SI_BEGIN` comment
sentinel marks the SI boundary, consumed by `extract_main.py`
(`specs/extract_main_spec.md`) when splitting out a main-text-only manuscript.

### 4.6 Frame content transformation (`transform_content`)

Applied to each frame's raw content string in order:

1. **Font size/shape stripping** — `_strip_font_size_cmds`: removes `\tiny`,
   `\scriptsize`, `\footnotesize`, `\small`, `\large`, `\Large`, `\LARGE`,
   `\huge`, `\Huge`, `\bfseries`, `\itshape`, etc., and
   `\fontsize{S}{B}\selectfont`.
2. **Spacing/transition commands** — strip `\pause`, `\framebreak`, `\newpage`, `\medskip`,
   `\vspace{...}`, `\centering`, `\noindent`, `\setlength{..}{..}`, etc.,
   each with its full argument count (`\setlength`/`\addtolength` take two;
   starred forms like `\vspace*` included).
3. **Overlay commands** — `\only<>{}`, `\visible<>{}`, etc. → keep content.
4. **Unwrap** — `\alert{x}` → `x`; `\textcolor{c}{x}` → `x`; `\structure{x}` → `x`.

Steps 2–4 and `\framesubtitle` stripping (in `extract_frames`) all go through
`_rewrite_command` in `beamer_common.py`: optional `<overlay>` and `[opt]`,
then N brace-balanced arguments (any nesting depth; escaped `\{`/`\}` not
counted); an occurrence missing its arguments is left untouched (e.g. the
switch form `\onslide<2>`). Whitespace after the command is consumed only as
part of a following `<...>`/`[...]`, so a paragraph break after `\newpage` is
kept.
5. **Column/minipage tags** — strip `\begin{columns}`, `\column{...}`, the
   environment form `\begin{column}[opt]{...}` / `\end{column}`,
   `\begin{minipage}{...}`, `\end{minipage}` (keep content).
6. **Figure restructuring** — `_restructure_figures`:
   - First, `_move_captions_into_figures`: a caption directly after a
     captionless `\begin{figure}` moves into it, followed by its `\label{}` and
     any label already in the float (`\label` must follow `\caption`).
   - Caption ownership (`_parse_figure_caption`, for deck-written floats and
     bare graphics alike): `\captionof{figure}` → the figure; plain `\caption`
     with a (`\resizebox`-ed) tabular right after it → the table;
     `\captionof{table}` → the table if any tabular follows in the frame, else
     the figure (an image of a table).
   - Last, convert remaining `\captionof{type}{...}` → `\caption{...}` via
     balanced-brace matching (after the above, which needs the type).
   - Rebuilt floats (tables too) are preceded by a blank line, so
     `_join_paragraph_lines` cannot join text onto their `%TC` lines.
   - Skip `\includegraphics` already inside `\begin{figure}...\end{figure}`.
   - Group consecutive `\includegraphics` into one figure.
   - Look ahead for `\caption{...}` (balanced braces) and `\label{...}`;
     include both inside the figure environment.
   - Strip font size commands from caption text.
   - When `caption_tcignore` is set in `figure_opts` (AMS only, via
     `_AMS_FIGURE_OPTS`), wrap the emitted `\caption{...}` line in
     `%TC:ignore`/`%TC:endignore` so `texcount` excludes it — see the
     `%TC` markers subsection under §3.
   - Caption+label lookahead uses the shared `_parse_caption` helper
     (balanced braces; skips `\captionof`/`\captionsetup`; consumes an
     optional `[short]` argument and a following `\label{}`).
5b. **`\input`-ed tables** — `_restructure_input_tables` (runs after minipage
   stripping and before figures, while `\captionof` still carries its type):
   - `\captionof{table}{...}` with optional `\label{}`, adjacent (whitespace
     only, either order) to `\input{file}` or `\resizebox{w}{h}{\input{file}}`,
     becomes a `\begin{table}` float with the caption above and a bare
     `\input{file}`. The `\resizebox` is slide sizing and is dropped.
   - The `\input` is kept deliberately, so the manuscript follows the
     generated table file whichever document is master;
     `extract_main.py` freezes it at submission.
   - Not wrapped: `\input` with no adjacent table caption, `\input` next to
     `\captionof{figure}`, and plain `\caption{}` next to `\input` (no type,
     so it remains a loud `\caption outside float` error).
6b. **Table restructuring** — `_restructure_tables` (runs after figures):
   - First unwrap `\resizebox{w}{h}{\begin{tabular}...}` to the bare tabular
     (`_unwrap_tabular_resizebox`), outside existing table floats. Other
     `\resizebox` uses, e.g. around graphics, are untouched.
   - Wrap bare `tabular`/`tabular*`/`tabularx` blocks in a `\begin{table}`
     float (same `placement`/`centering`/`caption_tcignore` options as
     figures; `_find_env_end` handles same-name nesting).
   - Skip tabulars already inside `\begin{table}...\end{table}`.
   - Attach an adjacent `\caption{}` — immediately **before** the tabular
     (separated only by whitespace; found via `rfind` + `_parse_caption` +
     whitespace-only-gap check) or immediately **after** it — plus the
     caption's `\label{}`. The caption is emitted **above** the tabular
     (journal convention). Previously a slide's `\captionof{table}{...}`
     became a bare `\caption{}` outside any float — a LaTeX error.
7. **List flattening** — `_flatten_lists`: `\begin{enumerate|itemize}...\end{...}`
   → prose paragraph; each `\item` becomes a sentence ending with `.`. An
   item ending in display math (`\]`, `\end{equation*?}`, `\end{align*?}`,
   `\end{gather*?}`, `\end{multline*?}`, `$$`) is checked for terminal
   punctuation **before** that closer (`_item_needs_period`), skipping any
   trailing `\label{}`, `\tag{}`, `\nonumber`, `\notag`, not after —
   the sentence period conventionally sits inside the math (`\,.\]`), so a
   period is only appended when the equation itself doesn't already end
   in `.`/`!`/`?`/`:`.
   Only the outermost list is flattened. A list nested in an item
   (`enumerate`, `itemize` or `description`, any depth) is kept as a list:
   `_split_list_items` matches `\begin`/`\end` by depth, sets the nested list
   off by blank lines and removes blank lines inside it. No period is added
   after it, and the text that follows starts a new paragraph; the same holds
   when the item ends in a float, or when the list is wrapped in another
   environment or a brace group (`_LIST_END_RE`). A list that is never closed
   is left as is.
   Beamer-only syntax is stripped from every list first: the optional argument
   of `\begin{itemize|enumerate|description}` (so an `[(a)]` label style is
   lost) and `\item<...>` overlay specs.
8. **Block environments** — `\begin{block}{Title}` → `\textbf{Title}`.
9. **Center environment** — strip tags, keep content.
10. **Whitespace cleanup** — collapse 3+ blank lines to 2.

### 4.7 Balanced brace helper

`_extract_brace_group(text, start)` — walks character by character tracking
depth; returns `(content, end_index)`.  Used throughout for: frame title
extraction, `\captionof` conversion, caption lookahead, `\frametitle` extraction,
metadata extraction from preamble.

### 4.8 AGU-oriented front matter: Key points dropped, PLS → `%\statement`

Slides written for the dual AMS/AGU pipeline carry `\section*{Key points}`
and `\section*{Plain Language Summary}` sections, which have no AMS slot.
After abstract extraction:

1. `extract_key_points(events)` (shared, `beamer_common.py`) consumes the
   Key points section and its frames; the items are **discarded**.
2. `extract_plain_language_summary(events)` (shared) consumes the PLS
   section and its frames, returning the transformed text or `None`.
3. `_build_statement_block(pls_text)` emits a fully commented `%\statement`
   block after `\maketitle`, mirroring the optional significance-statement
   stub in the official `templateV6.1.tex` (all AMS journals except BAMS;
   max 120 words). The PLS text is included as commented lines when found —
   emitted commented-out rather than live because a PLS is typically longer
   than 120 words; the author trims, then uncomments. Placeholder line when
   no PLS is present.

### 4.9 Endmatter from sentinels (`_build_endmatter`)

The AMS converter reads the **same** `%% <LABEL>_BEGIN`/`_END` comment
sentinels as the AGU converter (`extract_sentinel_block`, shared in
`beamer_common.py`; canonical labels `DATA`/`COI`/`ACKS`, with the legacy
AGU-first spellings `AGU_OPENRESEARCH`/`AGU_COI`/`AGU_ACKS` accepted
indefinitely via `_SENTINEL_ALIASES`). Sentinel blocks are
extracted from the raw source before `preprocess_body` (which strips comment
lines) and their regions removed so the wrapped frames never enter the event
list. Frame wrappers are stripped (`strip_frame_wrappers`), `\fig{}` expanded,
and content transformed with `_AMS_FIGURE_OPTS`.

AMS mapping (vs. AGU's three `\section*{}` headers):

| Sentinel | AMS output |
|----------|-----------|
| `ACKS` | `\acknowledgments` paragraph |
| `COI` | appended to the acknowledgments paragraph (AMS has no COI section) |
| `DATA` | `\datastatement` — AMS's **required** data availability statement |

Missing sentinels fall back to stubs (`_ENDMATTER_STUBS`). The block is
emitted immediately before the bibliography in both postamble variants
(§4.5) — **not** `%TC:ignore`-wrapped (fixed 2026-09-15; see §3 and §7):
AMS's published word limit counts acknowledgments toward the total.

### 4.10 Appendix (`extract_appendix`, `_build_appendix_block`; added 2026-09-15)

Author marker (in the Beamer source): a `\section{...}` whose title begins
with "Appendix" (`is_appendix_section`, shared with AGU in
`beamer_common.py`), e.g. `\section{Appendix}` or
`\section{Appendix A: Derivation details}`. Anchored at the start of the
title — stricter than `is_si_section`'s unanchored search — so an ordinary
section like `\section{Notes on the appendix}` is not mistaken for the
marker.

`extract_appendix(events)` consumes that marker and every event up to the
SI section marker (or end of list) and splits the range into one or more
appendices:

- Each subsequent top-level `\section{...}` in the range opens a new
  appendix; its title is the section title with a leading
  `Appendix`/`Appendix A` prefix and separator stripped (`_appendix_title`)
  — empty after stripping (bare `\section{Appendix}`) means no title;
  **no placeholder stub** (fixed 2026-09-15 — see §4.10 and §7: an earlier
  version fell back to a literal "Appendix title here." stub, mirroring
  `_ENDMATTER_STUBS`, but unlike ACKS/DATA there's nothing required to fill
  in here).
- `\subsection{...}` events, `'frame'` events, and ordinary `'passthrough'`
  events (`\clearpage`, figure/table counter resets) accumulate into the
  current appendix unchanged.
- A bare `\bibliography{}`/`\bibliographystyle{}` passthrough inside the
  range is **not** treated as appendix content — decks commonly place these
  just before the SI section, which would otherwise land the canonical
  bibliography command inside the last appendix's own assembled body and
  duplicate it once the converter injects its own copy (real bug, found and
  fixed while adding this feature: `tests/test_input.tex`'s existing
  `check('bibliography', ..., n_bib == 1)` assertion catches a regression).

`_build_appendix_block(appendices)` builds the AMS output
(`ams/ametsocV6.1.cls:1146-1183`, `ams/AMS LaTeX Package V6.1/templateV6.1.tex:190-211`):
a single appendix is unlettered (bare `\appendix`, matching the template's
"if only one appendix, use `\appendix`"); two or more get
`\appendix[A]`, `\appendix[B]`, … `\appendixtitle{...}` is emitted only when
`_appendix_title` produced a non-empty title (**fixed 2026-09-15**: a bare
`\section{Appendix}` — no title beyond the marker itself — previously got a
literal `\appendixtitle{Appendix title here.}` stub rendered into the PDF;
the template's "Appendix title is necessary!" comment is authorial guidance,
not a class requirement — `\appendix` alone already typesets "APPENDIX"/
"APPENDIX A" — so there is nothing to placeholder-fill when the author gave
none). Each appendix's own content is `assemble_body(events,
figure_opts=_AMS_FIGURE_OPTS)` — same figure/caption handling as the main
body (captions get the normal per-caption `%TC:ignore`).

Injection point: between the endmatter and the bibliography, in both
postamble branches (§4.5, §4.9) — AMS template order is Acknowledgments →
Data statement → Appendix → References.

Compile-verified against the real class: bare `\appendix` and a lettered
`\appendix[A]` … `\appendix[B]` (no explicit `\end{appendix}`/`\endappendix`
between them) both compile clean with `pdflatex`+`bibtex`, despite the class
declaring `appendix` via `\newenvironment` and unconditionally loading the
unrelated third-party `appendix` package (which warns "No `\appendix`
command in this document class!" at package-load time — a pre-existing,
unconditional, harmless warning: the class's own later `\newenvironment`
definition supersedes the package's, regardless of whether `\appendix` is
ever invoked; confirmed present even in a real compiled log with no
appendix content, `examples/enso-global-temperature-slides-v5_manuscript.log:548`).

**Known limitation, recorded not fixed (§6):** appendix figure files from
`extract_main.py`/`make_single_figure.sh` are still named sequentially
(`figN.pdf`) in document order, not `figA1.pdf`-style; journals often want
the latter.

**Known limitation, recorded not fixed (§6, 2026-09-15, user-reported,
deferred by user's own choice):** a trailing `\label{}` on the appendix
marker section (or on a later `\section{}` that opens a subsequent
appendix), e.g. `\section{Appendix}\label{sec:appendix}`, is silently
dropped — `extract_appendix`/`_appendix_title` extract only the title text
from that event, discarding anything else in its content. `\ref{}` to such
a label resolves to `??`. Even if the label were preserved, AMS's
`\appendix`/`\appendix[A]` doesn't call `\refstepcounter` or touch
`\@currentlabel` (unlike AGU's `\section{}`, a real sectioning command), so
a naively-preserved label would silently resolve to whatever `\@currentlabel`
last held (the previous real `\section{}`) rather than to anything
appendix-related — worse than the current `??`. A correct fix would need to
manually set `\@currentlabel` (`\makeatletter\def\@currentlabel{Appendix
A}\makeatother`) before the label, which the AGU class does internally for
its own `\appendix` but AMS's does not. **Workaround available today:**
attach the label to a `\subsection{}` inside the appendix instead of the
marker section — `\subsection{}` events pass through verbatim (label
intact) and do correctly `\refstepcounter`, in both formats.

---

## 5. Constants & Scientific Rationale

| Name | Value | Why |
|------|-------|-----|
| Aff letter series | `'abcdefghijklmnopqrstuvwxyz'` | AMS convention for `\aff{}` labels |
| Caption lookahead | ~balanced | Use `_extract_brace_group` rather than fixed char window to handle arbitrary caption length |
| Frame title length limit | 300 chars, no `\n\n` | Distinguishes `{Title}` arg from frame body starting with `{` |
| Float placement (`_AMS_FIGURE_OPTS['placement']`, also the SI opts) | `''` (class default `tbp`) | AMS asks for each float as close as possible to its first citation, after a paragraph (ametsoc.org *Formatting and Manuscript Components*; `amsdocsV6.1.pdf`). `[h]` works against that: LaTeX demotes it to `[ht]`, a tall figure then fits neither, can't go to a float page, and holds every later float in the queue. Floats the converter passes through unchanged (hand-written `\begin{figure}[...]`) keep the author's option |

---

## 6. Edge Cases & Error Handling

| Situation | Handling |
|-----------|----------|
| `\captionof` with nested braces (`\ref{}`, `\textbf{}`, `\fontsize{}{}`) | Handled by `_convert_captionof` using `_extract_brace_group` |
| `\%` in source text | Comment regex uses `(?<!\\)%` so `\%` is preserved |
| Frame title containing `\ref{fig:xxx}` | Balanced brace extraction handles nested `{}` in titles |
| `\alert`/`\structure`/`\only`/`\textcolor`/`\framesubtitle` with nested braces in the argument | `_rewrite_command` brace-balanced matching (2026-10-19) |
| SI title-page affiliation with braces (`Universit{\'e}`) | `\aff{x}{...}` read with `_extract_brace_group` (2026-10-19) |
| Section/subsection title with nested braces (`\subsection{BSS$_\text{c}$}`) | Shared `_TITLE` pattern in `beamer_common.py` matches up to two nesting levels; all six section-title regexes use it (2026-10-15) |
| `[allowframebreaks]` option prefix | `extract_frames` strips the full `[opt]{title}` prefix using `raw = raw[leading_ws + end:]` |
| `\framebreak` (incl. `\framebreak<2>`) in a frame body, e.g. between `\item`s | Stripped in `transform_content` step 2, before `_flatten_lists`, so the neighboring items join with no stray period (2026-11-20; previously copied through — undefined in both journal classes) |
| Multiple `\includegraphics` side-by-side | Consecutive images (whitespace-separated) collected into one `\begin{figure}` |
| `\includegraphics` already in `\begin{figure}` | `_restructure_figures` detects existing figure env and passes it through unchanged |
| Captionless `\begin{figure}` followed by `\caption`/`\captionof` (+ `\label`), e.g. float in one minipage and `\captionof{figure}` in the next | `_move_captions_into_figures` moves the caption and label inside the float, unless the caption belongs to a table (§4.6 step 6), before `\end{figure}` (only whitespace and whole-line `%` comments may separate them; a float that already has a `\caption` is left alone). AMS `%TC:ignore`-wraps the moved caption like any other (2026-11-20; previously it landed after `\end{figure}`: `\caption outside float`) |
| `\bibliographystyle`/`\bibliography` inside a frame | Stripped by `transform_content`; postamble uses values extracted from raw source, so inside-frame location is harmless |
| `\bibliographystyle`/`\bibliography` outside a frame | Same: extracted from raw source, not from passthrough events |
| `\section{Supplemental}` (or `Supplement…`, `Supporting Information…`) present | Endmatter + bibliography injected before it as a passthrough event (`is_si_section` shared matcher); supplemental section marker stripped; `\clearpage`, `%% SI_BEGIN`, then a manual "Supplemental material for:" title page (`_build_si_titlepage`) separate references from SI content; postamble = `\end{document}` only |
| No endmatter sentinels in source (either spelling) | Endmatter emitted with stub placeholders (`_ENDMATTER_STUBS`) |
| No `%% EMAIL:` (or legacy `%% AGU_EMAIL:`) sentinel | `\correspondingauthor{}` uses `email@institution.edu` placeholder |
| No Key points / PLS sections | Key points: nothing to drop; `%\statement` block emitted with placeholder text |
| No `\bibliography{}` in source | `_extract_bib_file` returns `'references'`; `_extract_bib_style` returns `None` (style line omitted) |
| `\author` without `\inst{}` markers | All authors share affiliation `a` with the single `\institute{}` text (Beamer semantics: one institute applies to all authors) |
| No `\institute{}` in source (and no `\inst{}`) | All authors share one `Department, Institution, City, State` placeholder |
| No `\author{}` (or empty) | Placeholder author `First Last` (corresponding author `F. Last`), from `_parse_inst_blocks` (2026-10-19) |
| Bare `tabular` with `\captionof{table}{...}` before or after it | Wrapped in `\begin{table}` (no placement option) with caption (TC-ignored) above the tabular and `\label{}` attached (`_restructure_tables`) |
| `tabular` already inside `\begin{table}` | Passed through unchanged |
| `\input{file}` adjacent to `\captionof{table}{...}`, optionally inside `\resizebox` | Wrapped in `\begin{table}` (no placement option) with caption (TC-ignored) above and the bare `\input` kept (`_restructure_input_tables`); `extract_main.py` inlines it |
| `\section{Abstract}` | Consumed into `\abstract{}` preamble block; removed from body |
| `\section*{...}` | Captured as section event (same as `\section{...}`); appears in output as-is |
| `\subsection{...}` / `\subsection*{...}` outside a frame | Captured as a `section` event (same regex, `(?:sub)?section`); previously unmatched and silently dropped from output. Passes through verbatim — no promotion/demotion to `\section` |
| `\item` whose text ends in a display-math block that already ends in `\,.` (or other terminal punctuation) before `\]`/`\end{equation}`/`$$`, possibly followed by `\label{}`/`\tag{}`/`\nonumber`/`\notag` | No period appended after the closer — `_item_needs_period` checks punctuation before the closer, not the literal last character. Previously produced a doubled period (`\,.\n\].`) |
| `\section{Appendix...}` present (§4.10) | Consumed by `extract_appendix`; one appendix → unlettered `\appendix`, two+ → `\appendix[A]`, `\appendix[B]`, …, each with `\appendixtitle{}`, inserted between endmatter and the bibliography |
| Bare `\bibliography{}`/`\bibliographystyle{}` sitting between the appendix marker and the SI section | Left out of appendix content (`extract_appendix`'s `leftover` list), not swept into the last appendix's assembled body — see §4.10 |
| Appendix figure files from `extract_main.py`/`make_single_figure.sh` | Named sequentially (`figN.pdf`, document order), not `figA1.pdf`-style. Recorded limitation, not fixed — see §4.10 |
| AMS's published word limit (body, acknowledgments, appendixes counted; title page, abstract, references, captions, tables, figures excluded) | The endmatter block is no longer `%TC:ignore`-wrapped (fixed 2026-09-15, previously under-counted); appendix content is never wrapped either — see §3 |
| `\label{}` on the appendix marker section (or a later `\section{}` opening a subsequent appendix) | Silently dropped; `\ref{}` to it resolves to `??`. Recorded limitation, not fixed, deferred by user's own choice 2026-09-15 — see §4.10. Workaround: attach the label to a `\subsection{}` inside the appendix instead |
| Table `\input` forms not wrapped | **Open item (found 2026-11-08, GitHub issue #1).** Plain `\caption{}` next to `\input` carries no type and still gives `\caption outside float`; `\scalebox`/`adjustbox` around a table survive into the manuscript. Issue closed 2026-11-08 after the reporting deck compiled clean in AGU. Decisions to make: treat plain `\caption` + `\input` as a table, or keep requiring `\captionof{table}`; strip the other sizing wrappers or leave them |
| Data availability statement in the word count | **Open item (found 2026-11-02).** The 2026-09-15 fix counts the `\datastatement` text "by conservative reading" because the search-sourced exclusion list didn't name it. The ametsoc.org *Formatting and Manuscript Components* page (user-pasted 2026-11-02) explicitly excludes the "data availability statement" from the 7500-word limit, so the count is now an over-count by that statement's length. Decision to make: TC-ignore the data statement only (acknowledgments stay counted), or leave the conservative over-count |
| `\item` text ending in terminal punctuation inside a macro argument, e.g. `\item \TODO{Something else?}` | **Open item (found 2026-11-14).** Shared `_flatten_lists` appends a period after the closing brace, giving `\TODO{Something else?}.` → "?." (also `...cite.}.` in `neuralGCM-TC/slides-clim-v1`). (The float case, `\end{table}.`, was fixed 2026-12-25.) The 2026-08-08 doubled-period check only looks before display-math closers, not past a `}`. Decision to make: look through trailing `}` to the last character of the argument (risks missing a needed period after e.g. `\emph{word}`) or only for a known list of sentence-wrapping macros (`\TODO`, `\emph`, `\textbf`, …) |
| Tabular inside display math (`$$ \begin{tabular}...\end{tabular} $$`) | **Open item (found 2026-12-25).** `_restructure_tables` wraps it in a `table` float inside the math, which cannot compile (`wnp-trends-enso/slides-intensity-v3`, both formats). Decision to make: leave a tabular inside display math unwrapped, or drop the `$$` and keep the float |
| Font-size strip glues a preceding command to the next word | **Open item (found 2026-11-20).** `\raggedright\fontsize{7pt}{9pt}\selectfont` + newline + `Black: ...` (`neuralGCM-TC/slides-paper-outline-v6` line 1007) becomes `\raggedrightBlack` — `_strip_font_size_cmds` removes the font commands and the following whitespace, so `\raggedright` is no longer recognized by step 2 and the result is an undefined control sequence (1 error, both formats). Decision to make: have `_strip_font_size_cmds` leave a space when the text before it ends in a control word, or strip `\raggedright` etc. before the font-size pass |
| Stale `examples/enso-global-temperature-slides-v5_manuscript.tex` | **Open item (found 2026-11-15).** The committed AMS example output predates the 2026-07-02 `%TC` markers (0 markers; `texcount -sum` 3393 vs 2614 from a fresh conversion). Decision to make: regenerate the committed example outputs (AMS and AGU) to current converter behavior, or stop committing generated outputs |
| Multi-affiliation `\inst{1,2}` (also `\inst{1, 2}`, `\inst{1}\inst{2}`) | `\aff{a,b}` in the byline and SI title page, the AMS template's own form (2026-12-28) |
| `\inst{N}` with no matching entry in `\institute{}` | **Open item (noted 2026-12-28).** Gets the placeholder affiliation text with no warning, in both formats. Decision to make: print a warning naming the missing number, or leave the placeholder to be noticed in the PDF |
| AMS template V6.2 (dated 1 September 2026; package in `~/tex/mine/AMS LaTeX Package 6.2/`) | **Open item / TODO (found 2026-11-05, user chose to defer).** The converter still targets V6.1. Switching means: `\documentclass{ametsocV6.2}` + copying `ametsocV6.2.cls` into `ams/`; `\datastatement` → `\availstatement` (heading becomes "Availability statement."; V6.2 keeps `\datastatement` as an alias that prints the new heading); the commented `%\statement` block → `%\sigstatement` (`\statement` kept as an alias); update the hard-coded `ametsocV6.1` references in comments, tests, README. Class diff is 40 lines with no layout/font/spacing change; `ametsocV6.bst` is byte-identical; `\capsule` removed (unused here). V6.2 README's claim of a new `\clearpage` before references is in `templateV6.2.tex`, not the class, and the converter already emits one. `extract_main.py`'s `ametsoc` prefix match picks xelatex for V6.2 unchanged |

---

## 7. Synchronization Log

| Date | Change | Spec updated |
|------|--------|-------------|
| 2026-04-10 | Initial implementation: frame parser, list flattening, figure restructuring, AMS preamble skeleton | Yes |
| 2026-04-10 | Fixed `\%` stripping (negative lookbehind in comment regex) | Yes |
| 2026-04-10 | Removed `\usepackage{ametsoc}` and `\journal{}` from preamble (conflict/undefined in standalone cls) | Yes |
| 2026-04-10 | Added `_strip_font_size_cmds`; strips `\tiny`, `\scriptsize`, `\fontsize{}{}\selectfont` etc. | Yes |
| 2026-04-10 | Replaced `\captionof` regex with balanced-brace conversion (`_convert_captionof`) | Yes |
| 2026-04-10 | Replaced frame title extraction with balanced-brace matching | Yes |
| 2026-04-10 | Fixed double-wrapping: `_restructure_figures` skips existing `\begin{figure}` environments | Yes |
| 2026-04-10 | Group consecutive `\includegraphics` into single figure; capture `\label` after `\caption` | Yes |
| 2026-04-10 | Fixed `[allowframebreaks]` leaking: strip full `[opt]{title}` prefix in `extract_frames` | Yes |
| 2026-04-10 | Switched to section+frame event model; beamer `\section{}` → manuscript `\section{}`; frame titles dropped | Yes |
| 2026-04-10 | Extracted `\title`, `\author`, `\institute` from beamer preamble for AMS metadata | Yes |
| 2026-04-10 | `\section{Abstract}` frame content → `\abstract{}`; section removed from body | Yes |
| 2026-04-10 | `\authors{}` format: inline `\aff{}`, `\correspondingauthor{}`, `\affiliation{\aff{a}{...}\\...}` | Yes |
| 2026-04-10 | `\renewcommand\thefigure` and `\setcounter{figure}` preserved as passthrough events | Yes |
| 2026-04-16 | Shared: `\fig{path}` expanded to `\includegraphics{path}` in `preprocess_body` (beamer_common) | Yes |
| 2026-04-16 | Shared: `\bibliographystyle`/`\bibliography` stripped from frame content in `transform_content` | Yes |
| 2026-04-16 | Shared: `\thetable`/`\setcounter{table}` added to passthrough and preprocess preserve patterns | Yes |
| 2026-04-16 | Shared: `\clearpage` added to passthrough pattern | Yes |
| 2026-04-16 | Shared: `\label{}` immediately after `\section{}` now passed through | Yes |
| 2026-04-16 | Shared: `\section*{...}` now captured as section events (fixes over-consumption in `extract_abstract`) | Yes |
| 2026-04-26 | Shared: `extract_passthrough_packages` now passes through `\usepackage{bm}` in addition to `amsmath`/`amssymb` | Yes |
| 2026-05-07 | Shared: `_parse_inst_blocks` extracted to `beamer_common.py`; `_parse_authors_affiliations` now calls it | Yes |
| 2026-05-07 | Shared: `_extract_bib_file` and `_extract_bib_style` added to `beamer_common.py` | Yes |
| 2026-05-07 | Script renamed `beamer_to_manuscript.py` → `beamer_to_ams.py`; unified CLI `convert.py` added | Yes |
| 2026-05-07 | Shared: compiled module-level regex patterns for `_strip_font_size_cmds` and `preprocess_body`; `inc_re` extended to capture filename (group 2); double `frame_pat` scan in `build_event_list` eliminated; O(n²) `re.findall` in `_wrap_equations_linenomath` replaced with running depth counter | Yes |
| 2026-05-12 | Bibliography injection made robust to inside-frame location: `_extract_bib_file`/`_extract_bib_style` scan raw source; `_build_postamble` injects explicitly; `keep_bibliographystyle=False` (was `True`) | Yes |
| 2026-05-15 | Supplemental reorder: when `\section{Supplement*}` detected, bib commands + `\clearpage` injected before it; section marker stripped; postamble reduced to `\end{document}`. Mirrors AGU reorder logic. | Yes |
| 2026-06-12 | Appended `%% SI_BEGIN` sentinel after `\clearpage` in the injected bib block, marking the SI boundary for `extract_main.py` | Yes |
| 2026-06-24 | Shared: `extract_passthrough_packages` broadened from math-only to a curated allowlist (adds booktabs, multirow, array, tabularx, makecell, threeparttable, dcolumn, longtable, mathtools) | Yes |
| 2026-07-02 | Shared: fixed `_parse_inst_blocks` author-list split — old `\s+and\s+` regex never matched the Beamer `\and` command and mis-split comma/English-list authors, silently dropping middle co-authors; replaced with `_AUTHOR_SEP_RE` (matches `\and` or comma/"and" list) | Yes |
| 2026-07-03 | Shared: section-event regex extended from `\section` to `\(?:sub\)?section` in `build_event_list` and `extract_abstract`'s title match; `\subsection{...}`/`\subsection*{...}` outside a frame is now captured as a `section` event and passed through verbatim (previously matched no event type and was silently dropped) | Yes |
| 2026-07-02 | `_parse_authors_affiliations` (AMS): `\authors{}` join changed from `and`-between-every-author to the AMS template byline convention — comma after each name except the last, `and` before the last author only | Yes |
| 2026-07-02 | Added `%TC:ignore`/`%TC:endignore` markers for AMS's word-limit rule: front matter (title/authors/affiliation/abstract), every caption (new `caption_tcignore` option on `_restructure_figures`/`figure_opts`, off by default so AGU is unaffected), and the SI region (opens after `%% SI_BEGIN`, closes before `\end{document}`) | Yes |
| 2026-07-04 | Endmatter added (template-parity audit): AMS converter now reads the same `%% AGU_*` sentinels as AGU — `OPENRESEARCH` → `\datastatement` (required by AMS), `ACKS` → `\acknowledgments`, `COI` folded into acknowledgments; `%TC:ignore`-wrapped, before the bibliography; stubs when absent. Previously sentinel frames leaked into the body as bare unlabeled paragraphs | Yes |
| 2026-07-04 | Key points consumed and dropped; Plain Language Summary consumed and emitted as commented `%\statement` block after `\maketitle` (templateV6.1.tex's optional significance statement). Previously both leaked into the body as `\section*{}` sections | Yes |
| 2026-07-04 | `%% AGU_EMAIL:` sentinel now honored (shared `extract_email` in `beamer_common.py`); previously AMS always emitted the placeholder | Yes |
| 2026-07-04 | Shared: SI section matching unified as `is_si_section` in `beamer_common.py` (`supplement` \| `supporting information`, case-insensitive); AMS previously matched `supplement`, AGU `supplemental` — a `\section{Supplement}` deck reordered in AMS but not AGU | Yes |
| 2026-07-04 | Shared: `extract_sentinel_block`, `strip_frame_wrappers`, `extract_email`, `extract_key_points`, `extract_plain_language_summary` moved from `beamer_to_agu.py` to `beamer_common.py` (KP extractor now returns `[]` and PLS extractor `None` when absent; AGU applies its own defaults) | Yes |
| 2026-07-04 | Shared: sentinel names made generic — canonical `DATA`/`COI`/`ACKS` and `%% EMAIL:` with legacy `AGU_OPENRESEARCH`/`AGU_COI`/`AGU_ACKS`/`%% AGU_EMAIL:` accepted indefinitely (`_SENTINEL_ALIASES` in `beamer_common.py`); internal label `OPENRESEARCH` renamed `DATA`. Output byte-identical for legacy decks (verified against pre-change code) | Yes |
| 2026-07-07 | Shared: `_restructure_tables` added (pipeline-gap audit) — bare `tabular`/`tabular*`/`tabularx` wrapped in a `\begin{table}` float with adjacent caption (before or after the tabular) and label attached, caption emitted above; previously `\captionof{table}` became a bare `\caption{}` outside any float (LaTeX error). Caption+label lookahead factored into shared `_parse_caption` (also used by `_restructure_figures`; figure output byte-identical). AMS TC-ignores table captions like figure captions | Yes |
| 2026-07-07 | Shared: no-`\inst{}` fallback fixed — all authors now share the single `\institute{}` text (affiliation `a`) instead of the real institute being silently replaced by per-author placeholders; placeholder only when `\institute{}` is absent too. Output byte-identical for `\inst{}`-marked decks (verified on both example decks) | Yes |
| 2026-07-08 | `convert()` now splits the event list at the `%% SI_BEGIN` marker and assembles the SI portion with `caption_tcignore=False`; previously SI figures/tables got the same per-caption `%TC:ignore`/`%TC:endignore` wrapping as main-body ones, which desynced texcount's ignore toggle from the outer SI ignore block and produced a bogus `\begin{document}`/`\end{figure}` environment-mismatch error plus a stray trailing `%TC:endignore` (real-world repro: `hdd-slides-v5.tex`, 22 figures + SI). Verified with a toggle/environment-stack simulation and a clean `texcount` run, both on the full manuscript and after `extract_main.py --no-si` | Yes |
| 2026-07-13 | Added `_build_si_titlepage`: a manual "Supplemental material for:" title page (title/authors/affiliations/corresponding author, styled after `\@maketitle`) now emitted after `%% SI_BEGIN`/`%TC:ignore`, before the first SI figure — previously the SI began right after the bibliography with zero visual indication of the transition. `\maketitle` cannot be called twice (self-destructs in `ametsocV6.1.cls`), so the block is hand-built rather than reusing it. Appendices remain out of scope (author-driven `\appendix`, not this converter). Verified: compiled clean with `pdflatex`+`bibtex` against the real AMS class (screenshot-matched to a published example), `texcount` balance clean, `extract_main.py` correctly strips the whole title page for a main-only submission and re-closes the orphaned `%TC:ignore` | Yes |
| 2026-07-13 | Added `_extract_journal_name` + `--journal` CLI flag, mirroring AGU's `%\journalname{}`/`--journal` mechanism for coherence between the two converters. Initial implementation made `\journal{}` live (uncommented) when a key was supplied — caught by a real `pdflatex` compile against `ams/ametsocV6.1.cls` before commit: `\journal{}` is undefined in that standalone class (zero definitions found), raising "Undefined control sequence" and leaking the key text into the typeset body. Fixed to keep the directive always commented (`% \journal{<key>}`). **Reverted later same day** (see next row) once the underlying premise turned out to be false. | Yes, then reverted |
| 2026-07-13 | Reverted the above: removed `_extract_journal_name`, the `journal` param/CLI flag, and the commented `\journal{}` placeholder entirely (also reverted the `--journal` threading briefly added to `convert.py`'s `ams` branch, and the sentinel line added to `examples/starter-slides.tex`). Root cause, found while investigating why `--journal` had no visible effect: `\journal{}` isn't merely undefined in *this* standalone class — AMS deleted the per-journal-name macro from `ametsoc.cls` entirely in package v5.0 (2020; `ams/AMS LaTeX Package V6.1/README.txt`: "Removed option to select journal name for two-column"), and an even older per-journal command (`\bams` et al., pre-2014) is also long gone. Neither the current `.cls` nor `templateV6.1.tex` has any journal-selection command to eventually target, commented or otherwise — unlike AGU's `\journalname{}`, which is real and live. A commented placeholder with nothing to uncomment into was judged not worth keeping; user confirmed via explicit choice ("Remove entirely") over keeping it as an inert placeholder or a plain non-macro comment. | Yes |
| 2026-08-08 | Shared: `_flatten_lists` doubled the sentence period when an `\item` ended in display math that already closed with `\,.` before `\]` (e.g. a hypothesis equation) — the old check only looked at the item's literal last character (`\]`), which is never terminal punctuation, so it always appended a stray `.` after the closer. Added `_item_needs_period` (with `_DISPLAY_MATH_CLOSE_RE` matching `\]`, `\end{equation*?}`, `\end{align*?}`, `\end{gather*?}`, `\end{multline*?}`, `$$`) to check punctuation before the closer instead. Verified against the reported repro and against non-math/no-trailing-period cases (behavior unchanged there) | Yes |
| 2026-08-20 | `_build_preamble` now emits `\usepackage[T1]{fontenc}` as the first line after `\documentclass`. Root cause: `ametsocV6.1.cls` loads `mathptmx`/`newtxtext` (Times-like PostScript fonts) but never loads `fontenc` itself; under the default OT1 encoding, non-ASCII text-mode commands like `\l` have no OT1-encoded glyph in the newtx font and silently fall back to a mismatched Computer Modern substitute mid-word, breaking spacing (e.g. a `P{\l}otka` author surname rendered as two words, "P lotka", instead of "Płotka"). Reproduced and confirmed by compiling a minimal manuscript against the real `ametsocV6.1.cls` + `ametsocV6.bst` with and without T1 (log showed `Font shape 'OT1/ntxtlf/m/n' will be [substituted]`); fix verified to correct the rendering. AGU's `agujournal2019.cls` was checked and does not load Times fonts by default (newtxtext commented out there), so `beamer_to_agu.py` was left unchanged. | Yes |
| 2026-08-22 | Shared: `_restructure_figures`' pass-through branch for a pre-existing `\begin{figure}...\end{figure}` block called `re.search(r'\\end\{figure\}', text, fig_begin)` — the third positional arg to `re.search` is `flags`, not a start position (only a compiled pattern's `.search(string, pos)` takes one), so `fig_begin` (a large int match offset) was being interpreted as a flags bitmask. For most offsets this was silently harmless, but when its bits happened to collide with `re.LOCALE`, Python raises `ValueError: cannot use LOCALE flag with a str pattern`. Real-world repro: `enso-global-temperature-slides-v7.tex`, which has a hand-written `\begin{figure}` block (the composite-maps frame) at an offset that triggered the collision; the otherwise-identical v6 deck didn't hit a bad offset. Fixed by compiling `fig_end_re = re.compile(r'\\end\{figure\}')` once and calling `fig_end_re.search(text, fig_begin)`. Output byte-identical for both example decks and for a full v6/v7 conversion; `tests/run_tests.py` passes. **Regression test added same day** (`check_restructure_figures_passthrough_unit`, a `code-review high` finding — the original fix shipped with no coverage of the exact crashing branch): a fixture with `\begin{figure}` at offset 4 (`re.LOCALE`'s bit set), confirmed to raise the original `ValueError` when run against the pre-fix code, asserts the pass-through block is unchanged and a following bare `\includegraphics` is still wrapped | Yes |
| 2026-08-22 | Fixed duplicate `\bibliography{}` when the source places it outside a frame: `build_event_list` already captures it as a `passthrough` event, and the converter separately injects an explicit copy before/after the SI boundary — previously the passthrough-filter (dropping the parsed copy) ran only inside the `if supp_idx is not None:` branch, so a no-SI manuscript with an outside-frame `\bibliography{}` got two copies and bibtex aborted on the repeated `\bibdata` entry (ultrareview finding, ~5-10 min cloud review of commit b3863d0). Hoisted the filter above the branch so it always runs. Same-day fix applied to `beamer_to_agu.py` (see its sync log). **Regression test added same day**: `check_manuscript` now asserts exactly one `\bibliography{refs}` in `tests/test_input.tex`'s output (already places the bibliography outside a frame — the SI-present branch, already covered by the pre-existing filter); `check_no_si_paths` extended with a `\bibliography{}` in `_NO_SI_DECK` and a `beamer_to_ams.py` no-SI conversion pass asserting the count — confirmed to fail (count=2) against the pre-fix code | Yes |
| 2026-09-15 | Added appendix support (§4.10): shared `is_appendix_section`/`_appendix_title`/`extract_appendix` in `beamer_common.py`, `_build_appendix_block` here — reverses the 2026-07-13 scoping decision that appendices were author-driven and out of scope. Compile-verified against the real `ametsocV6.1.cls`+`ametsocV6.bst` (bare `\appendix` and a two-appendix `\appendix[A]`…`\appendix[B]` sequence both compile clean, `pdflatex`×3+`bibtex`) and `texcount`-verified (appendix prose counted, appendix captions not, no ignore-toggle errors — see §3). While building this, found and fixed a real bug via a real-world-shaped test fixture: a bare `\bibliography{}` sitting between the appendix content and the SI section (a common deck layout) was getting swept into the last appendix's own body by a naive "everything to the SI boundary belongs to the appendix" walk, duplicating the converter's injected bibliography — caught by the pre-existing `check_manuscript` bibliography-count assertion once an appendix section was added to `tests/test_input.tex`. Fixed by excluding bare `\bibliography{}`/`\bibliographystyle{}` passthrough events from appendix consumption in `extract_appendix`. **Regression tests added same day**: appendix section (2 appendices, 1 figure, 1 subsection) added to `tests/test_input.tex` with ordering/content assertions in `check_manuscript`; new `check_appendix_paths` (single unlettered appendix, no-SI branch, `extract_main.py --no-si` retention) registered in `unit_sections`; appendix block added to `tests/test_main_si.tex`/`.aux` (`A1` ref) with retention/non-SI-classification assertions in `check_extract_main`. Output diffed against the pre-change converter on both example decks: AGU byte-identical, AMS differs by exactly the two lines removed in the next row | Yes |
| 2026-09-15 | Fixed AMS word-count under-count: `_build_endmatter` (acknowledgments + data statement) was wrapped in `%TC:ignore`/`%TC:endignore`, and its docstring claimed AMS's word limit "excludes acknowledgments and the data availability statement." Confirmed via two independent web searches of AMS author guidance that this is backwards — the published 7500-word limit **counts** body text, acknowledgments, and appendixes, excluding only the title page, abstract, references, captions, tables, and figures (`ametsoc.org` returns 403 to direct fetches, so this is search-sourced). Removed the outer ignore pair; the data statement is counted too, by conservative reading (not named on either side of the exclusion list; over-counting costs a trim, not a bounced submission). This also removes a latent instance of the 2026-07-08 toggle-desync bug class: a captioned figure inside an `ACKS`/`DATA` sentinel frame was emitting a per-caption `%TC:ignore` nested inside this now-removed outer one. Verified on the real `enso-global-temperature-slides-v5.tex` example deck: `texcount -sum` rose from 2587 to 2614 words (the acknowledgments text), zero errors. **Regression test added same day**: `check_manuscript` asserts `%TC:ignore` no longer immediately precedes `\acknowledgments` | Yes |
| 2026-09-15 | Fixed appendix-title placeholder leaking into real PDF output (user-reported same day, on a compiled AMS manuscript screenshot): a bare `\section{Appendix}` with no title text beyond the marker itself was falling back to a literal `\appendixtitle{Appendix title here.}` stub — visibly wrong in the compiled output, unlike the ACKS/DATA sentinel stubs it was modeled on (which fill a field AMS actually requires; an appendix title is not required — `\appendix` alone already typesets "APPENDIX"/"APPENDIX A", and the template's "Appendix title is necessary!" comment is authorial guidance, not enforced by the class). Fixed by emitting `\appendixtitle{...}` only when `_appendix_title` returned a non-empty string. **Regression test added same day**: `check_appendix_paths` (already using a bare `\section{Appendix}` fixture) now asserts no `\appendixtitle` and no "Appendix title here" text in AMS output | Yes |
| 2026-09-15 | User asked whether `\label{}` on the appendix marker (e.g. `\section{Appendix}\label{sec:appendix}`) resolves via `\ref{}`. Investigated and confirmed no code change was needed to answer it, but found and documented a real limitation rather than just answering in the abstract: the label is silently dropped (`_appendix_title` extracts only the title, discards the rest of the marker event's content), and even if preserved, AMS's `\appendix` doesn't call `\refstepcounter`/set `\@currentlabel` the way AGU's `\section{}` does, so a naive fix would silently resolve to the wrong section number rather than erroring loudly. **User explicitly deferred the fix** ("Let's leave this for now") — recorded as a known limitation with a working workaround (label a `\subsection{}` inside the appendix instead) rather than fixed | Yes |
| 2026-10-15 | Fixed section titles truncated at the first `}` (user-reported: `neuralGCM-TC/slides-paper-outline-v5.tex` → `\subsection{BSS$_\text{c}` in output, pdflatex fatal "File ended while scanning use of `\@xdblarg`"). All six section-title regexes in `beamer_common.py` (`build_event_list`, `extract_abstract`, `is_appendix_section`/`_appendix_title`, and the two SI/appendix walks) used `\{([^}]*)\}`; replaced with a shared brace-balanced `_TITLE` pattern (two nesting levels). Shared code, so AGU had the same bug. **Regression test added same day**: `\subsection{BSS$_\text{c}$ by lead}` in `tests/test_input.tex` Results, asserted intact in both `check_agu` and `check_manuscript` — confirmed to fail against the pre-fix code | Yes |
| 2026-10-19 | Brace-nesting audit of every `[^}]*` regex (follow-up to the 2026-10-15 section-title fix); fixed four more cases, all shared code except the SI affiliation. (1) `\framesubtitle{$x_{\text{a}}$}` was cut at the first `}`, leaving `}$}` in the body → "Too many }'s". (2) `\alert`/`\structure`/`\only`/`\visible`/`\uncover`/`\onslide`/`\temporal`/`\textcolor` with nested-brace arguments weren't unwrapped (`[^{}]*` didn't match) and reached the article class undefined — closes the 2026-07-07 known gap. (3) `\setlength{a}{b}`/`\addtolength` lost only their first argument (stray `{1em}` printed); `\vspace*` left `*{..}`. (4) `_build_si_titlepage` re-parsed `\aff{a}{...}` with `[^}]+`, truncating `Universit{\'e}`. Fix: new `_rewrite_command` helper (§4.6) for (1)–(3); `_extract_brace_group` for (4) and it now skips escaped `\{`/`\}`. Audited and left alone: block titles (regex cut but replacement re-closes the brace, output correct), `_BEAMER_SETUP_RE` (outside-frame text never reaches output), path/key/label patterns. Verified: two audit decks compile clean in both classes (failed before); 13 real decks × 2 formats byte-identical old vs new (that diff caught and fixed a first-draft bug where the helper swallowed the blank line after `\newpage`, merging paragraphs). **Regression tests added same day**: nested-markup frame and accented institute in `tests/test_input.tex`, checked in `check_agu` and `check_manuscript`, plus SI title-page affiliation check — all confirmed to fail on pre-fix code | Yes |
| 2026-10-19 | Shared: `_parse_inst_blocks` returns a `First Last` placeholder author when the deck has no (or an empty) `\author{}`. AMS previously emitted an empty `\authors{}` with no corresponding author; AGU crashed (`IndexError` in `_parse_authors_affiliations_agu`) — see its sync log. Verified: 16 real decks × 2 formats old vs new — only the 4 author-less inputs changed (the `\authors{}` line), all others byte-identical; a minimal no-author deck compiles clean in both classes. **Regression test added same day**: no-author case in `check_noinst_fallback_unit` — confirmed to fail on pre-fix code | Yes |
| 2026-11-02 | Generated AMS figure/table floats no longer get `[h]`: `_AMS_FIGURE_OPTS` and the SI `figure_opts` set `placement=''` (previously defaulted to `'h'` from `transform_content`). User-reported: in `neuralGCM-TC/slides-clim-v1.tex` a full-width `\captionof` figure (Fig. 7, first cited p. 14) came out `[h]` → demoted to `[ht]`, fit neither, and held Figs. 8–14 until p. 24–28. After the fix, a scratch reconvert + compile puts Fig. 7 on p. 15 and Fig. 14 on p. 21, no undefined references. Matches AGU, which already used `placement=''`. Tests: `check_manuscript` table-wrapper regex no longer expects `[h]`; new check that no AMS `figure`/`table` float carries `[h]`. Same session found the data-statement word-count open item (§6) | Yes |
| 2026-11-07 | Shared (`beamer_common.transform_content`): also strip the `column` *environment* form (`\begin{column}[opt]{width}` … `\end{column}`); only the `\column{width}` command form was stripped, so a deck using the environment (neuralGCM-wx-regimes `grl/tex/grl_slides.tex`, 22 frames) produced 89 compile errors (`Environment column undefined`). Test deck gained an environment-form block; `check_agu`/`check_manuscript` assert the tags are gone and the content kept (both checks fail without the fix). | Yes |
| 2026-11-08 | Shared, GitHub issue #1: `\captionof{table}` + `\input{file}` produced a loose `\caption` (`\caption outside float`, 3 of 3 tables in the reporting deck) because `_restructure_tables` only recognizes a literal `tabular`. New `_restructure_input_tables` (§4.6 step 5b) keeps the `\input` in the float so the manuscript cannot drift from the generated table; `extract_main.py` inlines it at submission. `_restructure_tables` also unwraps `\resizebox` around an inline tabular, where the float had been built inside the box and the caption left outside. `_emit_table_float` factored out. Tests: `check_input_tables_unit`. Verified on a scratch deck in AGU and AMS: 0 LaTeX errors, and editing the table file changes the PDF without reconverting | Yes |
| 2026-11-14 | Shared (`beamer_common.py`): new `extract_passthrough_macros` + `passthrough_preamble_block` copy user `\newcommand`/`\providecommand`/`\DeclareMathOperator` definitions from the deck preamble into the manuscript preamble (previously all were dropped, so a body `\TODO{}` was an undefined control sequence — 3 errors in `neuralGCM-TC/slides-clim-v1_manuscript.log`). Skips commented, `\fig`, Beamer-only (`\startappendix`), and all `\renewcommand` (deliberate; real decks only use it for `\thesection`). `{%` bodies kept verbatim — a first draft that stripped comments before extracting lost the `%` and added a leading space. Tests: new `check_user_macros` (both converters; fixture macros in `tests/test_input.tex`), "Beamer markup unwrapped" check narrowed to the body since the carried `\TODO` definition contains `\textcolor`; 16 checks fail on the pre-change code. `slides-clim-v1` compiles with 0 errors against real `ametsocV6.1.cls` and `agujournal2019.cls`; all 24 real-deck conversions (12 decks × 2) still succeed | Yes |
| 2026-11-15 | AMS abstract word count reported separately (user request): abstract moved out of the front-matter `%TC:ignore` block (now two blocks: title/authors/affiliation, and `\maketitle`); preamble `%TC:macro \abstract [other]` routes it to texcount's "words outside text" counter. Count with `texcount -sum=1,1,0,0,0,1,1` (user alias `tc`): Sum = body, outside text = abstract; plain `-sum` now includes the abstract. Verified on `enso-global-temperature-slides-v5.tex`: weighted Sum 2614 (unchanged), abstract 103. **Regression tests added**: directive present; `\abstract{}` sits between `%TC:endignore` and the `\maketitle` ignore pair | Yes |
| 2026-11-15 | Captions of verbatim-passthrough floats now `%TC:ignore`-wrapped (`_tcignore_all_captions`, main body only, toggle-state aware, skips commented lines). Found when the abstract-count change put 512 passthrough-caption words in the "outside text" counter on `neuralGCM-TC/slides-clim-v1`; after the fix that counter = abstract (242) and the weighted Sum fell 6901 → 6888 (13 caption inline-math items no longer counted as body). PDF unchanged. **Regression tests added**: prebuilt main-text and SI floats in `tests/test_input.tex` (main caption wrapped, SI caption not), and a texcount invariant (all outside-text words in the `_top_` subcount, zero errors); confirmed to fail on the pre-fix code | Yes |
| 2026-11-20 | Shared (`beamer_common.py`): `passthrough_preamble_block` adds each `default_packages` entry the deck does not load itself, after the deck's lines; previously the default was used only when the deck loaded no allowlisted package, so a deck loading e.g. only `booktabs` got no `amsmath`. AGU now passes the same `amsmath,amssymb` default — see `beamer_to_agu_spec.md` changelog (2026-11-20) | Yes |
| 2026-11-20 | Shared (`beamer_common.py`): `\framebreak` (Beamer page break in an `[allowframebreaks]` frame, also `\framebreak<n>`) is now stripped in `transform_content` step 2 with `\pause` etc. Before, it was copied through verbatim — undefined in both journal classes — and, between two `\item`s, the list flattener glued it to the next item with a period (`\framebreak. \textbf{Connection to the composites.}` in `neuralGCM-TC/slides-pred-v1`; user question). **Regression test added same day**: fixture `tests/test_input.tex` Motivation frame now `[allowframebreaks]` with `\framebreak` and `\framebreak<2>` between items; `check_agu`/`check_manuscript` assert no `\framebreak` in the body and that the items join as `removed. Overlay-only ... stripped. Structural markup`; 4 checks fail on the pre-fix code. Real decks: all 7 decks using `\framebreak` converted in both formats — none left in the output, no framebreak errors (AGU e.g. `slides-mjo-v2` 7 → 4, `slides-paper-outline-v6` 3 → 1). Remaining errors there logged as two open items (loose `\caption` beside a figure float; `\raggedright\fontsize...` → `\raggedrightBlack`) | Yes |
| 2026-11-20 | Shared (`beamer_common.py`): `_restructure_figures` now moves a `\caption` (+ `\label`) that directly follows a captionless pass-through `\begin{figure}` into the float. Decks put the float in one minipage and `\captionof{figure}` in the next; once minipage tags were stripped, the caption sat after `\end{figure}` (`\caption outside float`, open item logged earlier the same day). New helpers `_HAS_CAPTION_RE`, `_GAP_RE`, `_caption_lines` (the last shared with the bare-graphics branch). **Regression test added same day**: fixture *Side Caption* frame in `tests/test_input.tex`; `check_agu`/`check_manuscript` assert the caption is not loose and sits inside the float before `\label{fig:side}` + `\end{figure}`; 4 checks fail on the pre-fix code. Real decks: 40 decks × 2 formats converted before/after — only the 4 affected decks change (`neuralGCM-TC/slides-mjo`, `-mjo-v2`, `-pred-v1`, `-pred-v3`), each now 0 compile errors in both formats (was 2–4) | Yes |
| 2026-11-29 | Shared (`beamer_common.py`): `_item_needs_period` now skips trailing `\label{}`, `\tag{}`, `\nonumber`, `\notag` (`_TRAILING_EQ_NUMBERING_RE`) before checking for punctuation ahead of a display-math closer. An `\item` ending in `... .\label{eq:oer} \end{equation}` got a stray `.` after `\end{equation}` (`neuralGCM-TC/slides-clim-v3`, eq. 1; user report). **Regression test added**: itemize in the fixture *Equations* frame with a `\,.\]` item (covers the 2026-08-08 fix, which had no test) and a `.\label{eq:listratio}` equation item; `check_agu`/`check_manuscript` assert no period after either closer; the labeled check fails on the pre-fix code in both formats. Real deck: clim-v3 AMS output fixed, compiles with 0 errors | Yes |
| 2026-12-10 | Shared (`beamer_common.py`): `extract_sentinel_block` now strips `%` comments (whole comment lines, then inline; `\%` kept) from the endmatter block it returns, as `preprocess_body` does for the body. Before, sentinel blocks were cut from the raw source with their comments intact, and list flattening/paragraph joining put them on one line with the live text: in `neuralGCM-TC/slides-mjo-v6` a commented-out first `% \item` in the Acknowledgments made the output line start with `%.`, so the whole `\acknowledgments` paragraph was commented out and the section rendered empty (user report). Open Research also carried commented-out ONI/RONI/ERA5 items (harmless there, being last). **Regression test added same day**: fixture Acknowledgments frame is now an `enumerate` opening with a commented-out `\item` and with an item ending in an inline comment; `_check_list_comments` (both converters) asserts the commented item is gone and both live items sit on uncommented lines; 6 checks fail on the pre-fix code. Real deck: `slides-mjo-v6` AGU output differs from before only in the Open Research and Acknowledgments lines; AGU compiles with 0 errors and the PDF shows the acknowledgments; AMS PDF also shows them | Yes |
| 2026-12-13 | Shared (`beamer_common.py`): `_item_needs_period` now skips trailing closing quotes (`''`, `'`, `"`) before checking for terminal punctuation, so an `\item` ending `... and BSSm.''` (American style, period inside the quote) no longer gets a stray `.` appended after the quote (user report). **Regression test added**: fixture *Equations* itemize gains an item ending `why.''`; both converters assert no period after the closing quote; fails on the pre-fix code in both formats. Verified on the reported item: AMS and AGU output end `BSSm.''` | Yes |
| 2026-12-25 | Shared (`beamer_common.py`): lists nested in a list item are kept as lists; the outer list is still flattened (user decision). Before, `_flatten_lists` used a non-greedy regex that closed the outer list at the first `\end{enumerate|itemize}`, i.e. the inner one, giving `\begin{itemize}.` mid-paragraph and a stray `\end{enumerate}` (LaTeX errors in `neuralGCM-TC/slides-mjo-v9`, last frame; user report). New depth-aware helper `_split_list_items` (§4.6 step 7). **Regression test added**: fixture frame *Nested Lists* (three levels) and `_check_nested_lists`, run on both formats; fails on the pre-fix code in both. Verified: `slides-mjo-v9` compiles with 0 errors in AGU and AMS; old vs new output for 43 real decks × 2 formats differs in 15 decks, and the diffs inspected were nested lists, apart from `ENSO-SCS-CFSv2-maps/slides1.tex`, whose source has an unclosed frame | Yes |
| 2026-12-25 | Shared (`beamer_common.py`), from a `/code-review` of `a29bb32..HEAD` (§4.6 steps 6–7): (1) text directly above a rebuilt float was joined onto its `%TC:ignore` line, commenting out the caption and `\end{figure}` (AMS); floats are now set off by a blank line. (2) A `\captionof{table}` beside a captionless figure or a bare `\includegraphics` was taken by the figure, so `\ref` gave a figure number; ownership is now decided in `_parse_figure_caption`, before the caption type is dropped. (3) A `\label` already in a captionless float ended up before the moved caption (`\ref` gave the section number); it now follows the caption. (4) Beamer list options (`[<+->]`, `[(a)]`) and `\item<...>` overlay specs are stripped from all lists. (5) No stray period after a nested list wrapped in `center`/`block`/a brace group, or after a float ending an item. **Regression tests added**: `check_caption_move_unit`, `check_nested_list_markup_unit`; both fail on the pre-fix code. Verified: a small deck with bugs 1–5 compiles with 0 errors in both formats (before: no PDF in AMS, 1 error in AGU); 41 real decks × 2 formats, 24 outputs changed, and the diffs inspected were float spacing and stray periods | Yes |
| 2026-12-28 | Shared (`beamer_common.py`): multi-affiliation authors supported (user request; closes the 2026-10-28 open item). New `_split_authors` applies `_AUTHOR_SEP_RE` at brace depth 0 only, so the comma in `\inst{1,2}` no longer starts a new author; `_parse_inst_blocks` now returns a list of inst numbers per author (`[]` without `\inst`) instead of one number or `None`. AMS: `\aff{a,b}`, letters assigned by first appearance and listed alphabetically. **Regression tests added**: fixture Author Three is now `\inst{1,2}`, plus `check_multi_inst_unit` (four author-list styles, both formats); fail on the pre-fix code. Verified on `neuralGCM-TC/slides-mjo-v9` (`\inst{3,4}`): both formats compile without errors, byline and SI title page correct | Yes |
