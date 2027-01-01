# referia


![Tests](https://github.com/lawrennd/referia/actions/workflows/python-tests.yml/badge.svg)

[![codecov](https://codecov.io/gh/lawrennd/referia/branch/main/graph/badge.svg?token=YOUR_CODECOV_TOKEN)](https://codecov.io/gh/lawrennd/referia)


The referia library provides tools for assisting with assessment, originally written as an aide for 2021 REF Assessment. The library builds on functionality provided in the [`lynguine`](https://github.com/lawrennd/lynguine/) data oriented architecture library. The main difference between the two is that functionality that is general for the flow-based model the code follows sits in `lynguine`. The `referia` code provides convenience functionality for ease of creation of reviewing software.

## Installation

```bash
pip install referia
```

`word_count`, `sentence_split`, `named_entities` and `text_summarizer` in `referia.util.text` also need a spaCy language model, which PyPI does not allow referia to install for you:

```bash
python -m spacy download en_core_web_sm
```

Or, when working from source:

```bash
uv sync --extra llm --group dev
```

Or, when installing into another project’s venv from GitHub:

```bash
pip install "referia[llm] @ git+https://github.com/lawrennd/referia.git"
```

The optional `llm` extra pulls in LangChain and the OpenAI/Anthropic
clients used by topic naming, extract, and related populate actions. Without
it, those widgets fail with `LangChain is not installed`. For a docs-only
or non-LLM checkout, omit the extra (`uv sync --group dev` / `pip install referia`).

## Quick start

All review configuration lives in a YAML file, conventionally named `_referia.yml`, placed alongside your data files. Once that file exists you have two ways to run a review session.

### Web interface

The reviewing was originally done in a Jupyter notebook interface (see below). But a client/server set up is now available that allows reviewing through a browser interface directly.

```bash
referia serve --directory path/to/review --config _referia.yml
```

Open the printed URL (default `http://127.0.0.1:8000`) in any browser. The interface shows a two-column layout: a viewer panel on the left (document content, instructions, templates) and a review form on the right. Navigating between records, editing fields, and saving are all live — no page reloads.

Options:

| Flag | Default | Description |
|---|---|---|
| `--config FILE` | `_referia.yml` | Config filename inside `--directory`. |
| `--directory DIR` | `.` (cwd) | Directory containing the config and data files. |
| `--host HOST` | `127.0.0.1` | Network interface to bind. Other machines can reach it only with `--insecure-no-auth`. |
| `--port PORT` | `8000` | TCP port to listen on. |
| `--insecure-no-auth` | off | Allow a `--host` that other machines can reach. |

The server has no authentication: anyone who can connect can read and change the reviews. It therefore refuses to start on an address that other machines can reach. To share a review, keep the default host and put an authenticating reverse proxy in front of it. `--insecure-no-auth` turns the check off and logs a warning.

To serve every `_referia.yml` found under a root directory at once, use root-server mode:

```bash
referia serve --root ~/referia/
```

Each config is then reachable at its relative path (e.g. `http://127.0.0.1:8000/reports/review/`). A catalog root can own `due` / `event` / `notes` in tall scores and expose sibling **Today** (`/today/`) and **Year** (`/year/`) views; see the Sphinx guide *Catalog schedule, Today, and Year*.

#### Editing data files while the server runs

Scripts may write a review's input or output files while `referia serve` is running. The server records each data file's modification time, size and content hash when it loads, and checks them again on every page load and on every Save:

- **Page loads.** If the files changed and you have no unsaved edits, the server reloads them, so the form shows the new values.
- **Save.** If the files changed since they were loaded, Save reloads them first. It then re-applies only the cells you edited in the browser, and writes the result. Rows and columns you did not touch keep the values on disk. The status line reads *Saved (merged with changes made to the files outside this page)*.
- **Same cell edited in both places.** Your value from the browser is kept, and the status line lists the cells whose disk values were overwritten. A cell you edited in a row that has since been removed from the file is listed as not saved.
- **Stores without one row per key.** For series stores, which have a repeated index, cell-level merging is not possible. If you edited one, the browser's copy of the whole store is kept and reported. Otherwise the disk copy is kept.

Touching a file without changing its contents does not count as a change.

### Jupyter notebook interface

The original notebook interface is still supported. Add a notebook to your review directory and instantiate a `Reviewer`:

```python
from referia import Reviewer
r = Reviewer("_referia.yml", ".")
r.display()
```

### Linting and migrating configs

```bash
referia check --root path/to/reviews
referia migrate --root path/to/reviews --stamp-only          # dry-run
referia migrate --root path/to/reviews --stamp-only --write  # insert version only
referia migrate --root path/to/reviews --write               # rewrite v1 keys → v2
```

`check` reports YAML parse errors and config **dialect** (v1 convenience keys vs v2 canonical), and warns about computes in the wrong place and `localpdf` entries that are not PDFs. `migrate` is dry-run unless you pass `--write`. Stamp-only inserts `referia_config_version` without rewriting keys; full migrate rewrites `allocation`/`scores`/`scorer` into `input`/`output`/`review`. Use `--format json` on `check` for machine-readable output.

## Configuration reference

All behaviour is controlled by `_referia.yml`. Prefer the canonical dialect and declare a version:

```yaml
referia_config_version: 2
```

Supported generations: **1** (convenience keys such as `allocation` / `scores` / `scorer`, normalised in memory on load) and **2** (canonical `input` / `output` / `review`). When `strict_columns` is omitted, v1 defaults to permissive and v2 to strict; an explicit value always wins. See the Sphinx guide *Config dialects and versioning* for the full mapping and CLI details.

The top-level keys are:

### `input`

Source data for the items being assessed (Excel, CSV, etc.). Passed directly to the lynguine data layer.

### `viewer`

Content rendered in the left-hand panel of the web interface (or above the form in the notebook). Supports Liquid templates evaluated against the current record.

```yaml
viewer:
  - liquid: "## {{ Name }}: {{ Title }}"
  - display: "**Submitted:** {{ SubmissionDate }}"
```

### `review`

Widget specifications for the review form. Supports sliders, text areas, dropdowns, checkboxes, and more.

```yaml
review:
  - field: Score
    type: IntSlider
    args:
      min: 1
      max: 10
      step: 1
    description: "Overall score"
  - field: Comments
    type: Textarea
    description: "Reviewer comments"
```

### `inherit`

Optional parent config. Referia always ignores parent `compute` and `review` unless the child lists them in `inherit.reuse` (catalog Today/Year views). `ignore: [viewer]` keeps child chrome. Directory discovery bind and `exclude` are lynguine (inherited glob sources, `today/**`).

### `compute`

Fields filled in automatically. Supports LLM calls, date/timestamp generation, and arbitrary Python functions evaluated against the current record.

### `output`

How annotation data is persisted (Excel, CSV, etc.).

### `localfile`

Files to show next to the review form, of any type. Name each file with a column (`field`), a fixed name (`file`) or a template (`liquid`).

```yaml
localfile:
  - directory: ../files
    field: ReportFile
    name: report
  - directory: ../files
    file: guidance.html
```

`referia serve` shows PDFs, images, HTML and text in the page, and gives a download link for other types. Scripts, forms and links that open a new tab do not work in HTML files. The notebook opens each file in its usual program. See the Sphinx guide *Showing Local Documents*.

### `localpdf`

Like `localfile`, but for PDFs only. Other files are still shown, with a warning, but a later release will stop showing them. Move those entries to `localfile`, except any with a `fetch` block, which only `localpdf` supports.

### `editpdf`

PDFs to copy and open for annotation. Supports page-range extraction driven by data columns.

```yaml
editpdf:
  field: ThesisFilename
  sourcedirectory: ./submissions
  storedirectory: ./annotated
  pages:
    first: StartPage
    last: EndPage
```

In `referia serve`, opening an `editpdf` document extracts pages `first` to `last` into `storedirectory` with pdftk and serves that copy. Relative directories resolve against the config file's directory. An existing copy is served as is (annotations included) while its page count matches the range. When the range changes, or an earlier run stored the whole PDF, the copy is rebuilt. If the rebuild fails, the existing copy is kept. While either range field is empty, the source PDF is shown and nothing is extracted. Editing a field that a PDF entry depends on (its `field`, `visible_if`, or the `pages` range fields) re-renders the Documents panel at once, so the new range shows without Save or a page reload.

### `urls`

URLs to open in a browser alongside the review form.

### `documents`

Word documents (or emails) generated from the review data using Liquid templates — useful for feedback letters and reports.

### `summary_documents`

Like `documents`, but generated across all records rather than per-record. Useful for summary reports across a full review round.

### `scored`

Specification for counting completed reviews (used to display progress).

### `series`

Annotation data with a sub-index (e.g. time series of assessments for the same item).

## Package examples

Runnable demos under `examples/` open with the same CLI:

```bash
uv run referia serve --directory examples/overview_inline_list
uv run referia serve --directory examples/topic_scatter_click
uv run referia serve --directory examples/numeric_scoring
# subject_grain_uq: bake scores first — see its README
```

See `examples/README.md` for the full inventory (serveable demos vs LLM
snippets). Sphinx mirrors that map in `docs/examples/index.rst`.

