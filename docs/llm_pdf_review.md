# Draft Comments on a PDF with a Language Model

This guide adds two buttons to a review. One drafts a comment on a PDF with a language model, and the
other collects the highlights that you made in the PDF.

The text of the PDF is sent to OpenAI. Check that you are allowed to share it first.

Earlier versions had a function called `llm_pdf_review`, which did this in one step. Configurations can
no longer call it, or `pdf_extract_text` and `pdf_extract_comments`. Instead, a few lines of your own
code read the PDF, and `llm_complete` writes the draft.

## 1. Install and set the key

```bash
pip install "referia[llm]"
export OPENAI_API_KEY="your-openai-key"
```

The key can also go in a `.env` file. See the [LLM guide](llm_integration.md).

## 2. Add the functions that read the PDF

Put this in `_compute/__init__.py`, in the folder that holds `_referia.yml`:

```python
from vongole import Spec
from vongole.candidates import candidate

from referia.util.text import pdf_extract_comments, pdf_extract_text


@candidate("pdf_text", Spec(
    inputs={"filename": "str", "directory": "str", "max_chars": "int"},
    outputs="str", effect="read-io"))
def pdf_text(filename, directory="", max_chars=30000):
    """The text of a PDF, cut to max_chars."""
    return pdf_extract_text(filename, directory=directory, max_chars=max_chars)


@candidate("pdf_highlights", Spec(
    inputs={"filename": "str", "directory": "str"},
    outputs="str", effect="read-io"))
def pdf_highlights(filename, directory=""):
    """The text highlighted in a PDF."""
    return pdf_extract_comments(filename, directory=directory, comment_types=["Highlight"])
```

## 3. Write the configuration

`theses.csv` needs a `Name` column and a `File` column, with the name of each PDF. The PDFs go in
`pdfs/`. This is `_referia.yml`:

```yaml
referia_config_version: 2
title: Thesis review

input:
  type: csv
  filename: theses.csv
  index: Name

output:
  type: csv
  filename: reviews.csv
  index: Name
  columns:
    - pdfText
    - generalComments
    - detailedComments

localfile:
  - directory: pdfs
    field: File
    name: Thesis

review:
  - type: Textarea
    field: generalComments
    args:
      description: General comments
  - type: PopulateButton
    field: _draft
    args:
      description: Draft comments
      target: generalComments
      compute:
        - function: pdf_text
          field: pdfText
          row_args:
            filename: File
          args:
            directory: pdfs
            max_chars: 30000
        - function: llm_complete
          field: generalComments
          row_args:
            text: pdfText
          args:
            model: gpt-4o-mini
            temperature: 0.3
            max_tokens: 300
            system_prompt: >-
              You are an expert academic reviewer. Give a concise, constructive comment on this
              text, in under 200 words. Cover clarity, structure and contribution.
  - type: Textarea
    field: detailedComments
    args:
      description: Detailed comments
  - type: PopulateButton
    field: _highlights
    args:
      description: Collect highlights
      target: detailedComments
      compute:
        function: pdf_highlights
        field: detailedComments
        row_args:
          filename: File
        args:
          directory: pdfs
  - type: SaveButton
```

## 4. Start the review

Your own functions are used only with the development profile:

```bash
referia serve --compute-profile development
```

## Good to know

- **Each press that calls the model costs money.** There is no spending limit in referia for these
  calls. Set one in your OpenAI account.
- **A comment that is already there is kept.** Empty the box first to get a new draft.
- **To ask for something else**, such as strengths or questions for a viva, change `system_prompt`.
- **`max_chars` limits how much is sent.** 30,000 characters is roughly 10 to 15 pages.
- **If the PDF is missing or has no text**, such as a scan, `pdf_text` gives nothing. The model is still
  called, so check that the file opens first.
- **Read and edit every draft.** A model can misread the text or invent details.
