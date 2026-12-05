# Subject grain — local \(U_q\) Assess

Interactive review of a soft mixture of probabilistic PCA (MPPCA) over phrase
embeddings. You explore one local Bishop–Tipping plane at a time, propose
splitting a focus topic when the grain looks mixed, then confirm or undo.

## What this example does

1. Load a corpus of phrases and embeddings (`info/records.yml`).
2. Fit or restore soft topic responsibilities and local \(U_q\) figure specs
   (`info/scores.yml`).
3. In the viewer: change **Focus topic** (owns the local plane), click a
   phrase to pin it in review, then **Confirm** or **Undo** a pending split.
4. In review: adjust EM controls (σ², EM accept) and the label model / prompt.

**CIP-0028 Wave 2.** Propose split, Name topics, and seed naming on open are
bucket **C** — call `Compute._subject_grain_propose_split`,
`_subject_grain_name_focus_topic`, and `_subject_grain_ensure_seed_names`
from a notebook or `build_records.py`. Confirm / Undo remain YAML-callable.

Assess state is question-agnostic geometry (soft mass and planes). Naming is
labelling on top of that geometry (auto on Propose when the model is live).

## Layout

```
subject_grain_uq/
├── README.md
├── _referia.yml          # viewer + review wiring; default label_prompt lives here
├── build_records.py      # bake Access + k=1 Assess seed (temporary helper)
└── info/
    ├── records.yml       # phrases + embeddings (input; committed seed)
    └── scores.yml        # focus / R / planes / controls (output; gitignored)
```

Regenerate `scores.yml` before first serve. From the referia package root:

```bash
uv sync --extra llm --group dev   # once (LLM extras for live naming / embeddings)
uv run python examples/subject_grain_uq/build_records.py
# Offline: add --synthetic
uv run referia serve --directory examples/subject_grain_uq
# Open the printed URL (default http://127.0.0.1:8000)
```

Put `OPENAI_API_KEY` in the referia package-root `.env` (or `~/.env`) only if
you want live embeddings / naming. The bake defaults `label_model` to `stub`
when no key is present.

## Controls vs catalogue

| Field | Role |
|-------|------|
| `sigma2`, `em_accept`, `em_preview`, `label_prompt`, `label_model` | Controls — Propose / Name read them; Confirm / Undo never rewrite them |
| `responsibilities`, `uq_by_topic`, `uq_spec`, `topic_keys`, `topic_labels`, `topic_parent`, `topic_tree`, `pending_proposal`, `split_undo` | Catalogue / UI state written by split and naming actions |

`topic_parent` is the living genealogy map (topic key → parent label), remapped on Propose and restored on Undo — the same role as multilogue’s `parent_of`, held as referia catalogue state rather than an append-only list. `topic_tree` is a derived Markdown view: a soft-association table (phrases with `R > τ`, plus soft mass `Σ R`) and the genealogy tree; rewritten whenever topology, labels, or responsibilities change.

The default topic-naming prompt (must keep `<<PHRASES>>`) is set on the
`label_prompt` field in `_referia.yml`.

**Seed naming / Propose / Name** are Python-only after CIP-0028 Wave 2.
Bake still titles the k=1 seed when `OPENAI_API_KEY` is set. After a soft
split (via the Python helper) the parent topic is replaced by its children —
seed parents like `Topic 0` are cleared from `topic_parent` so the UI does
not keep showing a ghost `← Topic 0`.
