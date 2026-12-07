"""CIP-0015: llm_extract_phrases parse rules and stub client."""

import pytest

from referia.assess.compute import Compute
from referia.assess.compute.phrases import (
    _blank,
    audit_unit_anonymisation,
    dialogue_doc_id,
    llm_extract_phrases,
    parse_extraction_payload,
    quote_support,
    segment_dialogue_units,
    split_paragraph_units,
    stamp_dialogue_doc_ids,
    word_count_phrase,
)
from referia.exceptions import ComputeError


PROMPT = (
    "Extract short phrases of kind {{ kind }}. If none, {{ sentinel }}.\n"
    "Unit:\n<<TEXT>>"
)


class _StubComplete:
    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    def call(self, prompt, **kwargs):
        self.prompts.append(prompt)
        return self.replies.pop(0)


def test_word_count_phrase():
    assert word_count_phrase("one two three") == 3


def test_parse_drops_sentinel_and_short_phrases():
    payload = "NO_CONCERN\ntoo few\nprivacy risk from scoring\n"
    out = parse_extraction_payload(
        payload,
        kind="concern",
        sentinel="NO_CONCERN",
        min_words=3,
        max_words=10,
        max_items=8,
        chunk_id="c1",
        doc_id="docA",
    )
    assert len(out) == 1
    assert out[0]["phrase"] == "privacy risk from scoring"
    assert out[0]["kind"] == "concern"
    assert out[0]["chunk_id"] == "c1"
    assert out[0]["doc_id"] == "docA"
    assert out[0]["phrase_id"] == "c1:concern:0"


def test_parse_phrase_quote_and_json():
    line = parse_extraction_payload(
        "data privacy worries || we worry about records",
        kind="concern",
        sentinel="NO_CONCERN",
        chunk_id="c1",
        doc_id="d",
    )
    assert line[0]["quote"] == "we worry about records"
    js = parse_extraction_payload(
        '{"phrases": [{"phrase": "unequal access to tools", "quote": "q"}]}',
        kind="concern",
        sentinel="NO_CONCERN",
        chunk_id="c1",
        doc_id="d",
    )
    assert js[0]["phrase"] == "unequal access to tools"
    assert js[0]["quote"] == "q"


def test_parse_caps_max_items():
    lines = "\n".join(f"this is phrase number {i} here" for i in range(12))
    out = parse_extraction_payload(
        lines, kind="benefit", sentinel="NO_BENEFIT", max_items=3
    )
    assert len(out) == 3


def test_llm_extract_phrases_stub_client():
    client = _StubComplete(
        [
            "opaque scoring of minority views\nNO_CONCERN",
            "NO_BENEFIT",
            "clearer public records of decisions",
        ]
    )
    payload, phrases = llm_extract_phrases(
        "People worry that opaque scoring will silence minority views.",
        prompt_template=PROMPT,
        kinds=["concern", "benefit", "condition"],
        chunk_id="u1",
        doc_id="Doc",
        client=client,
        sentinel_concern="NO_CONCERN",
        sentinel_benefit="NO_BENEFIT",
        sentinel_condition="NO_CONDITION",
    )
    assert set(payload) == {"concern", "benefit", "condition"}
    kinds = {p["kind"] for p in phrases}
    assert "concern" in kinds
    assert "benefit" not in kinds
    assert any(p["kind"] == "condition" for p in phrases)
    assert "<<TEXT>>" not in client.prompts[0]
    assert "concern" in client.prompts[0]


def test_as_kinds_splits_comma_string():
    from referia.assess.compute.phrases import _as_kinds

    assert _as_kinds("concern, benefit, condition") == [
        "concern",
        "benefit",
        "condition",
    ]
    assert _as_kinds("concern; benefit") == ["concern", "benefit"]
    assert _as_kinds("benefit") == ["benefit"]
    assert _as_kinds(["concern", "benefit", " "]) == ["concern", "benefit"]
    assert _as_kinds("  ,  ") == [","]
    assert _as_kinds([]) == []
    assert _as_kinds(("concern", "", "benefit")) == ["concern", "benefit"]


def test_llm_extract_phrases_comma_kinds_runs_each_kind():
    client = _StubComplete(["opaque scoring of views", "NO_BENEFIT"])
    payload, phrases = llm_extract_phrases(
        "People worry that opaque scoring will silence minority views.",
        prompt_template=PROMPT,
        kinds="concern, benefit",
        chunk_id="u1",
        doc_id="Doc",
        client=client,
        sentinel_concern="NO_CONCERN",
        sentinel_benefit="NO_BENEFIT",
    )
    assert set(payload) == {"concern", "benefit"}
    assert any(p["kind"] == "concern" for p in phrases)


def test_llm_extract_phrases_requires_prompt():
    try:
        llm_extract_phrases("text", prompt_template="", kinds=["concern"])
    except ValueError as exc:
        assert "prompt_template" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_llm_extract_phrases_yaml_registered_via_vongole():
    """CIP-0006 Wave 2: extract + segment are vongole-admitted YAML names.

    ``stamp_dialogue_doc_ids`` and ``audit_unit_anonymisation`` stay helpers.
    """
    entries = {
        e["name"]: e for e in Compute({"input": {}})._compute_functions_list()
    }
    names = set(entries)
    assert "llm_extract_phrases" in names
    assert "segment_dialogue_units" in names
    assert "llm_extract" in names
    assert "vongole" in (entries["llm_extract_phrases"].get("docstr") or "").lower()
    assert "stamp_dialogue_doc_ids" not in names
    assert "audit_unit_anonymisation" not in names
    # Parent surface still exposes paragraph split when admitted/access
    assert "split_paragraph_units" in names


def test_split_paragraph_units_delegates_to_lynguine():
    body = (
        "I’m Jordan Quill, a third-year undergraduate at Example Institute.\n\n"
        "I enjoy machine learning research."
    )
    units = split_paragraph_units(
        text=body,
        mail_key="internship::jq",
        candidate=True,
        subject="Internship",
        sender="Jordan Quill <applicant.example@gmail.com>",
        date="2026-09-13",
        min_chars=10,
    )
    assert units
    assert all({"unit_id", "text", "extract_text", "unit_index"} <= set(u) for u in units)


def test_audit_unit_anonymisation_returns_populate_tuple(monkeypatch):
    """Wrapper maps lynguine audit dict → PopulateButton field tuple (no substrings)."""
    import lynguine.util.text as lynguine_text

    def _fake_audit(**kwargs):
        extract = str(kwargs.get("extract_text") or "")
        email_leak = "@" in extract
        return {
            "name_leak": False,
            "email_leak": email_leak,
            "phone_leak": "+1-555" in extract,
            "url_leak": "https://" in extract,
            "expected_name_source": "none",
            "anonymise_ok": not email_leak,
        }

    # raising=False: CI may still resolve an older lynguine without this symbol.
    monkeypatch.setattr(
        lynguine_text,
        "audit_extract_anonymisation",
        _fake_audit,
        raising=False,
    )

    leaks = audit_unit_anonymisation(
        text="Hello",
        extract_text=(
            "Reach me at jordan.quill@example.com or +1-555-123-4567. "
            "Profile: https://www.linkedin.com/in/jordan-quill-example/"
        ),
        sender="noreply@example.com",
    )
    assert leaks == (False, True, True, True, "none", False)
    assert "jordan.quill@example.com" not in str(leaks)

    ok = audit_unit_anonymisation(
        text="I am interested in your research group and open projects.",
        extract_text="I am interested in your research group and open projects.",
        sender="applicant.example@gmail.com",
    )
    assert ok == (False, False, False, False, "none", True)


def test_parse_json_object_list_and_invalid_json():
    from_items = parse_extraction_payload(
        {"items": ["this is a valid phrase", 12, {"text": "another valid phrase here"}]},
        kind="benefit",
        sentinel="NO_BENEFIT",
        min_words=3,
        max_words=10,
        chunk_id="c1",
        doc_id="d",
    )
    assert [row["phrase"] for row in from_items] == [
        "this is a valid phrase",
        "another valid phrase here",
    ]
    fallback = parse_extraction_payload(
        "{not-json\nstill a valid three word line",
        kind="concern",
        sentinel="NO_CONCERN",
        min_words=3,
        max_words=10,
    )
    assert fallback[0]["phrase"] == "still a valid three word line"
    assert parse_extraction_payload(3.14, kind="concern", sentinel="NO") == []
    empty_quote = parse_extraction_payload(
        "|| only a quote",
        kind="concern",
        sentinel="NO",
        min_words=1,
        max_words=10,
    )
    assert empty_quote == []
    no_chunk = parse_extraction_payload(
        "this is a valid phrase",
        kind="concern",
        sentinel="NO",
        min_words=3,
        max_words=10,
    )
    assert no_chunk[0]["phrase_id"] == "concern:0"
    assert parse_extraction_payload(
        {"other": "ignored"},
        kind="concern",
        sentinel="NO",
        min_words=1,
        max_words=10,
    ) == []
    assert parse_extraction_payload(
        {"phrases": "not-a-list"},
        kind="concern",
        sentinel="NO",
        min_words=1,
        max_words=10,
    ) == []
    listed = parse_extraction_payload(
        ["this is a valid phrase"],
        kind="concern",
        sentinel="NO",
        min_words=3,
        max_words=10,
    )
    assert listed[0]["phrase"] == "this is a valid phrase"


def test_llm_extract_empty_text_and_kinds_string():
    assert llm_extract_phrases("  ", prompt_template="p", kinds=["concern"]) == ({}, [])
    with pytest.raises(ValueError, match="kinds"):
        llm_extract_phrases("hello there friends", prompt_template="p", kinds=None)


def test_llm_extract_sentinels_and_none_reply():
    class _NoneReply:
        def call(self, **kwargs):
            return None

    payload, phrases = llm_extract_phrases(
        "hello there friends",
        prompt_template="kind={{kind}} sentinel={{sentinel}} <<TEXT>>",
        kinds="concern",
        client=_NoneReply(),
        sentinels={"concern": "NONE"},
        min_words=1,
        max_words=10,
    )
    assert payload == {"concern": ""}
    assert phrases == []


def test_llm_extract_client_must_have_call():
    with pytest.raises(ComputeError, match="call"):
        llm_extract_phrases(
            "hello there friends",
            prompt_template="<<TEXT>>",
            kinds=["concern"],
            client=object(),
        )


def test_blank_nan_and_eq_error():
    class _Boom:
        def __eq__(self, other):
            raise RuntimeError("no eq")

        def __str__(self):
            return "ok"

    assert _blank(None) is True
    assert _blank(float("nan")) is True
    assert _blank("  nan  ") is True
    assert _blank(_Boom()) is False


def test_quote_support_verbatim_and_empty():
    src = "the computer will make mistakes if nobody checks it"
    assert quote_support("the computer will make mistakes", src) == 1.0
    assert quote_support("", src) == 0.0
    assert quote_support("the robot will make errors", src) < 0.8
    # Ellipsis splits; SequenceMatcher counts in-order word blocks.
    assert quote_support("the computer … nobody checks it", src) == 1.0
    assert quote_support("mistakes computer make", src) > 0.0


def test_dialogue_doc_id_chatbot_vs_workshop():
    assert (
        dialogue_doc_id(
            participant_id="001", round="autumn_2025", filename="chatbot/dump.docx"
        )
        == "autumn_2025::001"
    )
    assert (
        dialogue_doc_id(filename="workshops/session.docx", format="workshop")
        == "workshops/session.docx"
    )
    assert dialogue_doc_id(participant_id="001") == "001"
    assert dialogue_doc_id(doc_id="already-stamped") == "already-stamped"
    assert dialogue_doc_id() is None


def test_stamp_dialogue_doc_ids_drops_short_chatbot_units():
    units = [
        {
            "text": "yes",
            "word_count": 1,
            "participant_id": "001",
        },
        {
            "text": "I worry about records leaking",
            "word_count": 6,
            "participant_id": "001",
        },
        {
            "text": "workshop chunk of public talk",
            "word_count": 6,
            "filename": "workshops/a.docx",
        },
    ]
    out = stamp_dialogue_doc_ids(units, round="spring_2026", min_unit_words=4)
    assert len(out) == 2
    assert out[0]["doc_id"] == "spring_2026::001"
    assert out[1]["doc_id"] == "workshops/a.docx"
    assert stamp_dialogue_doc_ids(None) == []

    class _Row:
        def to_dict(self):
            return {"text": "counted from the text field here", "participant_id": "002"}

    mixed = stamp_dialogue_doc_ids(
        [
            _Row(),
            "skip-me",
            {"text": "also counted from text", "filename": "workshops/a.docx"},
        ],
        min_unit_words=3,
    )
    assert [row["doc_id"] for row in mixed] == ["002", "workshops/a.docx"]


def test_parse_drops_unverified_and_context_quotes():
    extract = "I worry that records will leak to contractors"
    context = "Bot: what concerns do you have about the computer making mistakes?"
    kept = parse_extraction_payload(
        "records leaking to contractors || I worry that records will leak to contractors\n"
        "computer making mistakes || what concerns do you have about the computer making mistakes",
        kind="concern",
        sentinel="NO_CONCERN",
        min_words=3,
        max_words=10,
        extract_text=extract,
        context=context,
        unit_text=extract,
        quote_support_threshold=0.8,
    )
    assert [row["phrase"] for row in kept] == ["records leaking to contractors"]
    assert kept[0]["quote_support"] == 1.0
    assert kept[0]["verified"] is True
    invented = parse_extraction_payload(
        "invented harm phrase || this quote is nowhere in extract or question",
        kind="concern",
        sentinel="NO_CONCERN",
        min_words=3,
        max_words=10,
        extract_text=extract,
        context=context,
        quote_support_threshold=0.8,
    )
    assert invented == []


def test_segment_dialogue_units_stamps_via_document_segment(monkeypatch):
    monkeypatch.setattr(
        "referia.assess.compute.phrases.document_segment",
        lambda path, **kwargs: [
            {"text": "I worry about records leaking", "participant_id": "007"}
        ],
    )
    out = segment_dialogue_units(
        "files/chatbot/dump.docx",
        round="autumn_2025",
        format="chatbot",
        min_unit_words=4,
    )
    assert out[0]["doc_id"] == "autumn_2025::007"


def test_llm_extract_stamps_packed_doc_id():
    client = _StubComplete(["privacy risk from scoring"])
    _payload, phrases = llm_extract_phrases(
        "People worry about privacy risk from scoring systems.",
        prompt_template=PROMPT,
        kinds=["concern"],
        chunk_id="u1",
        participant_id="001",
        round="autumn_2025",
        extract_text="People worry about privacy risk from scoring systems.",
        quote_support_threshold=0.0,
        client=client,
        min_words=3,
        max_words=10,
    )
    assert phrases[0]["doc_id"] == "autumn_2025::001"


def test_llm_extract_uses_injected_manager(monkeypatch):
    class _Mgr:
        def call(self, **kwargs):
            return "this is a valid phrase"

    monkeypatch.setattr(
        "referia.util.llm.get_llm_manager", lambda: _Mgr()
    )
    payload, phrases = llm_extract_phrases(
        "hello there friends",
        prompt_template="s={{ sentinel }} <<TEXT>>",
        kinds=["concern"],
        sentinel="NONE",
        min_words=3,
        max_words=10,
    )
    assert "concern" in payload
    assert phrases[0]["phrase"] == "this is a valid phrase"
