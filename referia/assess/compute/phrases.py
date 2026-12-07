"""Dialogue phrase helpers — thin wrappers over vongole CIP-0006 Wave 2.

Restricted YAML resolves ``llm_extract_phrases`` and
``segment_dialogue_units`` via vongole admissions. This module keeps
referia import paths, LLMManager defaults, and local façades
(``split_paragraph_units``, ``audit_unit_anonymisation``).
"""

from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

from lynguine.access.documents.segment import document_segment
from vongole.functions import phrases as _vphrases
from vongole.functions.phrases import (  # noqa: F401 — re-export
    _blank,
    as_kinds as _as_kinds,
    dialogue_doc_id,
    parse_extraction_payload,
    quote_support,
    stamp_dialogue_doc_ids,
    word_count_phrase,
)

from ...exceptions import ComputeError

__all__ = [
    "parse_extraction_payload",
    "llm_extract_phrases",
    "word_count_phrase",
    "quote_support",
    "dialogue_doc_id",
    "stamp_dialogue_doc_ids",
    "segment_dialogue_units",
    "split_paragraph_units",
    "audit_unit_anonymisation",
]


def _call_client(client: Any, **kwargs) -> str:
    """Injected LLMManager / stub ``.call`` for grounds and legacy callers."""
    if client is None:
        from ...util.llm import get_llm_manager

        client = get_llm_manager()
    if hasattr(client, "call"):
        return client.call(**kwargs)
    raise ComputeError(
        "llm client has no call(). Inject LLMManager or a stub."
    )


def llm_extract_phrases(
    text: str,
    *,
    prompt_template: str,
    kinds: Sequence[str] | str,
    chunk_id: Any = None,
    doc_id: Any = None,
    participant_id: Any = None,
    round: Any = None,
    filename: Any = None,
    format: Any = None,
    extract_text: Any = None,
    context: Any = None,
    quote_support_threshold: float = 0.0,
    model: str = "gpt-4o-mini",
    min_words: int = 3,
    max_words: int = 10,
    max_items: int = 8,
    sentinels: Mapping[str, str] | None = None,
    temperature: float = 0.2,
    system_prompt: str | None = None,
    client: Any = None,
    complete: Any = None,
    **kwargs: Any,
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Extract short phrases; default client is referia ``LLMManager``."""
    # Validate before resolving the default manager (avoids diskcache / API setup
    # on trivial ValueError paths covered by unit tests).
    if not prompt_template or not str(prompt_template).strip():
        raise ValueError(
            "llm_extract_phrases requires prompt_template from constants or args."
        )
    if kinds is None:
        raise ValueError(
            "llm_extract_phrases requires kinds from config "
            "(e.g. concern, benefit, condition)."
        )
    if text is None or not str(text).strip():
        return {}, []
    if complete is None and client is None:
        from ...util.llm import get_llm_manager

        client = get_llm_manager()
    elif complete is None and client is not None and not hasattr(client, "call"):
        raise ComputeError(
            "llm_extract_phrases client has no call(). Inject LLMManager or a stub."
        )
    return _vphrases.llm_extract_phrases(
        text,
        prompt_template=prompt_template,
        kinds=kinds,
        chunk_id=chunk_id,
        doc_id=doc_id,
        participant_id=participant_id,
        round=round,
        filename=filename,
        format=format,
        extract_text=extract_text,
        context=context,
        quote_support_threshold=quote_support_threshold,
        model=model,
        min_words=min_words,
        max_words=max_words,
        max_items=max_items,
        sentinels=sentinels,
        temperature=temperature,
        system_prompt=system_prompt,
        client=client,
        complete=complete,
        **kwargs,
    )


def segment_dialogue_units(path: str, **kwargs: Any) -> list[dict[str, Any]]:
    """``document_segment`` then stamp conversation ``doc_id``.

    Uses this module's ``document_segment`` binding so tests can monkeypatch it.
    """
    return _vphrases.segment_dialogue_units(
        path, segment=document_segment, **kwargs
    )


def split_paragraph_units(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
    """Delegate to lynguine (Access ``input.compute`` uses that registry)."""
    from lynguine.util.text import split_paragraph_units as _split

    return _split(*args, **kwargs)


def audit_unit_anonymisation(*args: Any, **kwargs: Any) -> tuple[
    bool, bool, bool, bool, str, bool
]:
    """Thin wrapper: lynguine audit → multi-field PopulateButton tuple."""
    from lynguine.util.text import audit_extract_anonymisation as _audit

    result = _audit(*args, **kwargs)
    return (
        bool(result["name_leak"]),
        bool(result["email_leak"]),
        bool(result["phone_leak"]),
        bool(result["url_leak"]),
        str(result["expected_name_source"]),
        bool(result["anonymise_ok"]),
    )
