# LLM-Powered PDF Review for Thesis Assessment

## Overview

Referia can draft comments on a thesis chapter, or any PDF, with an LLM. This is useful for:

- **Thesis examiners**: draft initial chapter comments
- **Document reviewers**: quick summaries and assessments
- **Batch processing**: work through several chapters or documents

There are two ways to do it:

| | Reads the PDF | Calls the LLM |
|---|---|---|
| **Buttons in a review** | A Python script, run beforehand | `llm_complete` or `llm_summarise`, named in YAML |
| **Python only** | `llm_pdf_review` or `llm_custom_query` | The same function |

`llm_pdf_review`, `llm_custom_query`, `pdf_extract_text` and `pdf_extract_comments` are
Python functions. **YAML cannot call them.** A `function:` entry can name only functions from
lynguine and vongole. If it names one of these four, its button shows "Populate failed", and
the server log says that the function is not available.

## Quick Start: Buttons in a Review

### 1. Installation

```bash
# Install LLM dependencies
cd referia
uv sync --extra llm --group dev
```

### 2. API Key Setup

Create a `.env` file in your project directory:

```bash
OPENAI_API_KEY=your-openai-key-here
```

The `llm_*` functions that YAML can call use OpenAI. For Anthropic models, call the LLM from
Python.

### 3. Read the PDFs into a Data File

```python
import pandas as pd
from referia.util.text import pdf_extract_comments, pdf_extract_text

directory = "$HOME/Documents/theses/examined"
data = pd.DataFrame(index=pd.Index(["Smith_J", "Jones_M"], name="Name"))

data["ch1_text"] = [
    pdf_extract_text(f"{name}_thesis_ch1.pdf", directory=directory, max_chars=30000)
    for name in data.index
]
data["ch1_annotations"] = [
    pdf_extract_comments(
        f"{name}_thesis_ch1.pdf",
        directory=directory,
        comment_types=["Highlight", "FreeText"],
    )
    for name in data.index
]
data.to_csv("chapter_text.csv")
```

Run it again if a PDF changes. `examples/thesis_llm_review_example.py` does this for several
chapters.

### 4. Add Buttons to Your Review

In the `_referia.yml` beside `chapter_text.csv`:

```yaml
referia_config_version: 2

input:
  type: csv
  index: Name
  filename: chapter_text.csv
  directory: .

output:
  type: excel
  index: Name
  sheet: Candidates
  filename: thesis_review.xlsx
  directory: .
  columns:
    - ch1GeneralComments
    - ch1DetailedComments

review:
  - type: Textarea
    field: ch1GeneralComments
    args:
      description: "General Comments"

  # The LLM drafts a comment from the chapter's text
  - type: PopulateButton
    args:
      description: "Draft general comments"
      target: ch1GeneralComments
      compute:
        field: ch1GeneralComments
        function: llm_complete
        row_args:
          text: ch1_text
        args:
          model: gpt-4o-mini
          temperature: 0.3
          max_tokens: 300
          system_prompt: |
            You are an expert academic reviewer. Provide a concise, constructive
            general comment on the following text. Focus on clarity, structure,
            and key contributions. Keep your response under 200 words.

  - type: Textarea
    field: ch1DetailedComments
    args:
      description: "Annotations"

  # Copies the annotations read from the PDF
  - type: PopulateButton
    args:
      description: "Copy annotations"
      target: ch1DetailedComments
      compute:
        field: ch1DetailedComments
        function: identity
        row_args:
          value: ch1_annotations

  - type: SaveButton
```

A button fills its field only if the field is empty, so it does not replace your edits. To
fill it again, clear the field first. Each time an LLM button fills a field is a paid call.

## More Buttons

These use the `ch1_text` column from the example above.

### Summaries

```yaml
- type: PopulateButton
  args:
    description: "Draft summary"
    target: ch1Summary
    compute:
      field: ch1Summary
      function: llm_summarise
      row_args:
        text: ch1_text
      args:
        max_tokens: 250
```

### Other Kinds of Review

Change `system_prompt`. For a methodology chapter, for example:

```yaml
- type: PopulateButton
  args:
    description: "Draft methodology review"
    target: ch3GeneralComments
    compute:
      field: ch3GeneralComments
      function: llm_complete
      row_args:
        text: ch3_text
      args:
        max_tokens: 300
        system_prompt: |
          You are an expert in statistical methodology. Review this chapter focusing on:
          1. Appropriateness of statistical methods
          2. Sample size justification
          3. Handling of confounding variables
          4. Validity of statistical conclusions
          Provide specific, actionable feedback in under 200 words.
```

To draft several kinds of comment on one chapter, give each its own field and button.

### Questions Typed by the Reviewer

`view_args` can join the chapter and a question into one prompt. `refresh: true` lets the
button replace the last answer:

```yaml
- type: Textarea
  field: ch1Question
  args:
    description: "Ask a question about Chapter 1"

- type: Textarea
  field: ch1Answer
  args:
    description: "Answer"

- type: PopulateButton
  args:
    description: "Ask"
    target: ch1Answer
    compute:
      field: ch1Answer
      function: llm_complete
      refresh: true
      view_args:
        text:
          liquid: "{{ ch1_text }}\n\nQuestion: {{ ch1Question }}"
      args:
        system_prompt: "Answer the question about this thesis chapter."
```

See the [LLM Integration Guide](llm_integration.md) for the other functions YAML can call.

## Python Functions

### `pdf_extract_text`

Extracts plain text from a PDF file.

**Parameters:**
- `filename` (str): PDF filename
- `directory` (str): Directory containing the PDF
- `start_page` (int, optional): First page, counted from the first page of the file
- `end_page` (int, optional): Last page, counted in the same way
- `max_chars` (int, optional): Maximum characters to extract

```python
from referia.util.text import pdf_extract_text

text = pdf_extract_text(
    "Smith_J_thesis_ch1.pdf",
    directory="$HOME/Documents/theses/examined",
    max_chars=50000,
)
```

### `pdf_extract_comments`

Extracts the annotations from a PDF file.

**Parameters:**
- `filename` (str): PDF filename
- `directory` (str): Directory containing the PDF
- `start_page` (int): The number to give the file's first page (default: 1)
- `comment_types` (list): `"Highlight"`, `"FreeText"` or both (default: `["Highlight"]`)

### `llm_pdf_review`

Extracts the text of a PDF and generates a review of it.

**Parameters:**
- `filename` (str): PDF filename to review
- `directory` (str): Directory containing the PDF
- `review_type` (str): Type of review (see below)
- `max_chars` (int): Max characters to extract (default: 30000)
- `model` (str): LLM model to use (default: gpt-4o-mini)
- `temperature` (float): Sampling temperature (default: 0.3)
- `system_prompt` (str, optional): Custom system prompt, used instead of `review_type`

It has no page range. Use `llm_custom_query` for part of a document.

**Review Types:**

| Type | Purpose | Word Limit |
|------|---------|------------|
| `general` | Balanced, constructive general comments | ~200 words |
| `strengths` | Focus on positive aspects and contributions | ~200 words |
| `weaknesses` | Constructive areas for improvement | ~200 words |
| `technical` | Detailed technical/methodological assessment | ~250 words |
| `summary` | Concise summary of key points | ~150 words |
| `questions` | Viva-style questions for examining understanding | ~150 words |

`llm_pdf_review` and `llm_custom_query` come from a `Compute` object:

```python
from referia.assess.compute import Compute

helpers = {f["name"]: f["function"] for f in Compute({"input": {}})._llm_functions_list()}
llm_pdf_review = helpers["llm_pdf_review"]

review = llm_pdf_review(
    "Smith_J_thesis_ch1.pdf",
    directory="$HOME/Documents/theses/examined",
    review_type="general",
)
```

### `llm_custom_query`

Answers a question about a PDF, or about some of its pages.

**Parameters:**
- `custom_prompt` (str): The question
- `filename` (str): PDF filename
- `start_page`, `end_page` (int, optional): Pages to read, as for `pdf_extract_text`
- `directory` (str): Directory containing the PDF
- `max_chars` (int): Max characters to extract (default: 50000)
- `model`, `temperature`, `system_prompt`: as for `llm_pdf_review` (default temperature: 0.7)

```python
llm_custom_query = helpers["llm_custom_query"]

answer = llm_custom_query(
    "What are the main claims, and how well are they supported?",
    "Smith_J_thesis_ch1.pdf",
    start_page=1,
    end_page=15,
    directory="$HOME/Documents/theses/examined",
)
```

## Cost Management

### Estimated Costs (using gpt-4o-mini)

- **Short chapter** (~10 pages): $0.15 - $0.30
- **Medium chapter** (~20 pages): $0.30 - $0.60
- **Long chapter** (~30 pages): $0.60 - $1.00

### Cost Control Features

1. **Context Limits**: Use `max_chars` when reading the PDF to limit the text sent
2. **Model Choice**: Use `gpt-4o-mini` for cost-effective reviews
3. **Caching and budget, for calls from Python only**: set them before the first call

```python
from referia.util.llm import get_llm_manager

get_llm_manager({"cache_enabled": True, "budget_per_run": 5.00})
```

Functions called from YAML do not use referia's cache or budget, and the `llm:` section of a
configuration does not change them. To limit what they spend, set a limit with the provider.

## Best Practices

### 1. Start with Summaries

Begin with summaries to get oriented: `llm_summarise` in YAML, or `review_type="summary"` in
Python. Then move to a general review, and a technical one if the chapter needs it.

### 2. Combine LLM and Manual Review

Use LLM for initial comments, then:
- Review and edit the LLM output
- Add your own annotations using PDF tools
- Run the script again to read your annotations

### 3. Handle Long Chapters

`max_chars=30000` keeps about the first 10-15 pages. To cover a longer chapter, read it in
sections, each into its own column:

```python
data["ch1_part1"] = [
    pdf_extract_text(f"{name}_thesis_ch1.pdf", directory=directory, start_page=1, end_page=15)
    for name in data.index
]
data["ch1_part2"] = [
    pdf_extract_text(f"{name}_thesis_ch1.pdf", directory=directory, start_page=16)
    for name in data.index
]
```

Then give each section its own field and button. To do it all in Python, pass `start_page`
and `end_page` to `llm_custom_query`. `llm_pdf_review` does not take a page range.

### 4. Iterative Refinement

1. Click the button to draft general comments
2. Edit and refine the LLM output
3. Add specific annotations to the PDF
4. Run the script again and reload the review
5. Clear the annotations field, and click the button that copies them

### 5. Quality Control

**Remember**: LLM output is a starting point, not the final review.

✅ **Do:**
- Review and edit all LLM-generated content
- Check for factual accuracy
- Verify specific page references
- Add your expert judgment
- Combine with manual annotations

❌ **Don't:**
- Use LLM output verbatim without review
- Rely on LLM for numerical accuracy
- Skip manual verification
- Forget to check against actual content

## Troubleshooting

### API Key Issues

**Error**: "Authentication failed"

**Solution**:
```bash
# Check your .env file exists
ls -la .env

# Verify the key is set
cat .env | grep API_KEY

# Make sure there are no quotes around the key in .env
# Good: OPENAI_API_KEY=sk-proj-...
# Bad:  OPENAI_API_KEY="sk-proj-..."
```

### Function Not Available

**Error**: "Populate failed. See server log.", and in the log "Function 'llm_pdf_review' is not
available"

**Solution**: YAML cannot call that function. Read the PDF with a script first, as in the
Quick Start, and use `llm_complete` or `llm_summarise` in the button.

### PDF Not Found

**Warning**: "File: ... is missing in pdf_extract_text". The text is then empty.

**Solution**:
- Verify the PDF path is correct
- Check directory expansion (use `$HOME` not `~`)
- Verify file naming matches the pattern

### Budget Exceeded

**Error**: "Budget exceeded"

This comes only from calls made in Python.

**Solution**: pass a higher `budget_per_run` to `get_llm_manager`, before the first call, or
send less text with a lower `max_chars`.

### Rate Limits

**Error**: "Rate limit exceeded"

**Solution**: Requests are retried automatically. If it persists:
- Wait a few minutes
- Check your API tier/limits
- For calls from Python, consider caching

## Examples

Primary learning path: serveable package demos under `examples/`
(`uv run referia serve --directory examples/<name>`). See
`examples/README.md` and `docs/examples/index.rst`.

LLM / thesis files below are **snippets** (copy into a real review
directory with data and PDFs, then serve that directory):

- `examples/thesis_llm_review_example.yml` — buttons that call `llm_complete`, `llm_summarise` and `identity`
- `examples/thesis_llm_review_example.py` — reads the PDFs for that file, or reviews them from Python
- `examples/llm_integration_example.yml` — general LLM compute snippets
- `examples/llm_usage_example.py` — optional Python API illustration
- `examples/env_template.txt` — API key template (`cp` to package-root `.env`)

## Related Documentation

- [LLM Integration Guide](llm_integration.md) - Full LLM capabilities
- [Compute Framework](usage/compute.rst) - Understanding compute functions
- [CIP-0006](../cip/cip0006.md) - LLM integration design document

## Feedback and Contributions

This is a new feature! Please share:
- Use cases and workflows
- Suggested review types
- System prompt improvements
- Bug reports and feature requests

