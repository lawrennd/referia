# Migrating Your Thesis Review Config to Use LLM

## For: ~/OneDrive/referia/theses/examined/introduction/_referia.yml

This guide shows you exactly how to update your existing config to add LLM-powered auto-review.

## Before You Start

YAML can no longer call `pdf_extract_comments`, and it cannot call `llm_pdf_review`. They are
Python functions. A button that names one shows "Populate failed". So a script reads the PDFs
first, and your buttons work on the text it saves.

## Step 1: Read the PDFs into a Data File

`examples/thesis_llm_review_example.py` writes `chapter_text.csv`, with a row for each
candidate and columns such as `ch1_text` and `ch1_annotations`. Change its list of candidates,
first pages and chapters to match yours, then run it from the referia folder:

```bash
uv run python examples/thesis_llm_review_example.py prepare '$HOME/Documents/theses/examined'
```

Move `chapter_text.csv` beside your `_referia.yml`. If your config has an `allocation:`, add
the file as an entry under `additional:`, which joins it on by `Name`:

```yaml
additional:
  - type: csv
    index: Name
    filename: chapter_text.csv
    directory: .
```

Run the script again whenever a PDF changes. A button fills its field only if the field is
empty, so clear the field before you press its button again.

## Step 2: Create .env File

In `~/OneDrive/referia/theses/examined/introduction/` create a `.env` file:

```bash
# Copy the template
cp ~/lawrennd/referia/examples/env_template.txt ~/OneDrive/referia/theses/examined/introduction/.env

# Edit to add your actual API key
# Change: OPENAI_API_KEY=your-openai-key-here
# To:     OPENAI_API_KEY=sk-proj-QQkGE9P5o...  (your actual key)
```

## Step 3: Update Chapter Review Sections

For each chapter, you currently have a `PopulateButton` that calls `pdf_extract_comments` with
a `filename`, a `directory` and a `start_page`. Replace its `compute` with one of these.

### Option A: Draft Comments with the LLM

```yaml
- type: Textarea
  field: ch1GeneralComments
  args:
    description: "General (LLM-assisted)"
    layout:
      width: 800px

- type: PopulateButton
  args:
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
```

### Option B: Keep Your Annotations as Well

Add a second field and button, which copies the annotations the script read:

```yaml
- type: Textarea
  field: ch1DetailedComments
  args:
    description: "Annotations (from PDF)"
    layout:
      width: 800px

- type: PopulateButton
  args:
    target: ch1DetailedComments
    compute:
      field: ch1DetailedComments
      function: identity
      row_args:
        value: ch1_annotations
```

The script numbers pages from each chapter's first page (`Ch1FP`), so the page numbers match
the thesis.

## Step 4: Repeat for All Chapters

Apply the same pattern for:
- Abstract (lines 278-316)
- Acknowledgments (lines 272-336)
- Table of Contents (lines 318-361)
- Foreword, Prologue
- Chapter 1-12 (lines 363-901)
- Epilogue, References, Appendix, Index

Just change:
- `ch1` → `abstract`, `toc`, `ch2`, etc. in the config
- The chapters, first pages and filename pattern in the script

## Step 5: Test with One Chapter First

1. Start with just Chapter 1
2. Open referia with your modified config
3. Click the new "PopulateButton" 
4. Review the LLM-generated content
5. Edit and refine as needed
6. If satisfied, apply to other chapters

## Different Review Types for Different Chapters

Change `system_prompt` in each chapter's button. For a short overview of an introduction, use
`llm_summarise`:

```yaml
- type: PopulateButton
  args:
    target: ch1Summary
    compute:
      field: ch1Summary
      function: llm_summarise
      row_args:
        text: ch1_text
      args:
        max_tokens: 250
```

For very specific needs, say what to look for:

```yaml
- type: PopulateButton
  args:
    target: ch1GeneralComments
    compute:
      field: ch1GeneralComments
      function: llm_complete
      row_args:
        text: ch1_text
      args:
        max_tokens: 300
        system_prompt: |
          You are examining a PhD thesis introduction chapter. Focus on:
          1. Research question clarity and motivation
          2. Literature review comprehensiveness
          3. Contribution and novelty statement
          4. Chapter structure and flow
          Provide constructive feedback in under 200 words.
```

## Cost Estimates

For a typical thesis with 8 chapters:

- **First run**: ~$2-5 (generates all reviews)
- **Subsequent runs**: the same again, because calls from YAML are not cached
- **Per chapter**: $0.15-0.60 with gpt-4o-mini

## Workflow Recommendations

### First Time Setup (1-2 hours)
1. Modify config for Chapter 1 only
2. Test with one candidate
3. Review and refine prompts
4. Apply to all chapters

### Per Thesis Review (30 mins per thesis)
1. Click populate buttons for all chapters
2. LLM generates initial reviews (~2-3 minutes)
3. Read each chapter while editing LLM comments
4. Add your manual annotations to PDF
5. Run the script again, and copy your annotations with the buttons
6. Combine LLM + manual comments in final report

### Best Practice Workflow
1. **First pass**: LLM generates general comments
2. **Second pass**: You read and annotate PDF
3. **Third pass**: Run the script again, copy the annotations, combine with LLM text
4. **Final**: Edit and refine all comments

## Full Example for One Chapter

Here's a complete example for Chapter 1:

```yaml
# In review section:
- type: Markdown
  liquid: "### Chapter 1"
  args:
    layout:
      width: 800px

# General comments - LLM assisted
- type: Textarea
  field: ch1GeneralComments
  args:
    description: "General Comments (click button to draft)"
    layout:
      width: 800px

- type: PopulateButton
  args:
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

# Detailed comments - your PDF annotations
- type: Textarea
  field: ch1DetailedComments
  args:
    description: "Detailed Comments (from your PDF annotations)"
    layout:
      width: 800px

- type: PopulateButton
  args:
    target: ch1DetailedComments
    compute:
      field: ch1DetailedComments
      function: identity
      row_args:
        value: ch1_annotations
```

## Questions?

See full documentation in:
- `~/lawrennd/referia/docs/llm_pdf_review.md`
- `~/lawrennd/referia/examples/thesis_llm_review_example.yml`

## Quick Reference

| Current Function | Purpose | Replace With |
|-----------------|---------|--------------|
| `pdf_extract_comments` | Extract your manual PDF annotations | The script, then `identity` in the button |
| (none) | Auto-generate initial review | The script, then `llm_complete` in the button |

These are the review types of `llm_pdf_review`, in Python. In YAML, ask for the same thing in
`system_prompt`:

| Review Type | Use For | Output Length |
|-------------|---------|---------------|
| `summary` | Quick overview | ~150 words |
| `general` | Balanced review | ~200 words |
| `strengths` | Positive aspects | ~200 words |
| `weaknesses` | Areas to improve | ~200 words |
| `technical` | Detailed assessment | ~250 words |

