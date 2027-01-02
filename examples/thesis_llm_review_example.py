#!/usr/bin/env python
"""
Example: LLM-assisted thesis review from Python

``pdf_extract_text``, ``pdf_extract_comments``, ``llm_pdf_review`` and
``llm_custom_query`` are Python functions. A ``function:`` entry in YAML cannot
name them. This script shows the two ways to use them:

1. ``prepare`` reads each chapter's text and PDF annotations into
   ``chapter_text.csv``. ``thesis_llm_review_example.yml`` reads that file, and
   its buttons work on the columns with functions that YAML can call.
2. ``review`` calls the LLM from Python and prints the results.

Usage:

    uv run python examples/thesis_llm_review_example.py prepare PDF_DIRECTORY
    uv run python examples/thesis_llm_review_example.py review PDF_DIRECTORY

``prepare`` makes no LLM calls. ``review`` needs the LLM dependencies
(``uv sync --extra llm --group dev``) and an API key (see
``examples/env_template.txt``), and its calls are paid for.

See examples/README.md. This script is not a serveable demo.
"""

import argparse

import pandas as pd

from referia.assess.compute import Compute
from referia.util.llm import get_llm_manager
from referia.util.text import pdf_extract_comments, pdf_extract_text

# One row per candidate. Ch1FP is the page of the thesis that chapter 1 starts on.
# It turns page numbers in the chapter's PDF into page numbers in the thesis.
CANDIDATES = pd.DataFrame(
    {
        "Ch1FP": [1, 1],
        "Ch2FP": [15, 20],
        "Ch3FP": [40, 52],
    },
    index=pd.Index(["Smith_J", "Jones_M"], name="Name"),
)
CHAPTERS = [1, 2, 3]

LLM_SETTINGS = {
    "default_provider": "openai",
    "default_model": "gpt-4o-mini",
    "cache_enabled": True,
    "budget_per_run": 1.00,
}


def prepare(directory, output="chapter_text.csv"):
    """Write each chapter's text and annotations to *output*, one row per candidate."""
    data = CANDIDATES.copy()
    for chapter in CHAPTERS:
        files = [f"{name}_thesis_ch{chapter}.pdf" for name in data.index]
        data[f"ch{chapter}_text"] = [
            pdf_extract_text(file, directory=directory, max_chars=30000) for file in files
        ]
        data[f"ch{chapter}_annotations"] = [
            pdf_extract_comments(
                file,
                directory=directory,
                start_page=first_page,
                comment_types=["Highlight", "FreeText"],
            )
            for file, first_page in zip(files, data[f"Ch{chapter}FP"])
        ]
    data.to_csv(output)
    print(f"Wrote {output}")


def review(directory):
    """Print LLM reviews of each candidate's first chapter."""
    # The first call sets the cache and budget for every later one in this process.
    manager = get_llm_manager(LLM_SETTINGS)

    helpers = {f["name"]: f["function"] for f in Compute({"input": {}})._llm_functions_list()}
    llm_pdf_review = helpers["llm_pdf_review"]
    llm_custom_query = helpers["llm_custom_query"]

    for name in CANDIDATES.index:
        filename = f"{name}_thesis_ch1.pdf"
        reviews = {
            "General": llm_pdf_review(filename, directory=directory, review_type="general"),
            "Strengths": llm_pdf_review(filename, directory=directory, review_type="strengths"),
            "Introduction": llm_pdf_review(
                filename,
                directory=directory,
                system_prompt=(
                    "You are reviewing a thesis introduction. Comment on the clarity of the "
                    "research question, the literature review and the statement of "
                    "contribution, in under 150 words."
                ),
            ),
            # llm_custom_query takes a page range. llm_pdf_review does not.
            "First 15 pages": llm_custom_query(
                "What are the main claims, and how well are they supported?",
                filename,
                start_page=1,
                end_page=15,
                directory=directory,
            ),
        }
        print(f"\n=== {name} ===")
        for title, text in reviews.items():
            print(f"\n{title}:\n{text}")

    summary = manager.get_cost_summary()
    print(f"\nCalls: {summary['total_calls']}, estimated cost: ${summary['total_cost']:.4f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="LLM-assisted thesis review from Python")
    parser.add_argument("action", choices=["prepare", "review"])
    parser.add_argument("directory", help="folder that holds the chapter PDFs")
    arguments = parser.parse_args()
    {"prepare": prepare, "review": review}[arguments.action](arguments.directory)
