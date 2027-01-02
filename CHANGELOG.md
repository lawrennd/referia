# Changelog

All notable user-facing changes to referia are recorded here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] — date to be set

The first release since March 2022. referia now has a web interface, can run a chain of
stages from the command line, and can call large language models. Most of the package has
been rewritten, so this lists what matters to someone upgrading, and not every change.

There are two lists of breaking changes: one for people who have 0.1.0 from PyPI, and one
for people who have been installing from GitHub.

### Breaking: coming from 0.1.0

- **Python 3.12 or later** is required. 0.1.0 accepted 3.6.
- **Data loading and saving moved to [lynguine](https://github.com/lawrennd/lynguine)**,
  which is installed with referia. `referia.access`, `referia.address`, `referia.fake` and
  `referia.log` are gone.
- **`referia.assess` and `referia.config` are packages with new contents.** In a notebook,
  use `referia.data.Data()` and `referia.display.Scorer()`, which load `_referia.yml` from
  the current folder as before. `referia.assess.Data` is gone.
- **Configurations have a version.** Files with `allocation`, `scores` and `scorer` still
  load, and are read as version 1. New files should use `input`, `output` and `review`, with
  `referia_config_version: 2`. `referia migrate` converts them. Version 2 is strict about
  which columns a file has, unless it sets `strict_columns: false`
  ([CIP-000F](cip/cip000F.md)).

### Breaking: coming from a GitHub install

- **Computes in a configuration can call only registered functions**
  ([CIP-0028](cip/cip0028.md)). These come from lynguine and vongole.
  - `liquid` is now `render_liquid`.
  - `llm_pdf_review`, `pdf_extract_text` and `pdf_extract_comments` can no longer be called
    from a configuration.
  - LLM functions go straight to OpenAI. The `llm:` section no longer affects them, so
    `default_provider`, `default_model`, the cache and **`budget_per_run` do nothing** for a
    configuration. Set a spending limit in your OpenAI account.
  - To use your own functions, put them in `_compute/` and start referia with
    `--compute-profile development`.
- **`referia serve` refuses a `--host` that other machines can reach**, because it has no
  authentication. Use an authenticating proxy, or pass `--insecure-no-auth`
  ([CIP-0038](cip/cip0038.md)).
- **Opening a record runs the top-level `compute:` for it.** Before, only the first record was
  done. Blank fields such as dates are now filled in when a record is opened, and the next Save
  writes them ([CIP-0044](cip/cip0044.md)).
- **`referia run` works out `refresh: true` and `memo: inputs` entries for every record**, in
  any page layout. It used to do only the first, except in an `inline_list`, so changes to other
  records were missed.
- **Results whose input is now empty are cleared** by a run or a populate button, if the stage's
  own check marked the row. A row that only a person ticked is kept, with a warning.
- **Large "all" buttons ask first** if they use an outside service, do not say what they affect
  or replace results. Set `confirm: false` in the button's `args` to turn this off.
- **Dates and times are in UTC.** This covers `today`, and new `_created` and `_modified` values.
  Values already stored are not changed.
- **Document distances need the `distance` extra.** Without it they now raise an error. They used
  to return zeros, which could replace good results.
- **The spaCy language model is not installed by pip.** `word_count`, `sentence_split`,
  `named_entities` and `text_summarizer` in `referia.util.text` say how to install it.
- **Scripts, forms and new-tab links no longer work in HTML files shown beside a review.**
- **Cached LLM replies from earlier versions are ignored**, so `LLMManager` makes those calls again
  once.
- **`pdf_extract_text` returns only the pages asked for.** It used to ignore `start_page` and
  `end_page`, so `llm_custom_query` sent the whole document. Pages count from the start of the PDF
  file, not by the numbers printed in it. Answers already saved stay until you refresh them.
- **Poetry is replaced by uv** for working on referia itself.

### Deprecated

- **`localpdf` for files that are not PDFs.** They are still shown, with a warning, but a later
  release will stop showing them. Use `localfile` ([CIP-0047](cip/cip0047.md)).

### Added

**Reviewing in a browser**

- **`referia serve`** shows a review as a web page, without Jupyter
  ([CIP-000B](cip/cip000B.md)). `--root` serves every review under a folder
  ([CIP-000C](cip/cip000C.md)), and `--urls permalink` serves the pages of a Jekyll study
  ([CIP-0022](cip/cip0022.md)).
- **Lists of records on one page** with `display: layout: inline_list`, with filters, sorting and
  paging ([CIP-0010](cip/cip0010.md), [CIP-0020](cip/cip0020.md)). Filters can find rows where a
  field is filled or empty ([CIP-002C](cip/cip002C.md)).
- **Save merges changes made to the files elsewhere**, and lists any cell that was changed in both
  places.
- **Local files beside the form** with `localfile`: PDFs, images, HTML and text are shown in the
  page, and others are download links. A missing PDF can be fetched when its box is opened.
- **Redacted PDFs** with `redactpdf`, from a list of terms that the reviewer can edit
  ([CIP-0025](cip/cip0025.md)).
- **Interactive figures** that are linked to fields in the form
  ([CIP-0011](cip/cip0011.md)).
- **Schedules** with Today and Year views ([CIP-001C](cip/cip001C.md)).

**Working with language models**

- **LLM functions in a configuration**, such as `llm_summarise`, `llm_classify` and `llm_extract`.
  They use OpenAI models. Install `referia[llm]` ([CIP-0006](cip/cip0006.md)). From Python,
  `LLMManager` also works with Anthropic.
- **Buttons that fill every row**, several at a time, with progress and Pause
  ([CIP-0021](cip/cip0021.md), [CIP-002B](cip/cip002B.md)).

**Running a study**

- **`referia run`** runs a chain of stages in order. `--dry-run` shows what it would do and how
  many rows would call an outside service ([CIP-002D](cip/cip002D.md)). `referia stop` stops it
  ([CIP-0031](cip/cip0031.md)).
- **Run records, snapshots and checks** ([CIP-0030](cip/cip0030.md)). Each run records its
  settings, versions and row counts, and copies existing results first. Checks can stop a run
  whose results look wrong. See `referia provenance` and `referia snapshot`.
- **Variants** rerun a study with different settings, and share what has not changed
  ([CIP-002F](cip/cip002F.md)). `referia variants` lists them.
- **`referia status`** and a pipeline page show which results are ready or out of date
  ([CIP-0045](cip/cip0045.md)).
- **`referia choices`** checks a file that lists the choices in a multiverse analysis
  ([CIP-0023](cip/cip0023.md)).
- **A date for each run**, so that it can be repeated with `--run-date`
  ([CIP-0046](cip/cip0046.md)).

**Configurations**

- **`referia check`** finds errors in configurations, and warns about computes in the wrong place.
  **`referia migrate`** updates old ones.
- **`store_status: true`** shows the state of a stage's files. It replaces a pre-compute that calls
  `named_store_status`, which gives an empty result.

### Fixed

- With `series: true`, columns whose names are already valid variable names, such as `mark`, are no
  longer dropped from `entries`.
- `<field>_created` is no longer overwritten on each change to a web page. Times already
  overwritten cannot be recovered from the output file.
- Clearing a number box no longer breaks the page.
- A run preview counts outside services named in `function_args`, and names functions that do not
  say what they affect.

### Security

- File names and web addresses no longer reach a shell when the notebook opens them. A file named
  to contain a command could run it.
- Scripts in HTML and SVG files shown beside a review can no longer read or change it.
- The LLM cache no longer loads pickled data, which could run code if someone had changed the cache
  folder.

### Known limitations

- referia does not limit what a configuration spends on a model. `referia run --dry-run` shows how
  many rows would call one.
- `referia serve` has no login. Everyone who can reach it shares the same unsaved edits and filters.
- `referia[llm]` installs `orjson` through LangChain. It had open security reports with no fixed
  release in December 2026.
- On a web page, an `editpdf` file with the right number of pages is not rebuilt if its page range
  moves.
- On an `inline_list` page, a filled row's details and summary can stay out of date after a button
  fills every row. Reload the page to see them.

### Upgrade

1. Install Python 3.12 or later, then run `pip install -U referia`. Add extras as needed, for
   example `referia[llm,distance]`.
2. If you use the spaCy functions, run `python -m spacy download en_core_web_sm`.
3. Run `referia check --root .` in your reviews, and fix what it reports.
4. To mark old files with their version, run `referia migrate --root . --stamp-only`. It only shows
   the changes until you add `--write`.

[Unreleased]: https://github.com/lawrennd/referia/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/lawrennd/referia/compare/v0.1.0...v0.2.0
