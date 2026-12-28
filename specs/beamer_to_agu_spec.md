# Spec: beamer_to_agu.py

## 1. Purpose

Convert a Beamer slide deck (`.tex`) to a draft AGU journal manuscript
(`\documentclass{agujournal2019}`) suitable for sharing with coauthors.
The script restructures slide content into prose paragraphs and figure
environments, extracts metadata (title, authors, affiliations, abstract)
from the Beamer preamble, and emits a compilable `.tex` file.
Generic Beamer parsing is shared with `beamer_to_ams.py` via
`beamer_common.py`; only AGU-specific formatting lives here.

---

## 2. Inputs

| File | Relevant content | Notes |
|------|-----------------|-------|
| `slides.tex` | Full Beamer source | Preamble + `\begin{document}...\end{document}` |

Key preamble commands parsed:

| Command | Extracted field |
|---------|----------------|
| `\title[short]{Long title}` | AGU `\title{}` |
| `\author[short]{Name\inst{N} \and Name\inst{N}}` or `\author[short]{Name\inst{N}, Name\inst{N}, and Name\inst{N}}` | AGU `\authors{}` with `\affil{N}` numbers |
| `\institute[]{...}` | AGU `\affiliation{N}{...}` lines |

---

## 3. Outputs

| File | Contents | Format |
|------|----------|--------|
| `<stem>_agu.tex` | AGU manuscript skeleton | UTF-8 LaTeX |

Output preamble includes: `\journalname{}`, AGU publication-unit comment block,
`\title{}`, `\authors{}`, `\affiliation{N}{...}` (one per affiliation),
`\correspondingauthor{}{}`, `\begin{keypoints}...\end{keypoints}`,
`\begin{abstract}...\end{abstract}`, `\section*{Plain Language Summary}`.

Output postamble includes: `\section*{Open Research Section}`,
`\section*{Conflict of Interest}`, `\acknowledgments`, `\bibliography{}`,
SI header, `\end{document}`. The SI header begins with a `%% SI_BEGIN`
comment sentinel marking the SI boundary, consumed by
`extract_main.py` (`specs/extract_main_spec.md`) when splitting out a
main-text-only manuscript. The SI scaffold (sentinel, cover page,
"Contents of this file" checklist) is emitted **only when the deck has a
Supplemental section**; a no-SI deck ends after the bibliography (use
`extract_main.py --no-si` on such a manuscript). The checklist's figure/table
counts are the number of `\begin{figure}` / `\begin{table}` floats after
`%% SI_BEGIN` in the assembled body (`_fill_si_checklist`, filling a
placeholder left by `_build_si_header`), so a multi-panel frame counts as one
figure.

`%TC:ignore` / `%TC:endignore` markers are inserted for `texcount` compatibility:
- Title block (title → key points): ignored
- Plain Language Summary: ignored
- Open Research and Conflict of Interest: ignored
- Bibliography and SI: ignored
- Abstract, body, captions, appendix, acknowledgments: **counted** (§4.10)

---

## 4. Algorithm

### 4.1 Metadata extraction

Steps 4.1–4.4 are shared with the AMS converter via `beamer_common.py`:

1. **Title**: regex for `\title[opt]{...}`, extract with `_extract_brace_group`.
2. **Authors/affiliations**: `_parse_authors_affiliations_agu` (see §4.2).
3. **Body preprocessing**: `preprocess_body` — strip Beamer theme commands, comments.
4. **Event list**: `build_event_list(body, keep_bibliographystyle=False)` — captures
   `\section{...}`, `\section*{...}`, `\subsection{...}`, and `\subsection*{...}`
   as section events, passed through verbatim (no promotion/demotion between
   levels); AGU omits `\bibliographystyle` passthroughs because the class loads
   `apacite` internally.
5. **End-matter sentinels**: `extract_sentinel_block` (shared, `beamer_common.py`;
   the AMS converter reads the same sentinels) run on original `src` for canonical labels
   `DATA`, `COI`, `ACKS` (legacy `AGU_OPENRESEARCH`/`AGU_COI`/`AGU_ACKS` spellings
   accepted via `_SENTINEL_ALIASES`); sentinel regions stripped from source before preprocessing;
   frame wrappers stripped; AGU headers injected; assembled as single event before Supplemental.
6. **Abstract**: `extract_abstract` — consumes `\section{Abstract}` and following frames.
7. **Plain Language Summary**: `extract_plain_language_summary` (shared) — consumes
   `\section*{Plain Language Summary}` and following frames; injects into preamble
   (returns `None` when absent; AGU substitutes its placeholder text).
8. **Body assembly**: `assemble_body(events, figure_opts=_AGU_FIGURE_OPTS)`.

### 4.2 AGU author/affiliation parsing (`_parse_authors_affiliations_agu`)

Calls `_parse_inst_blocks(src)` (shared, `beamer_common.py`) to parse
`\author{...}` and `\institute{...}`, then produces AGU-specific markup.
The author list is split on either the Beamer `\and` command or a
comma-separated English list (`_AUTHOR_SEP_RE`), so both
`Name\inst{N} \and Name\inst{N}` and
`Name\inst{N}, Name\inst{N}, and Name\inst{N}` are accepted:

- `\inst{N}` numbers map **directly** to `\affil{N}` (no letter conversion);
  `\inst{1,2}` → `\affil{1,2}`, in deck order. Separators inside braces are
  ignored when splitting the author list (`_split_authors`).
- `\authors{...}` uses comma separation with "and" before the last author
  (e.g., `A\affil{1}, B\affil{2}, and C\affil{3}`).
- One `\affiliation{N}{text}` command per unique affiliation number.
- `\correspondingauthor{Full Name}{email@institution.edu}` — **two** separate
  brace groups (AGU convention); email is a placeholder.

### 4.3 Citation remapping (`_remap_citations_to_apacite`)

The Beamer source uses `natbib` commands; AGU requires `apacite`.
Applied as a final pass over the manuscript body, **and** separately to the
abstract, Plain Language Summary, and key points extracted into the preamble
(they bypass the body-wide pass; previously `\citet`/`\citep` in an abstract
survived as undefined commands under `apacite`):

| natbib | apacite | Notes |
|--------|---------|-------|
| `\citet{key}` | `\citeA{key}` | Author (year) style |
| `\citet[post]{key}` | `\citeA[post]{key}` | One optional arg |
| `\citet[pre][post]{key}` | `\citeA<pre>[post]{key}` | Two args; prenote in `<>` |
| `\citet[][post]{key}` | `\citeA[post]{key}` | Empty prenote dropped |
| `\citep{key}` | `\cite{key}` | Parenthetical citation |
| `\citep[post]{key}` | `\cite[post]{key}` | |
| `\citep[pre][post]{key}` | `\cite<pre>[post]{key}` | apacite prenote in `<>` |
| `\citealp{key}` | `\citeNP{key}` | No parentheses: "Author, Year" |
| `\citealp[post]{key}` | `\citeNP[post]{key}` | |
| `\citealp[pre][post]{key}` | `\citeNP<pre>[post]{key}` | |
| `\citeauthor{key}` | unchanged | apacite's `\citeauthor` prints author names only |
| `\citeyear{key}` | `\citeyearNP{key}` | apacite's `\citeyear` adds parentheses |

### 4.4 Equation wrapping (`_wrap_equations_linenomath`)

AGU with `\linenumbers` active requires display math inside
`\begin{linenomath*}...\end{linenomath*}` to avoid broken line numbering.

Environments wrapped: `equation`, `equation*`, `eqnarray`, `eqnarray*`,
`align`, `align*`, `multline`, `multline*`, `gather`, `gather*`, and `\[...\]`.
Environments already inside an open `linenomath*` are skipped.

### 4.5 Figure formatting

AGU figures use different conventions from AMS, controlled via
`_AGU_FIGURE_OPTS = {placement: '', centering: False, noindent: True, default_width: r'\textwidth'}`:

- No float placement option (AGU default `tbp` is fine).
- No `\centering`.
- `\noindent` prefixed to each `\includegraphics`.
- `[width=\textwidth]` added only when the `\includegraphics` has no existing
  options; existing width options are preserved.

Bare `tabular`/`tabular*`/`tabularx` blocks are wrapped in `\begin{table}`
floats by the shared `_restructure_tables` (same placement/centering options
as figures; adjacent `\caption{}` before or after the tabular attached and
emitted above it — see `beamer_to_ams_spec.md` §4.6 step 6b).

`\captionof{table}` adjacent to `\input{file}` is wrapped by the shared
`_restructure_input_tables`, keeping the `\input` — see
`beamer_to_ams_spec.md` §4.6 step 5b.

### 4.6 Passthrough filter

`build_event_list(..., keep_bibliographystyle=False)` passes through verbatim
any occurrences of the following that appear **outside** frame environments:

- `\renewcommand\thefigure{...}` and `\renewcommand\thetable{...}`
- `\setcounter{figure}{...}` and `\setcounter{table}{...}`
- `\clearpage`
- `\bibliography{...}`

`\bibliographystyle{...}` is dropped (AGU class loads `apacite` internally).

`\bibliographystyle{...}` and `\bibliography{...}` that appear **inside** frames
are stripped by `transform_content` (added to the cleanup command list), preventing
duplicate `\bibstyle`/`\bibdata` errors in BibTeX.

`extract_passthrough_packages` (in `beamer_common.py`) passes through
`\usepackage` lines whose package names are all in a curated allowlist:
math (`amsmath`, `amssymb`, `bm`, `mathtools`) and tables (`booktabs`,
`multirow`, `array`, `tabularx`, `makecell`, `threeparttable`, `dcolumn`,
`longtable`).  Lines with any package not in the list are dropped (avoids
beamer-only and class-provided duplicates).  Options (`[...]`) are preserved.
`passthrough_preamble_block` then adds `\usepackage{…}` naming whichever of
`amsmath`, `amssymb` the deck does not load itself, after the deck's lines (so
e.g. `[fleqn]{mathtools}`, which loads amsmath, wins without an option
clash). Beamer loads amsmath implicitly and `agujournal2019.cls` does not, so
without this default a deck using `\text`, `equation*`, `align`, … failed to
compile as AGU (added 2026-11-20; AMS had the default already).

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

### 4.7 Bibliography file extraction (`_extract_bib_file`)

`_extract_bib_file(src)` lives in `beamer_common.py` (shared with AMS converter).
Scans the full source with `re.search(r'\\bibliography\{([^}]+)\}', src)` and
returns the first match (e.g. `all`). Always called; the result is appended as
`\bibliography{name}` at the end of the assembled endmatter block.

### 4.8 Endmatter sentinels

End-matter content (Open Research, Conflict of Interest, Acknowledgments) is
marked in the Beamer source using comment sentinels that wrap normal Beamer
frames. The frames compile and render as slides; the sentinels are invisible
to Beamer (pure `%` comments).

**Convention in the Beamer source** (canonical spellings; the legacy
AGU-first forms `AGU_OPENRESEARCH`/`AGU_COI`/`AGU_ACKS` are accepted
indefinitely via `_SENTINEL_ALIASES` in `beamer_common.py`):

```latex
%% DATA_BEGIN
\begin{frame}{Data Availability}
  \begin{itemize}
    \item Data archived at \url{https://zenodo.org/...}
  \end{itemize}
\end{frame}
%% DATA_END

%% COI_BEGIN
\begin{frame}{Conflict of Interest}
  The authors declare no conflicts of interest.
\end{frame}
%% COI_END

%% ACKS_BEGIN
\begin{frame}{Acknowledgments}
  Supported by NSF grant AGS-0000000.
\end{frame}
%% ACKS_END
```

**Extraction pipeline** (`extract_sentinel_block`, `strip_frame_wrappers` —
both shared in `beamer_common.py`; the AMS converter reads the same sentinels
with its own header mapping, see `specs/beamer_to_ams_spec.md` §4.9):

1. Sentinel detection runs on the **original source** (`src`) before
   `preprocess_body`, because `preprocess_body` strips `%` comment lines.
2. The sentinel-marked regions are **removed from `src`** before calling
   `preprocess_body`, so the wrapped frames never enter the manuscript event list.
   `extract_sentinel_block` strips `%` comments from the block it returns
   (whole comment lines, then inline comments; `\%` kept), as
   `preprocess_body` does for the body — so a commented-out `\item` or note
   is dropped instead of hiding the text joined after it.
3. For each found sentinel, `strip_frame_wrappers` strips the
   `\begin{frame}{...}` / `\end{frame}` wrappers (the frame title is discarded;
   the AGU section header replaces it). `transform_content` processes the body.
4. The converter **injects the AGU section header** from `_SENTINEL_HEADERS`:
   - `DATA` → `\section*{Open Research Section}`
   - `COI` → `\section*{Conflict of Interest}`
   - `ACKS` → `\acknowledgments`
5. Missing sentinel blocks fall back to the per-section stub in `_STUBS`.
6. The three pieces are concatenated in fixed order (Open Research → COI → Acks),
   followed by `\bibliography{bib_file}`.
7. The assembled endmatter event is moved before any Supplemental section (same
   reorder logic as before).

### 4.9 Plain Language Summary extraction (`extract_plain_language_summary`)

Shared in `beamer_common.py`. Mirrors `extract_abstract`. Finds
`\section*{Plain Language Summary}` (matched by `\section\*?\{...\}` regex),
consumes it and all immediately following frame events, transforms their
content, and returns `(pls_text_or_None, remaining_events)`. AGU substitutes
`'Enter plain language summary here.'` when `None`; the text is injected into
the `{pls_text}` slot in `_build_agu_preamble`. Likewise `extract_key_points`
(shared) returns `[]` when no Key points section is found; `_build_agu_preamble`
pads with `_KP_DEFAULTS`.

### 4.10 Word-count markers (`%TC:ignore` / `%TC:endignore`)

Rule (<https://www.agu.org/publications/authors/journals/publication-fees>, read
2026-12-28): PU = words/500 + figures + tables. The word count includes the
abstract, text with in-text citations, figure and table captions, appendices and
acknowledgments; an equation is one word. It excludes title, authors,
affiliations, keywords, key points, PLS, table text, Open Research, references
and SI. `texcount` directive comments implement this:

| Block | Start marker | End marker |
|-------|-------------|-----------|
| `\title{}` → `\end{keypoints}` | `%TC:ignore` (before `\title`) | `%TC:endignore` (after `\end{keypoints}`) |
| Plain Language Summary | `%TC:ignore` (before `\section*{Plain Language Summary}`) | `%TC:endignore` (after PLS text) |
| Open Research + COI | `%TC:ignore` (prepended to `em_text`) | `%TC:endignore` (before `\acknowledgments`) |
| Bibliography → end of SI | `%TC:ignore` (after the acknowledgments text) | `%TC:endignore` (in `_AGU_CLOSE`, before `\end{document}`) |

The `\begin{abstract}...\end{abstract}` block and body sections are outside all
ignore blocks and are counted normally. The appendix (§4.11) is also outside
every ignore block — it is prepended to `em_text` *before* its leading
`%TC:ignore`, so it counts the same as body text.

Captions are never wrapped (unlike AMS). Table cells need no marker: `texcount`
skips `tabular` content by default.

Count with `texcount -sum` (user alias `tc_agu`): the default weights add
captions and count each inline or display equation as one word. The AMS weights
(`tc_ams`) drop captions and must not be used here.

Known undercount: `texcount` gives `\cite{...}` 0 words and `\citeA{...}` 1 per
key, but AGU counts in-text citations. Add about 4 words per cited paper
(`slides-mjo-v9`: 64 `\cite` keys, about 250 words). No `%TC` directive can
count per key, so this is documented in the README and the output, not fixed.

A guidance comment is injected between `\journalname{}` and `\begin{document}`:
the 25 PU and 12 PU (GRL) limits, the rule above, and the count command with the
citation caveat.

### 4.11 Appendix (`extract_appendix`, `_build_appendix_block`; added 2026-09-15)

Shared detection with AMS (`is_appendix_section`, `_appendix_title`,
`extract_appendix` in `beamer_common.py` — see
`specs/beamer_to_ams_spec.md` §4.10 for the full extraction algorithm,
identical here). Author marker: a `\section{...}` whose title begins with
"Appendix".

`_build_appendix_block(appendices)` builds the AGU output
(`agujournal2019.cls:1034-1051`, `agu/agujournaltemplate.tex:311-323`): one
`\appendix` switch, then one `\section{Title}` per appendix — the class
auto-letters every section under `\appendix` mode ("Appendix A: Title",
"Appendix B: …"), **even for a single appendix**. Unlike AMS, AGU has no
unlettered form: a lone appendix still renders as "Appendix A" (known
asymmetry between the two classes, not this converter's doing — recorded in
§6, not fixed).

`Title` may be empty (bare `\section{Appendix}`, no title beyond the marker
— `_appendix_title` returns `''`): emitted as `\section{}`, **not** a
placeholder (fixed 2026-09-15; see §7). `agujournal2019.cls`'s
`\@seccntformat` (`agujournal2019.cls:669`) prints `\thesection` followed by
two spaces, no colon or other separator, so an empty title renders as
"Appendix A" with harmless trailing whitespace.

**Known limitation, recorded not fixed (§6, 2026-09-15, user-reported,
deferred by user's own choice):** a trailing `\label{}` on the appendix
marker section is silently dropped, same root cause as AMS (shared
`_appendix_title` extracts only the title text) — see
`specs/beamer_to_ams_spec.md` §4.10 for the full writeup. Unlike AMS, AGU's
`\section{}` under `\appendix` mode *does* call `\refstepcounter{section}`
and correctly set `\@currentlabel` to "Appendix A" (`agujournal2019.cls`'s
own `\appendix` definition sets `\def\@currentlabel{\Alph{section}:}`, and
the standard `\section` machinery updates it per-section) — so on the AGU
side alone, simply preserving the label (not yet done) would be sufficient
to make `\ref{}` resolve correctly; no `\@currentlabel` workaround is needed
here, unlike AMS. Workaround: attach the label to a `\subsection{}` inside
the appendix instead.

Injection point: prepended to `em_text` (§4.8) *before* its leading
`%TC:ignore`, so the appendix lands ahead of Open Research/COI/Acknowledgments
and the bibliography — AGU template order is body → Appendix → endmatter →
References, the opposite side of the endmatter from AMS. Because `em_text`
flows through the single `assemble_body` call into `manuscript_body`
(§4.3–4.4), the appendix automatically picks up `_remap_citations_to_apacite`
and `_wrap_equations_linenomath` like the rest of the body.

---

## 5. Constants & Scientific Rationale

| Name | Value | Why |
|------|-------|-----|
| Document class | `agujournal2019` | AGU class file |
| Draft option | `[draft]` | Enables double-spacing and line numbers |
| `\linenumbers` | active | Required for AGU submission; `linenomath*` prevents numbering inside equations |
| Journal name placeholder | `JGR: Atmospheres` | Must be changed to target journal |
| Author separator | comma + "and" before last | AGU authors style guide |
| Affiliation numbering | integers 1, 2, … | AGU `\affil{N}` uses numbers, not letters |
| Citation style | `apacite` | Loaded by `agujournal2019.cls`; no `\bibliographystyle` allowed |

---

## 6. Edge Cases & Error Handling

| Situation | Handling |
|-----------|----------| 
| `%% EMAIL: addr` (or legacy `%% AGU_EMAIL:`) absent | Falls back to `email@institution.edu` placeholder |
| `\citet[][post]{key}` (empty prenote) | `_citet_two_args` detects empty pre, emits `\citeA[post]{key}` (no `<>`) |
| `\bibliographystyle{...}` in source | Dropped from passthrough events (`keep_bibliographystyle=False`) |
| `\includegraphics[width=X]` already has options | `default_width` not applied; existing options preserved |
| Equation already in `linenomath*` | `_wrap_equations_linenomath` counts open/close tags; skips if already inside |
| `\author` without `\inst{}` markers | All authors share `\affil{1}` with the single `\institute{}` text (Beamer semantics: one institute applies to all authors) |
| No `\institute{}` in source (and no `\inst{}`) | All authors share one `\affiliation{1}{Department, Institution, City, Country}` placeholder |
| No `\author{}` (or empty) | Placeholder author `First Last` (corresponding author `F. Last`), from `_parse_inst_blocks` (2026-10-19) |
| Bare `tabular` with adjacent `\captionof{table}{...}` | Wrapped in `\begin{table}` with caption above and `\label{}` attached (`_restructure_tables`, shared) |
| `\input{file}` adjacent to `\captionof{table}{...}`, optionally inside `\resizebox` | Wrapped in `\begin{table}` keeping the bare `\input` (`_restructure_input_tables`, shared); `extract_main.py` inlines it |
| Citations in abstract / PLS / key points | Remapped to apacite (separate pass; extracted front matter bypasses the body-wide remap) |
| `\bibliography{...}` inside a frame | Stripped by `transform_content`; postamble uses bib name extracted from source |
| `\bibliographystyle{...}` inside a frame | Stripped by `transform_content`; prevents duplicate `\bibstyle` BibTeX error |
| `\fig{path}` macro | Expanded to `\includegraphics{path}` in `preprocess_body` (slide size options dropped) |
| `\renewcommand\thetable` / `\setcounter{table}` | Passed through verbatim for supplemental table numbering |
| `\clearpage` outside frames | Passed through verbatim |
| `\section{Abstract}` | Consumed into `\begin{abstract}...\end{abstract}` block; removed from body |
| `\section*{Plain Language Summary}` + frames | Consumed by `extract_plain_language_summary` (shared); injected into preamble PLS slot |
| `\section*{Plain Language Summary}` merging into abstract | Fixed by capturing `\section*{...}` as section events; stops `extract_abstract` over-consuming |
| Sentinel blocks in source | Extracted before `preprocess_body`; frames removed from body; AGU headers injected; assembled as single endmatter event |
| Missing sentinel block | Per-section stub (`_STUBS[label]`) used; other sentinel blocks are unaffected |
| Sentinels inside a frame body (not wrapping a frame) | `strip_frame_wrappers` finds no frame wrappers; content returned as-is |
| End-matter after `\section{Supplemental…}` in source | Reordered to appear before Supplemental in output (`is_si_section` shared matcher: `supplement` or `supporting information`, case-insensitive) |
| No Supplemental section | SI scaffold not emitted at all (no `%% SI_BEGIN`, no cover page, no checklist); output ends with endmatter + bibliography |
| SI frame with several `\includegraphics` (multi-panel) | One figure float → counted once in the SI checklist |
| SI with no figure or table floats (text only) | Whole checklist (heading + `enumerate`) emitted commented out — an all-commented `enumerate` is a LaTeX error |
| SI has tables via `\begin{table}` only (no `tabular`) | Falls back to counting `\begin{table` if `\begin{tabular` count is 0 |
| `\subsection{...}` / `\subsection*{...}` outside a frame | Captured as a `section` event (same regex, `(?:sub)?section`); previously unmatched and silently dropped from output. Passes through verbatim — no promotion/demotion to `\section` |
| `\section{Appendix...}` present (§4.11) | Consumed by `extract_appendix` (shared with AMS); one `\appendix` + one `\section{Title}` per appendix, prepended ahead of the endmatter — AGU template order is body → Appendix → endmatter → References |
| Single appendix, AGU output | Always renders "Appendix A" — `agujournal2019.cls:1040` hardcodes `\thesection` to `Appendix \Alph{section}`; AGU has no unlettered form like AMS's bare `\appendix`. Asymmetry is the classes', not this converter's; recorded, not fixed |
| Bare `\bibliography{}`/`\bibliographystyle{}` sitting between the appendix marker and the SI section | Left out of appendix content (`extract_appendix`'s `leftover` list), not swept into the last appendix's assembled body |
| Appendix figure files from `extract_main.py`/`make_single_figure.sh` | Named sequentially (`figN.pdf`, document order), not `figA1.pdf`-style. Recorded limitation, not fixed |
| `\label{}` on the appendix marker section | Silently dropped; `\ref{}` to it resolves to `??`. Recorded limitation, not fixed, deferred by user's own choice 2026-09-15 — see §4.11. Unlike AMS, simply preserving the label would be sufficient here (AGU's `\section{}` correctly sets `\@currentlabel`); workaround meanwhile: label a `\subsection{}` inside the appendix instead |
| Multi-affiliation `\inst{1,2}` (also `\inst{1, 2}`, `\inst{1}\inst{2}`) | `\affil{1,2}` in the byline, `$^{1,2}$` in the SI header (2026-12-28) |
| `\inst{N}` with no matching entry in `\institute{}` | **Open item (noted 2026-12-28).** Silent placeholder affiliation text. See `beamer_to_ams_spec.md` §6 for the decision to make |
| `\\[4pt]` line break mistaken for display math | **Open item (found 2026-12-25).** `_wrap_equations_linenomath` matches `\[` inside `\\[4pt]` and wraps everything up to the next `\]` in `linenomath*`, splitting the enclosing environment (`neuralGCM-TC/slides-paper-outline-v5`: 8 errors in AGU, 0 in AMS). Decision to make: require that `\[` is not preceded by a backslash (likely a one-line lookbehind), and whether to check other `\[` patterns in the scripts at the same time |
| Main-text section after the SI in the deck | **Open item (found 2026-12-28).** `\section{Conclusions}` after the Supplemental section (`neuralGCM-wx/grl_slides`) is output inside the SI: not counted (about 295 words there), and cut by `extract_main.py`. No warning is given. Decide: have the converter warn when a non-SI section follows the SI (it cannot tell a misplaced section from an SI section by name alone), or leave it to deck order |
| Conflict of Interest in the word count | AGU's list does not mention it; excluded here along with Open Research |
| Nested list kept as a list in AGU output | **Open item (found 2026-12-25).** AGU does not allow bulleted lists in the text (README), but nested lists are now kept in both formats. For now the README's AGU checklist says to rewrite them as prose. Decide: leave it to the checklist, or have `beamer_to_agu.py` print a one-line warning when a kept list falls in the main text (not the SI) |

---

## 7. Synchronization Log

| Date | Change | Spec updated |
|------|--------|-------------|
| 2026-04-12 | Initial implementation: AGU preamble, `\affil{N}` numbering, `_remap_citations_to_apacite`, `_wrap_equations_linenomath`, AGU figure opts | Yes |
| 2026-04-12 | Extracted shared code to `beamer_common.py`; `preprocess_body`, `build_event_list`, `extract_abstract`, `assemble_body` now shared | Yes |
| 2026-04-12 | Added two-arg `\citet[pre][post]{key}` handling in `_citet_two_args` | Yes |
| 2026-04-16 | `\fig{path}` expanded to `\includegraphics{path}` in `preprocess_body` | Yes |
| 2026-04-16 | `\bibliographystyle` and `\bibliography` added to `transform_content` strip list (prevents BibTeX duplicates) | Yes |
| 2026-04-16 | `_extract_bib_file()` added; postamble now dynamic via `_agu_postamble(bib_file)` | Yes |
| 2026-04-16 | `\thetable`/`\setcounter{table}` added to passthrough and preprocess preserve patterns | Yes |
| 2026-04-16 | `\clearpage` added to passthrough pattern | Yes |
| 2026-04-16 | `\label{}` immediately after `\section{}` now passed through (section regex extended) | Yes |
| 2026-04-16 | `_find_endmatter_block`: end-matter captured verbatim at source position; moved before Supplemental | Yes |
| 2026-04-19 | Replaced single `AGU_ENDMATTER_BEGIN/END` sentinel with three per-section sentinels (`AGU_OPENRESEARCH`, `AGU_COI`, `AGU_ACKS`); sentinel detection now runs on `src` before preprocessing; wrapped frames are stripped from source before `preprocess_body` to prevent duplication; converter injects AGU headers; per-section stubs for missing blocks | Yes |
| 2026-04-16 | `_extract_plain_language_summary`: PLS frame content extracted into preamble PLS slot | Yes |
| 2026-04-16 | Shared: `\section*{...}` captured as section events; fixes abstract/PLS merge bug | Yes |
| 2026-04-26 | Shared (`beamer_common.py`): `\usepackage{bm}` added to `extract_passthrough_packages` filter | Yes |
| 2026-04-26 | AGU PU comment block added between `\journalname{}` and `\begin{document}`; `%TC:ignore`/`%TC:endignore` markers added around title+keypoints block, PLS block, and endmatter+bibliography+SI block | Yes |
| 2026-04-29 | `_extract_email`: parses `%% AGU_EMAIL: address` sentinel from Beamer source; email threaded into `_build_agu_preamble` replacing hardcoded placeholder | Yes |
| 2026-05-06 | `_build_si_header`: added `\setcounter{page}{1}` after `\clearpage`; SI checklist now dynamic via `_make_si_checklist(n_figs, n_tables)`; Text item always commented out; Figure/Table items commented out if count is 0, singular if 1; `convert()` counts `\fig{}`/`\includegraphics` and `\begin{tabular}`/`\begin{table}` in Supplemental frames before building SI header | Yes |
| 2026-05-07 | Shared: `_parse_inst_blocks` extracted to `beamer_common.py`; `_parse_authors_affiliations_agu` now calls it | Yes |
| 2026-05-07 | `_extract_bib_file` moved to `beamer_common.py` (shared with AMS converter) | Yes |
| 2026-05-07 | Shared: `_extract_bib_style` added to `beamer_common.py` (used by AMS; AGU does not use it) | Yes |
| 2026-05-07 | Script `beamer_to_manuscript.py` renamed to `beamer_to_ams.py`; unified CLI `convert.py --format ams|agu` added | Yes |
| 2026-05-07 | Shared: compiled module-level regex patterns (`_FONTSIZE_SELECTFONT_RE`, `_FONT_STYLE_RE`, `_BEAMER_BODY_CMDS_RE`, `_BEAMER_SETUP_RE`) eliminate per-call compiles in `_strip_font_size_cmds` and `preprocess_body`; `inc_re` extended with filename capture group (group 2); double `frame_pat` scan in `build_event_list` collapsed to single pass; O(n²) `re.findall` in `_wrap_equations_linenomath` replaced with running `depth` counter; `em_idx` search replaced with `len(events)-1` | Yes |
| 2026-05-07 | Shared: `_KP_DEFAULTS` defined once at module level; removes duplicate literal list from `_extract_key_points` and `_build_agu_preamble` | Yes |
| 2026-06-12 | `_build_si_header`: prepend `%% SI_BEGIN` sentinel as the first line of the returned block (before `\clearpage`), marking the SI boundary for `extract_main.py` | Yes |
| 2026-06-24 | Shared: `extract_passthrough_packages` broadened from math-only to a curated allowlist (adds booktabs, multirow, array, tabularx, makecell, threeparttable, dcolumn, longtable, mathtools) | Yes |
| 2026-07-02 | Shared: fixed `_parse_inst_blocks` author-list split — old `\s+and\s+` regex never matched the Beamer `\and` command and mis-split comma/English-list authors, silently dropping middle co-authors; replaced with `_AUTHOR_SEP_RE` (matches `\and` or comma/"and" list) | Yes |
| 2026-07-03 | Shared: section-event regex extended from `\section` to `\(?:sub\)?section` in `build_event_list` and `extract_abstract`'s title match; `\subsection{...}`/`\subsection*{...}` outside a frame is now captured as a `section` event and passed through verbatim (previously matched no event type and was silently dropped) | Yes |
| 2026-07-04 | Shared: `_extract_sentinel_block`, `_strip_frame_wrappers`, `_extract_email`, `_extract_key_points`, `_extract_plain_language_summary` moved to `beamer_common.py` as `extract_sentinel_block`, `strip_frame_wrappers`, `extract_email`, `extract_key_points`, `extract_plain_language_summary` (now also used by the AMS converter). Return-value change: KP extractor returns `[]` and PLS extractor `None` when the section is absent; AGU applies `_KP_DEFAULTS`/placeholder itself. AGU output byte-identical before/after (verified on tests/test_input.tex) | Yes |
| 2026-07-04 | Shared: SI section matching unified as `is_si_section` in `beamer_common.py` (`supplement` \| `supporting information`, case-insensitive; previously AGU matched only `supplemental` — a `\section{Supplement}` or `\section{Supporting Information}` deck was silently not reordered) | Yes |
| 2026-07-04 | Shared: sentinel names made generic — canonical `DATA`/`COI`/`ACKS` and `%% EMAIL:` with legacy `AGU_OPENRESEARCH`/`AGU_COI`/`AGU_ACKS`/`%% AGU_EMAIL:` accepted indefinitely (`_SENTINEL_ALIASES` in `beamer_common.py`); `_STUBS`/`_SENTINEL_HEADERS` keys renamed `OPENRESEARCH` → `DATA`. Output byte-identical for legacy decks | Yes |
| 2026-07-07 | Citation remap extended to extracted front matter (pipeline-gap audit): abstract, PLS, and key points are run through `_remap_citations_to_apacite` after extraction — previously natbib commands there survived as undefined under `apacite` (compile error) | Yes |
| 2026-07-07 | SI scaffold made conditional: `%% SI_BEGIN` + cover page + checklist emitted only when the deck has a Supplemental section; no-SI decks previously got a stray SI cover page in the combined PDF | Yes |
| 2026-07-07 | Shared: `_restructure_tables` (table floats) and no-`\inst{}` fallback fix — see `beamer_to_ams_spec.md` sync log 2026-07-07 for details. Output byte-identical for both example decks | Yes |
| 2026-08-22 | Shared: `_restructure_figures` `re.search(..., text, fig_begin)` crash fix — see `beamer_to_ams_spec.md` sync log 2026-08-22 for details. Output byte-identical for both example decks | Yes |
| 2026-08-22 | Fixed duplicate `\bibliography{}` when the source places it outside a frame: `events` already carries it as a `passthrough` event from `build_event_list`, and `em_text` (built at line ~455) separately composes an explicit `bib_line` copy — the parsed copy was never filtered before, so both landed in the output (ultrareview finding on commit b3863d0; AGU was affected in both the SI-present and no-SI paths, unlike AMS which already filtered in its SI branch). Added a filter dropping `passthrough` events matching `\bibliography{` before appending `em_text`. **Regression test added same day**: `check_agu` now asserts exactly one `\bibliography{refs}` in `tests/test_input.tex`'s output (that fixture already places the bibliography outside a frame at line 214); `check_no_si_paths` asserts the count in the no-SI AGU conversion output too | Yes |
| 2026-09-15 | Added appendix support (§4.11): shared `extract_appendix`/`is_appendix_section`/`_appendix_title` in `beamer_common.py` (see `beamer_to_ams_spec.md` §4.10 for the shared extraction algorithm and its bug-fix history), `_build_appendix_block` here — reverses the prior out-of-scope stance. Prepended to `em_text` before its leading `%TC:ignore` so it counts toward the body like the rest of the main text. Compile-verified against the real `agujournal2019.cls` with `apacite` (`pdflatex`×3+`bibtex`, two-appendix deck, clean exit). Output diffed against the pre-change converter on both example decks: byte-identical (AGU emits no `%TC:ignore`/endmatter change for this feature, unlike AMS — see its sync log for the parallel fix that does change AMS output) | Yes |
| 2026-09-15 | Fixed appendix-title placeholder for a bare `\section{Appendix}` (no title beyond the marker) — same-day companion to the AMS fix (see `beamer_to_ams_spec.md` sync log, user-reported on a compiled AMS PDF). Was falling back to a literal `\section{Appendix title here.}`. `agujournal2019.cls`'s `\@seccntformat` prints `\thesection` + two spaces with no colon, so an empty title (`\section{}`) is harmless — just trailing whitespace after "Appendix A". Fixed by emitting the title as-is (possibly empty) instead of substituting a stub. **Regression test added same day**: `check_appendix_paths` asserts an empty `\section{}` and no "Appendix title here" text in AGU output | Yes |
| 2026-09-15 | User asked whether `\label{}` on the appendix marker resolves via `\ref{}` — same-day companion investigation to the AMS row (see `beamer_to_ams_spec.md` sync log). Confirmed and documented that it's dropped here too, same shared root cause. Unlike AMS, AGU's own `\section{}` under `\appendix` mode already sets `\@currentlabel` correctly, so this side has a cleaner fix available (just preserve the label) whenever it's picked up. **User explicitly deferred the fix**; recorded as a known limitation with a working workaround (§6) rather than fixed | Yes |
| 2026-09-23 | Fixed SI checklist over-count (user-reported: enso-global-temperature-slides-v10 gave "Figures S1 to S7" for 6 SI figures). The count was taken from raw SI frame text — `\fig{}` occurrences, falling back to `\includegraphics` only if none — so a two-panel frame counted twice, and mixed `\fig{}`/`\includegraphics` decks under-counted. `_build_si_header` now emits a placeholder; `_fill_si_checklist` replaces it after body assembly with counts of `\begin{figure*?}`/`\begin{table*?}` floats after `%% SI_BEGIN`. **Regression test added same day**: `tests/test_input.tex` SI gains a two-panel `\includegraphics` frame; `check_agu` expects "Figures S1 to S3" (old code gives S2) and no leftover placeholder | Yes |
| 2026-10-15 | Shared fix: section titles with nested braces (e.g. `\subsection{BSS$_\text{c}$}`) were truncated at the first `}` — see `beamer_to_ams_spec.md` sync log (2026-10-15). `check_agu` asserts the nested-brace subsection survives intact | Yes |
| 2026-10-19 | (a) Shared brace-nesting fixes (`_rewrite_command`: `\framesubtitle`, nested `\alert`/`\only`/`\textcolor`/…, two-argument `\setlength`) — see `beamer_to_ams_spec.md` sync log (2026-10-19). (b) Fixed text-only SI compile failure: with zero SI figures and tables every checklist item was commented out, leaving an empty `enumerate` ("Something's wrong--perhaps a missing \item"); present since the 2026-05-06 dynamic checklist. `_make_si_checklist` now comments out the whole block in that case. **Regression test added same day**: `check_text_only_si` (registered in `unit_sections`) — confirmed to fail on pre-fix code | Yes |
| 2026-10-19 | Fixed crash on a deck with no `\author{}`: `_parse_authors_affiliations_agu` indexed `author_parts[-1]` on an empty list (`IndexError`; repro `~/tex/papers/CFSv2_monthly_climatology/slides.tex`, and also any `_manuscript.tex` fed back in, since those use `\authors`). Fixed in shared `_parse_inst_blocks` (placeholder `First Last` author), so AMS gains a placeholder too — see `beamer_to_ams_spec.md` sync log. **Regression test added same day** (`check_noinst_fallback_unit`) | Yes |
| 2026-11-08 | Shared fix for GitHub issue #1: `\input`-ed tables now get a float, keeping the `\input` — see `beamer_to_ams_spec.md` sync log (2026-11-08) | Yes |
| 2026-11-14 | Shared (`beamer_common.py`): new `extract_passthrough_macros` + `passthrough_preamble_block` copy user `\newcommand`/`\providecommand`/`\DeclareMathOperator` definitions from the deck preamble into the manuscript preamble (previously all were dropped, so a body `\TODO{}` was an undefined control sequence — 3 errors in `neuralGCM-TC/slides-clim-v1_manuscript.log`). Skips commented, `\fig`, Beamer-only (`\startappendix`), and all `\renewcommand` (deliberate; real decks only use it for `\thesection`). `{%` bodies kept verbatim — a first draft that stripped comments before extracting lost the `%` and added a leading space. Tests: new `check_user_macros` (both converters; fixture macros in `tests/test_input.tex`), "Beamer markup unwrapped" check narrowed to the body since the carried `\TODO` definition contains `\textcolor`; 16 checks fail on the pre-change code. `slides-clim-v1` compiles with 0 errors against real `ametsocV6.1.cls` and `agujournal2019.cls`; all 24 real-deck conversions (12 decks × 2) still succeed | Yes |
| 2026-11-20 | AGU preamble now always gets `amsmath`/`amssymb` (`passthrough_preamble_block(src, r'\usepackage{amsmath,amssymb}')`, same default as AMS). Before, AGU copied only packages the deck loaded itself; Beamer loads amsmath implicitly and `agujournal2019.cls` does not, so `\text` in an equation was an undefined control sequence (user report). Shared fix in `passthrough_preamble_block`: each default package the deck lacks is added after the deck's own lines, instead of the whole default only when the deck loads no allowlisted package (so a booktabs-only deck lost amsmath in AMS too). **Regression tests added same day**: `check_default_packages_unit` (new, unit sections) and AGU/AMS default-amsmath checks in `check_no_si_paths`; 4 checks fail on the pre-fix code. Real decks: 30 AGU conversions under `~/tex/papers` compiled before/after against `agujournal2019.cls` — 18 drop in errors (e.g. `neuralGCM-TC/slides-pred-v1` 173 → 3; `slides-clim-v1` 1 → 0), none increase; remaining errors are missing figures, `\framebreak`, list nesting | Yes |
| 2026-11-20 | Shared (`beamer_common.py`): `\framebreak` (Beamer page break in an `[allowframebreaks]` frame, also `\framebreak<n>`) is now stripped in `transform_content` step 2 with `\pause` etc. Before, it was copied through verbatim — undefined in both journal classes — and, between two `\item`s, the list flattener glued it to the next item with a period (`\framebreak. \textbf{Connection to the composites.}` in `neuralGCM-TC/slides-pred-v1`; user question). **Regression test added same day**: fixture `tests/test_input.tex` Motivation frame now `[allowframebreaks]` with `\framebreak` and `\framebreak<2>` between items; `check_agu`/`check_manuscript` assert no `\framebreak` in the body and that the items join as `removed. Overlay-only ... stripped. Structural markup`; 4 checks fail on the pre-fix code. Real decks: all 7 decks using `\framebreak` converted in both formats — none left in the output, no framebreak errors (AGU e.g. `slides-mjo-v2` 7 → 4, `slides-paper-outline-v6` 3 → 1). See `beamer_to_ams_spec.md` §6 for the two open items this check surfaced | Yes |
| 2026-11-20 | Shared (`beamer_common.py`): `_restructure_figures` now moves a `\caption` (+ `\label`) that directly follows a captionless pass-through `\begin{figure}` into the float. Decks put the float in one minipage and `\captionof{figure}` in the next; once minipage tags were stripped, the caption sat after `\end{figure}` (`\caption outside float`, open item logged earlier the same day). New helpers `_HAS_CAPTION_RE`, `_GAP_RE`, `_caption_lines` (the last shared with the bare-graphics branch). **Regression test added same day**: fixture *Side Caption* frame in `tests/test_input.tex`; `check_agu`/`check_manuscript` assert the caption is not loose and sits inside the float before `\label{fig:side}` + `\end{figure}`; 4 checks fail on the pre-fix code. Real decks: 40 decks × 2 formats converted before/after — only the 4 affected decks change (`neuralGCM-TC/slides-mjo`, `-mjo-v2`, `-pred-v1`, `-pred-v3`), each now 0 compile errors in both formats (was 2–4) | Yes |
| 2026-12-10 | Shared (`beamer_common.py`): `extract_sentinel_block` now strips `%` comments (whole comment lines, then inline; `\%` kept) from the endmatter block it returns, as `preprocess_body` does for the body. Before, sentinel blocks were cut from the raw source with their comments intact, and list flattening/paragraph joining put them on one line with the live text: in `neuralGCM-TC/slides-mjo-v6` a commented-out first `% \item` in the Acknowledgments made the output line start with `%.`, so the whole `\acknowledgments` paragraph was commented out and the section rendered empty (user report). Open Research also carried commented-out ONI/RONI/ERA5 items (harmless there, being last). **Regression test added same day**: fixture Acknowledgments frame is now an `enumerate` opening with a commented-out `\item` and with an item ending in an inline comment; `_check_list_comments` (both converters) asserts the commented item is gone and both live items sit on uncommented lines; 6 checks fail on the pre-fix code. Real deck: `slides-mjo-v6` AGU output differs from before only in the Open Research and Acknowledgments lines; AGU compiles with 0 errors and the PDF shows the acknowledgments; AMS PDF also shows them | Yes |
| 2026-12-13 | Shared (`beamer_common.py`): `_item_needs_period` now skips trailing closing quotes (`''`, `'`, `"`) before checking for terminal punctuation, so an `\item` ending `... and BSSm.''` (American style, period inside the quote) no longer gets a stray `.` appended after the quote (user report). **Regression test added**: fixture *Equations* itemize gains an item ending `why.''`; both converters assert no period after the closing quote; fails on the pre-fix code in both formats. Verified on the reported item: AMS and AGU output end `BSSm.''` | Yes |
| 2026-12-15 | AGU citation remap: `\citealp` → `\citeNP` (was `\cite`, which adds parentheses, so `(\citealp{a}, as translated by \citealp{b})` rendered `((Xie et al., 1963), as translated by (T. Li et al., 2018))`; user report); the two-optional-arg `\citealp[pre][post]` form, previously passed through undefined, → `\citeNP<pre>[post]`. Found while fixing: `\citeauthor` → `\citeA` printed `Author (Year)`, now left unchanged (apacite defines it); `\citeyear` left unchanged printed `((2012))` inside parentheses, now → `\citeyearNP`. **Regression test added**: fixture *Background* frame gains the reported parenthetical with `\citealp`, `\citealp[post]`, `\citealp[pre][]`; 7 AGU checks, 6 confirmed failing on the pre-fix code (the `\citeyearNP` check added after). Compile-checked with `agujournal2019.cls` + bibtex: 0 errors, renders `(Xie, Wang, & Chen, 1963, as translated by Li, Zhou, & Wu, 2018, p. 3; cf. Lau, …, 2012). Lau et al. (2012).` | Yes |
| 2026-12-25 | Shared (`beamer_common.py`): lists nested in a list item are kept as lists; the outer list is still flattened (user decision). Before, `_flatten_lists` used a non-greedy regex that closed the outer list at the first `\end{enumerate|itemize}`, i.e. the inner one, giving `\begin{itemize}.` mid-paragraph and a stray `\end{enumerate}` (LaTeX errors in `neuralGCM-TC/slides-mjo-v9`, last frame; user report). New depth-aware helper `_split_list_items` (`beamer_to_ams_spec.md` §4.6 step 7). **Regression test added**: fixture frame *Nested Lists* (three levels) and `_check_nested_lists`, run on both formats; fails on the pre-fix code in both. Verified: `slides-mjo-v9` compiles with 0 errors in AGU and AMS; old vs new output for 43 real decks × 2 formats differs in 15 decks, and the diffs inspected were nested lists, apart from `ENSO-SCS-CFSv2-maps/slides1.tex`, whose source has an unclosed frame | Yes |
| 2026-12-25 | Shared (`beamer_common.py`), from a `/code-review` of `a29bb32..HEAD` (§4.6 steps 6–7 of `beamer_to_ams_spec.md`): (1) text directly above a rebuilt float was joined onto its `%TC:ignore` line, commenting out the caption and `\end{figure}` (AMS); floats are now set off by a blank line. (2) A `\captionof{table}` beside a captionless figure or a bare `\includegraphics` was taken by the figure, so `\ref` gave a figure number; ownership is now decided in `_parse_figure_caption`, before the caption type is dropped. (3) A `\label` already in a captionless float ended up before the moved caption (`\ref` gave the section number); it now follows the caption. (4) Beamer list options (`[<+->]`, `[(a)]`) and `\item<...>` overlay specs are stripped from all lists. (5) No stray period after a nested list wrapped in `center`/`block`/a brace group, or after a float ending an item. **Regression tests added**: `check_caption_move_unit`, `check_nested_list_markup_unit`; both fail on the pre-fix code. Verified: a small deck with bugs 1–5 compiles with 0 errors in both formats (before: no PDF in AMS, 1 error in AGU); 41 real decks × 2 formats, 24 outputs changed, and the diffs inspected were float spacing and stray periods | Yes |
| 2026-12-28 | Multi-affiliation authors supported: `\inst{1,2}` → `\affil{1,2}`, numbers in deck order. Shared parser change (`_split_authors`, `_parse_inst_blocks`) and tests — see `beamer_to_ams_spec.md` sync log 2026-12-28. AGU-only: `_build_si_header` now writes braced superscripts (`$^{1,2}$`, was `$^1$`), since `$^1,2$` would raise only the first number | Yes |
| 2026-12-28 | Acknowledgments now counted (§4.10): they were inside the endmatter `%TC:ignore`, but AGU's publication-fees page lists them as included. `convert()` closes the region before `\acknowledgments` and reopens it after. PU guidance comment rewritten to the current rule, with the count command and citation caveat. New test `_check_agu_word_count` (what is counted, what is ignored, marker pairing); the acknowledgments and comment checks fail on the pre-fix code. Real decks, `texcount -sum`: `slides-mjo-v9` 4160→4200, `grl_slides` 2870→2949, `enso-global-temperature-slides-v11` 3456→3495, each by the length of its acknowledgments; the last also compiled and passed `extract_main.py` with the same count | Yes |
