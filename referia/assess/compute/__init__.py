import pandas as pd

from dataclasses import dataclass, fields as dataclass_fields
from typing import Any

from lynguine.assess.compute import Compute as LynguineCompute
from lynguine.assess.compute import ComputeOutcome, ComputePlan
from lynguine.config.context import Context
from lynguine.log import Logger

# Re-exports for callers / unittest.mock patch paths (not YAML-callable).
from ...config.interface import Interface  # noqa: F401
from ...util.misc import notempty
from ...util.system import most_recent_screen_shot
from ...util.text import pdf_extract_text
from .mppca import subject_grain_propose_split
from .compare import (
    run_basis_share_compare,
    run_format_share_compare,
    run_question_type_stress,
    run_wordlist_floor,
)
from .sequence import (
    run_rebuild_speaker_turns,
    run_stories_follow_stories,
    turns_for_round,
    workshop_round_points,
)
from .multiverse import run_analysis_multiverse
from .pipeline import (
    compose_pipeline_manifest,
    pipeline_dag_figure,
    pipeline_stage_params_md,
    study_root_from_info_dir,
)
from .distance import (
    cluster_ids_missing,
    load_document_titles,
    run_document_distance_analysis,
)
from .grounds import llm_classify_grounds
from .stores import (
    PRODUCT_SIDECAR_ROLES,
    declared_store_path,
    named_store_status,
)
from .topic_naming import (
    subject_grain_apply_focus_label,
    subject_grain_keys_needing_names,
    subject_grain_parse_label_reply,
    subject_grain_prepare_label,
    subject_grain_stub_label,
)

# LLM integration (optional - graceful fallback if not installed)
try:
    from ...util.llm import get_llm_manager, LLMError
    LLM_AVAILABLE = True
except ImportError:
    LLM_AVAILABLE = False
    get_llm_manager: Any = None
    LLMError = Exception

from ...exceptions import ComputeError


cntxt = Context(name="referia")
           
log = Logger(
    name=__name__,
    level=cntxt["logging"]["level"],
    filename=cntxt["logging"]["filename"],
    
)

# Seeds admitted to vongole (CIP-0007 Phase 2c + CIP-0002 Wave 1).
# Must not be re-registered here.
_VONGOLE_RELOCATED_SEEDS = frozenset(
    {
        "add",
        "subtract",
        "multiply",
        "gte",
        "lte",
        "matmul",
        "dot",
        "max",
        "len",
        "sum",
        "next_integer",
        "word_count",
        "paragraph_split",
        "return_longest",
        "return_shortest",
        "list_lengths",
        # CIP-0028 Wave 1 / vongole CIP-0002 thin B
        "named_store_status",
        "run_wordlist_floor",
        "run_question_type_stress",
        "pipeline_dag_figure",
        "pipeline_stage_params_md",
        # CIP-0028 Wave 2 / vongole CIP-0002 remaining B
        "run_document_distance_analysis",
        "run_format_share_compare",
        "run_basis_share_compare",
        # CIP-0006 Wave 2
        "llm_extract_phrases",
        "segment_dialogue_units",
    }
)

# CIP-0028 Wave 3: frozenset stays empty; YAML admission is parent-only.
_BOUND_METHOD_REGISTRY_EXCEPTIONS = frozenset()


@dataclass(frozen=True)
class ReferiaComputeOutcome(ComputeOutcome):
    """Lynguine's ``ComputeOutcome`` plus the LLM replies the call made (CIP-0030)."""

    llm_replies: tuple = ()


# Compute-spec keys whose arguments are read from the data, not set in config.
_DATA_ARG_KEYS = ("row_args", "column_args", "subseries_args", "view_args", "function_args")


@dataclass(frozen=True)
class ReferiaComputePlan(ComputePlan):
    """Lynguine's ``ComputePlan`` plus what a row record needs (CIP-0030).

    ``record_fn`` is the registered function, so its signature gives the
    defaults the call used; ``data_args`` names the arguments read from data.
    ``record_version`` is the version on the function's registry entry, or
    ``None`` when the entry carries none.
    """

    record_fn: object = None
    data_args: tuple = ()
    record_version: str | None = None


def _given(index, selector, subindex):
    """The arguments that say where to compute, without those left out."""
    where = {"index": index, "selector": selector, "subindex": subindex}
    return {name: value for name, value in where.items() if value is not None}


class Compute(LynguineCompute):
    """
    Compute class for performing calculations and transformations on data.

    This class extends lynguine's engine and provides referia-specific
    computation functionality for review and assessment workflows.
    Vongole admissions are composed by profile (CIP-0021 Phase 2/3), not
    by inheriting ``vongole.Compute``.

    The Compute class follows a three-phase processing model:

    1. **Preprocessing**: Prepare data for computation (from parent class)
    2. **Computation**: Apply operations to data elements (from parent class)
    3. **Postprocessing**: Finalize results after computation (from parent class)

    The primary computation methods (prep, run, run_all) are inherited from the
    lynguine engine and should not be reimplemented here.

    .. rubric:: Inheritance

    ``lynguine.Compute`` → ``referia.Compute`` (vongole registry by composition).

    Pure assessment seeds (``add``, ``word_count``, …) come from vongole's
    admitted registry. Referia review-domain helpers remain as Python APIs;
    YAML resolves only lynguine access ∪ vongole-admitted names
    (CIP-0028 Wave 3 / REQ-001B sole restricted).

    .. rubric:: Example

    Basic usage with an interface configuration:

    .. code-block:: python

        from referia.config.interface import Interface
        from referia.assess.compute import Compute
        from lynguine.assess.data import CustomDataFrame

        # Create compute instance
        interface = Interface(config_file="path/to/config.yml")
        compute = Compute(interface)

        # Create data
        data = CustomDataFrame({"text": ["Sample text for analysis"]})

        # Run computations
        compute.run_all(data)

        # Access results
        print(data)

    .. seealso::
        :class:`lynguine.assess.compute.Compute`
            Engine providing core computation logic and registry composition
        :class:`lynguine.assess.data.CustomDataFrame`
            Data class used with Compute
    """

    def __init__(
        self,
        interface,
        compute_profile=None,
        *,
        load_seed_components: bool = True,
        minimum_evidence: str = "L1",
        candidate_paths=None,
        project_root=None,
        run_date=None,
    ):
        """Initialize the compute object.

        CIP-0028 Wave 3 / REQ-001B: default ``compute_profile`` is
        ``restricted`` (sole mode). Set ``compute_profile`` on the
        interface or pass it explicitly to override (e.g. ``unrestricted``).

        CIP-002A / vongole CIP-000A: ``compute_profile="development"`` and
        ``candidate_paths`` may only be supplied by the operator (CLI/app),
        never escalated from page/interface configuration.

        CIP-0029 / lynguine CIP-0021 Phase 3: inherit lynguine's engine
        directly; vongole seeds compose when the profile is restricted,
        unrestricted, or development.

        :param interface: The interface to be used.
        :type interface: lynguine.config.interface.Interface
        :param compute_profile: Optional profile override.
        :param load_seed_components: Load vongole seeds when composing.
        :param minimum_evidence: Minimum vongole evidence level for admissions.
        :param candidate_paths: Confined candidate module/package paths (development only).
        :param project_root: Confinement root for ``candidate_paths``.
        :param run_date: The date of the run, a ``datetime.date`` (lynguine CIP-0044).
        :return: None
        """
        self._interface = interface
        self._data = None
        if interface is not None:
            try:
                has_cpaths = "candidate_paths" in interface
            except TypeError:
                has_cpaths = False
            if has_cpaths:
                raise ValueError(
                    "candidate_paths cannot be set in page/interface configuration; "
                    "pass --candidate-path at server startup."
                )
            try:
                iface_profile = (
                    str(interface["compute_profile"]).strip()
                    if "compute_profile" in interface
                    and interface["compute_profile"] is not None
                    else None
                )
            except (TypeError, KeyError):
                iface_profile = None
            if iface_profile == "development":
                raise ValueError(
                    "compute_profile='development' cannot be set in page/interface "
                    "configuration; pass --compute-profile development to referia serve."
                )
        else:
            iface_profile = None

        if compute_profile is None:
            compute_profile = iface_profile if iface_profile is not None else "restricted"

        super_kwargs: dict[str, Any] = {
            "compute_profile": compute_profile,
            "load_seed_components": load_seed_components,
            "minimum_evidence": minimum_evidence,
        }
        if (
            candidate_paths is not None
            or project_root is not None
            or compute_profile == "development"
        ):
            super_kwargs["candidate_paths"] = candidate_paths
            super_kwargs["project_root"] = project_root
        if run_date is not None:
            super_kwargs["run_date"] = run_date
        super().__init__(interface, **super_kwargs)

    @property
    def flow_run_date(self):
        """The flow's own ``run_date``, used instead of the run's, or ``None`` (CIP-0046)."""
        return self._flow_run_date

    def _named_store_status(self, llm_cache_dir=None, data=None, **kwargs):
        """CIP-0017 / CIP-002A: file facts for named stores, LLM cache, and candidates used.

        :param data: The data to describe. By default, that of the last run.
        """
        cache_dir = llm_cache_dir
        if cache_dir is None and LLM_AVAILABLE and get_llm_manager is not None:
            try:
                mgr = get_llm_manager()
                cache = getattr(mgr, "cache", None)
                cache_dir = getattr(cache, "directory", None)
            except Exception:
                cache_dir = None
        used_fn = getattr(self, "candidates_used", None)
        used = used_fn() if callable(used_fn) else []
        return named_store_status(
            getattr(self, "_interface", None),
            data=getattr(self, "_data", None) if data is None else data,
            llm_cache_dir=cache_dir,
            candidates_used=used,
        )

    def _config_info_dir(self):
        """Directory of the packed corpus / scores stores (``../info``)."""
        from pathlib import Path

        iface = getattr(self, "_interface", None)
        if iface is None:
            return None
        base = getattr(iface, "directory", None)
        getter = getattr(iface, "get", None)
        details = None
        if callable(getter):
            for key in ("data", "input", "output", "cache"):
                details = getter(key)
                if details is not None:
                    break
        rel = None
        if details is not None:
            dget = getattr(details, "get", None)
            if callable(dget):
                rel = dget("directory")
        if base and rel:
            return Path(str(base)) / str(rel)
        if rel and Path(str(rel)).is_absolute():
            return Path(str(rel))
        if base:
            return Path(str(base)) / ".." / "info"
        return None

    def _codebook_parquet_path(self):
        """Path to the VQ codebook from a declared ``codebook:`` store only."""
        from pathlib import Path

        iface = getattr(self, "_interface", None)
        declared = declared_store_path(iface, "codebook") if iface else None
        return Path(declared) if declared else None

    def _run_document_distance_analysis(
        self, cluster_ids=None, doc_titles=None, **kwargs
    ):
        """Fill VQ ``cluster_ids`` / titles from declared ``codebook`` / ``roster``."""
        if cluster_ids_missing(cluster_ids):
            codebook = self._codebook_parquet_path()
            if codebook is not None and codebook.exists():
                try:
                    frame = pd.read_parquet(codebook)
                    if "cluster_ids" in frame.columns and len(frame):
                        cluster_ids = frame.iloc[0]["cluster_ids"]
                except Exception:
                    pass
        if not doc_titles:
            from pathlib import Path

            iface = getattr(self, "_interface", None)
            roster_path = declared_store_path(iface, "roster") if iface else None
            if roster_path and Path(roster_path).exists():
                doc_titles = load_document_titles(Path(roster_path))
        return run_document_distance_analysis(
            cluster_ids=cluster_ids, doc_titles=doc_titles, **kwargs
        )

    def _load_info_yaml_rows(self, filename: str) -> list[dict]:
        """Load a corpus YAML product from a CIP-0024 declared store only.

        Refuses sibling-path guesses under ``_config_info_dir``. The product
        must be declared on this stage's interface (Class B sidecar such as
        ``grounds:``, or Class A ``data:`` whose filename matches).
        """
        from pathlib import Path

        iface = getattr(self, "_interface", None)
        role = PRODUCT_SIDECAR_ROLES.get(str(filename))
        path = None
        if iface is not None:
            if role:
                path = declared_store_path(iface, role)
            if path is None:
                data_spec = iface.get("data") if hasattr(iface, "get") else None
                if (
                    isinstance(data_spec, dict)
                    and data_spec.get("filename") == filename
                ):
                    path = declared_store_path(iface, "data")
                    role = role or "data"
        if path is None:
            hint = role or "sidecar"
            raise ValueError(
                f"CIP-0024: refuse undeclared product {filename!r}; "
                f"declare a {hint}: store on this referia (produced by "
                f"another stage), do not Path-open the corpus."
            )
        path_obj = Path(path)
        if not path_obj.exists():
            return []
        cached = getattr(self, "_info_yaml_cache", None)
        if cached is None:
            cached = {}
            self._info_yaml_cache = cached
        key = str(path_obj)
        try:
            mtime = path_obj.stat().st_mtime
        except OSError:
            return []
        hit = cached.get(key)
        if hit is not None and hit[0] == mtime:
            return hit[1]
        import yaml

        try:
            from yaml import CSafeLoader as SafeLoader
        except ImportError:
            from yaml import SafeLoader
        with open(path_obj, encoding="utf-8") as handle:
            data = yaml.load(handle, Loader=SafeLoader)
        rows = data if isinstance(data, list) else []
        cached[key] = (mtime, rows)
        return rows

    def _run_format_share_compare(
        self, cluster_ids=None, kinds=None, **kwargs
    ):
        """Fill VQ ``cluster_ids`` and phrase ``kinds`` from sibling info."""
        if cluster_ids_missing(cluster_ids):
            codebook = self._codebook_parquet_path()
            if codebook is not None and codebook.exists():
                try:
                    frame = pd.read_parquet(codebook)
                    if "cluster_ids" in frame.columns and len(frame):
                        cluster_ids = frame.iloc[0]["cluster_ids"]
                except Exception:
                    pass
        if kinds is None:
            phrases = self._load_info_yaml_rows("phrases.yml")
            if phrases:
                kinds = [row.get("kind") for row in phrases]
                kwargs.setdefault(
                    "groups",
                    kwargs.get("groups")
                    or [row.get("format") or row.get("group") for row in phrases],
                )
                kwargs.setdefault(
                    "doc_ids",
                    kwargs.get("doc_ids")
                    or [row.get("doc_id") for row in phrases],
                )
        return run_format_share_compare(
            cluster_ids=cluster_ids, kinds=kinds, **kwargs
        )

    def _run_question_type_stress(self, contexts=None, formats=None, **kwargs):
        if contexts is None:
            chunks = self._load_info_yaml_rows("chunks.yml")
            contexts = [row.get("context") or "" for row in chunks]
            formats = [row.get("format") or row.get("group") for row in chunks]
        return run_question_type_stress(
            contexts, formats=formats, **kwargs
        )

    def _run_wordlist_floor(self, quotes=None, bases=None, groups=None, **kwargs):
        if quotes is None:
            phrases = self._load_info_yaml_rows("phrases.yml")
            quotes = [row.get("quote") for row in phrases]
            groups = groups or [
                row.get("format") or row.get("group") for row in phrases
            ]
            kwargs.setdefault(
                "doc_ids", [row.get("doc_id") for row in phrases]
            )
        if bases is None:
            grounds = self._load_info_yaml_rows("grounds.yml")
            if grounds:
                by_id = {
                    row.get("phrase_id"): row.get("basis") for row in grounds
                }
                phrases = self._load_info_yaml_rows("phrases.yml")
                if phrases:
                    bases = [by_id.get(row.get("phrase_id")) for row in phrases]
                else:
                    bases = [row.get("basis") for row in grounds]
        return run_wordlist_floor(
            quotes, bases=bases, groups=groups, **kwargs
        )

    def _run_basis_share_compare(
        self, bases=None, formats=None, doc_ids=None, **kwargs
    ):
        """Load coded grounds from sibling ``grounds.yml`` when needed."""
        if bases is None:
            grounds = self._load_info_yaml_rows("grounds.yml")
            if grounds:
                bases = [row.get("basis") for row in grounds]
                formats = formats or [
                    row.get("format") or row.get("group") for row in grounds
                ]
                doc_ids = doc_ids or [row.get("doc_id") for row in grounds]
        return run_basis_share_compare(
            bases, formats=formats, doc_ids=doc_ids, **kwargs
        )

    def _study_files_dir(self):
        from pathlib import Path

        info = self._config_info_dir()
        if info is None:
            return None
        return (Path(info) / ".." / "files").resolve()

    def _coded_phrase_rows(self) -> list[dict]:
        phrases = self._load_info_yaml_rows("phrases.yml")
        grounds = self._load_info_yaml_rows("grounds.yml")
        if not phrases or not grounds:
            return []
        by_id = {
            str(row.get("phrase_id")): row.get("basis") for row in grounds
        }
        out = []
        for row in phrases:
            pid = str(row.get("phrase_id"))
            if pid not in by_id:
                continue
            rec = dict(row)
            rec["basis"] = by_id[pid]
            out.append(rec)
        return out

    def _docx_paragraphs(self, path):
        try:
            from docx import Document as DocxDocument
        except ImportError:
            return None
        try:
            return [p.text for p in DocxDocument(str(path)).paragraphs]
        except Exception:
            return None

    def _resolve_files_root(self, files=None):
        from pathlib import Path

        if files:
            root = Path(str(files))
            if not root.is_absolute():
                iface = getattr(self, "_interface", None)
                base = getattr(iface, "directory", None) if iface else None
                root = (
                    (Path(base) / root).resolve()
                    if base
                    else root.resolve()
                )
            return root
        return self._study_files_dir()

    def _run_rebuild_speaker_turns(
        self,
        documents=None,
        paragraphs_by_filename=None,
        **kwargs,
    ):
        from pathlib import Path

        fac_names = kwargs.get("facilitator_names") or []
        if isinstance(fac_names, str):
            fac_names = [p.strip() for p in fac_names.split(",") if p.strip()]
            kwargs["facilitator_names"] = fac_names
        if documents is None:
            documents = self._load_info_yaml_rows("documents.yml")
        if paragraphs_by_filename is None:
            root = self._resolve_files_root(kwargs.get("files_root"))
            paragraphs_by_filename = {}
            if root is not None:
                for doc in documents:
                    if str(doc.get("format") or doc.get("group")) != "workshop":
                        continue
                    rel = str(doc.get("filename") or "")
                    path = Path(root) / rel
                    if not path.exists():
                        continue
                    paras = self._docx_paragraphs(path)
                    if paras is None:
                        continue
                    paragraphs_by_filename[rel] = paras
        return run_rebuild_speaker_turns(
            documents,
            paragraphs_by_filename,
            **kwargs,
        )

    def _run_stories_follow_stories(
        self, turns=None, points=None, **kwargs
    ):
        labelled_round = str(
            kwargs.get("labelled_round") or "spring_2026"
        )
        if turns is None:
            turns, hint = turns_for_round(
                self._load_info_yaml_rows("turns.yml"), labelled_round
            )
            if hint:
                kwargs.setdefault("missing_hint", hint)
        if points is None:
            points, hint = workshop_round_points(
                self._load_info_yaml_rows("grounds.yml"), labelled_round
            )
            if hint:
                kwargs.setdefault("missing_hint", hint)
        return run_stories_follow_stories(
            turns, points, **kwargs
        )

    def _run_analysis_multiverse(self, points=None, **kwargs):
        if points is None:
            points = self._coded_phrase_rows()
            if not points:
                kwargs.setdefault(
                    "missing_hint",
                    "Run 07_grounds Classify all + Save first.",
                )
        return run_analysis_multiverse(points, **kwargs)

    def _pipeline_manifest_path(self):
        from pathlib import Path

        info = self._config_info_dir()
        if info is None:
            return None
        path = Path(info) / "pipeline.yml"
        return path if path.is_file() else None

    def _study_root(self):
        """Directory of referia stage markdown (study / repo root)."""
        iface = getattr(self, "_interface", None)
        base = getattr(iface, "directory", None) if iface else None
        return study_root_from_info_dir(
            self._config_info_dir(),
            iface_directory=base,
        )

    def _load_pipeline_manifest(self):
        """Compose Option B discovery with optional ``pipeline.yml`` overlay."""
        root = self._study_root()
        overlay_path = self._pipeline_manifest_path()
        if root is None and overlay_path is None:
            return {"nodes": [], "edges": [], "source": "empty"}
        return compose_pipeline_manifest(
            root=root,
            overlay_path=overlay_path,
        )

    def _pipeline_dag_figure(self, **_kwargs):
        """Plotly DAG from declared stores (CIP-0024 Option B)."""
        try:
            manifest = self._load_pipeline_manifest()
        except Exception as exc:
            return {
                "data": [],
                "layout": {"title": f"Pipeline load failed: {exc}"},
            }
        if not manifest.get("nodes"):
            return {
                "data": [],
                "layout": {
                    "title": (
                        "No pipeline graph — declare sidecar stores on "
                        "stage frontmatter (CIP-0024) or add pipeline.yml"
                    )
                },
            }
        fig = pipeline_dag_figure(manifest)
        source = manifest.get("source") or ""
        if source == "discovered":
            layout = dict(fig.get("layout") or {})
            layout["title"] = "Analysis pipeline (discovered stores)"
            fig = dict(fig)
            fig["layout"] = layout
        return fig

    def _pipeline_stage_params_md(self, focus_stage=None, **_kwargs):
        """Markdown parameter table for the focused pipeline stage."""
        try:
            manifest = self._load_pipeline_manifest()
        except Exception as exc:
            return f"_Pipeline load failed: {exc}_"
        return pipeline_stage_params_md(manifest, focus_stage)

    def _phrase_siding_rows(self, kwargs):
        rows = self._load_info_yaml_rows("phrases.yml")
        kwargs.setdefault(
            "groups",
            [row.get("format") or row.get("group") for row in rows],
        )
        kwargs.setdefault("doc_ids", [row.get("doc_id") for row in rows])
        kwargs.setdefault("verified", [row.get("verified") for row in rows])
        kwargs.setdefault(
            "phrase_ids", [row.get("phrase_id") for row in rows]
        )
        return rows, kwargs

    def _run_kind_reconstruction(
        self, phrases=None, kinds=None, **kwargs
    ):
        kwargs.setdefault("label_name", "kind")
        kwargs.setdefault("missing_hint", "Run 02_embed first.")
        if phrases is None:
            rows, kwargs = self._phrase_siding_rows(kwargs)
            phrases = [row.get("phrase") for row in rows]
            kinds = [row.get("kind") for row in rows]
        from .verify import run_kind_reconstruction as _run

        return _run(phrases, kinds, **kwargs)

    def _run_basis_reconstruction(
        self, phrases=None, kinds=None, **kwargs
    ):
        kwargs.setdefault("label_name", "basis")
        kwargs.setdefault(
            "missing_hint",
            "Run 07_grounds Classify all + Save first.",
        )
        if phrases is None:
            rows, kwargs = self._phrase_siding_rows(kwargs)
            grounds = self._load_info_yaml_rows("grounds.yml")
            by_id = {
                str(row.get("phrase_id")): row.get("basis") for row in grounds
            }
            from .verify import collapse_basis_labels, siding_row_text

            text_source = kwargs.get("text_source") or "quote_and_phrase"
            label_mode = kwargs.get("label_mode") or "experience"
            kwargs["text_source"] = text_source
            kwargs["label_mode"] = label_mode
            phrases = [siding_row_text(row, text_source) for row in rows]
            kinds = collapse_basis_labels(
                [by_id.get(str(row.get("phrase_id"))) or "" for row in rows],
                label_mode,
            )
            if str(label_mode).strip().lower() in {"experience", "binary"}:
                kwargs["label_name"] = "experience"
        from .verify import run_kind_reconstruction as _run

        return _run(phrases, kinds, **kwargs)

    def _run_lens_reconstruction(
        self, phrases=None, kinds=None, **kwargs
    ):
        kwargs.setdefault("label_name", "lens")
        kwargs.setdefault("missing_hint", "Run 03_vq and 04_grain first.")
        from .verify import hard_lens_labels, run_kind_reconstruction as _run

        if phrases is None:
            rows, kwargs = self._phrase_siding_rows(kwargs)
            phrases = [row.get("phrase") for row in rows]
            scores = self._load_info_yaml_rows("scores.yml")
            rec = scores[0] if scores else {}
            cluster_ids = rec.get("cluster_ids")
            if cluster_ids_missing(cluster_ids):
                codebook = self._codebook_parquet_path()
                if codebook is not None and codebook.exists():
                    try:
                        frame = pd.read_parquet(codebook)
                        if "cluster_ids" in frame.columns and len(frame):
                            cluster_ids = frame.iloc[0]["cluster_ids"]
                    except Exception:
                        cluster_ids = None
                else:
                    cluster_ids = None
            try:
                kinds = hard_lens_labels(
                    rec.get("responsibilities"),
                    cluster_ids,
                    rec.get("topic_labels"),
                )
            except Exception as exc:
                md = (
                    "Could not build hard lens labels from scores / codebook "
                    f"({exc}). Run 03_vq and 04_grain, then Save."
                )
                return {}, [], [], [], md, 0
            if len(kinds) != len(phrases):
                md = (
                    f"Hard lens length {len(kinds)} != {len(phrases)} phrases. "
                    "Re-Save 02_embed so pack order matches phrases.yml, "
                    "then refit 03_vq."
                )
                return {}, [], [], [], md, 0
        return _run(phrases, kinds, **kwargs)

    def _llm_classify_grounds(self, text, points=None, **kwargs):
        """Part B classify. ``points`` is the unit's ``extraction_phrases``.

        07 joins 02's unit-grained extract cache as ``data:`` (same
        ``unit_id`` index) and passes that column through ``row_args``.
        Do not open ``phrases.yml`` here — that table is phrase grain.
        """
        kwargs.pop("unit_id", None)
        return llm_classify_grounds(text, points, **kwargs)


    def prep_all(self, interface, data):
        """
        Prepare all compute entries for use.
        
        This method extends the parent class method to handle different computation types.
        
        :param interface: The interface to be used.
        :type interface: lynguine.config.interface.Interface
        :param data: The data object to be used.
        :type data: lynguine.assess.data.CustomDataFrame
        :return: None
        """
        for comptype in ["precompute", "compute", "postcompute"]:
            if comptype in interface:
                if type(interface[comptype]) is list:
                    computes = interface[comptype]
                else:
                    computes = [interface[comptype]]
                for compute in computes:
                    self._computes[comptype].append(
                        self.prep(compute, data)
                    )
            
    def copy_screen_capture(self) -> bytes:
        """
        Return an image of the most recent screenshot.

        :return: An image of the most recent screenshot.
        :rtype: bytes
        """
        filename = most_recent_screen_shot()
        with open(filename, 'rb') as file:
            image = file.read()
        return image
    
    def preprocess(self, data, interface=None):
        """
        Run all preprocess computations.
        
        This method extends the parent class functionality for preprocessing data.

        :param data: The data to be processed.
        :type data: lynguine.assess.data.CustomDataFrame
        :param interface: The interface to be used. Without one, only the parent's
            stored operations run.
        :type interface: lynguine.config.interface.Interface
        :return: None
        """
        super().preprocess(data, interface)
        if interface is None or "compute" not in interface:
            return
        ##### Copied raw need to run on all elements.
        ## preprocess
        for op in ["preprocessor", "augmentor", "sorter"]:
            if op in interface["compute"]:
                computes = interface["compute"][op]
                if not isinstance(computes, list):
                    computes = [computes]
                for compute in computes:
                    compute_prep = self.prep(compute, data)
                    fargs = compute_prep["args"]
                    if "field" in compute:
                        data[compute["field"]] = compute_prep["function"](data, **fargs)
                    else:
                        compute_prep["function"](data, **fargs)
                        
        # Filter
        filt = pd.Series(True, index=data.index)
        if "filter" in interface["compute"]:
            computes = interface["compute"]["filter"]
            if not isinstance(computes, list):
                computes = [computes]
            for compute in computes:
                compute_prep = self.prep(compute, data)
                fargs = compute_prep["args"]
                newfilt = compute_prep["function"](data, **fargs)
                filt = (filt & newfilt)
            data.filter_rows(filt)

    def run(self, data, interface, *, index=None, selector=None, subindex=None):
        """
        Run the compute operations on the data.
        
        This method extends the parent class implementation by storing the interface
        configuration so that LLM functions can access it.
        
        :param data: The data to be processed.
        :type data: lynguine.assess.data.CustomDataFrame
        :param interface: The interface defining the compute operations.
        :type interface: lynguine.config.interface.Interface or dict
        :param index: The record to compute, passed on if given (lynguine CIP-0040).
        :param selector: For a series, the column that tells its entries apart.
        :param subindex: For a series, the entry to compute.
        :return: None
        """
        # Store interface for LLM functions to access
        self.interface = interface
        self._data = data
        super().run(data, interface, **_given(index, selector, subindex))

    def call(self, plan):
        """Run *plan* as lynguine does and attach the LLM replies it made (CIP-0030).

        :return: :class:`ReferiaComputeOutcome` whose ``llm_replies`` holds one
            :class:`referia.util.llm.LLMReply` per ``LLMManager.call``, in order.
        """
        from ...util.llm import collect_llm_replies

        with collect_llm_replies() as replies:
            outcome = super().call(plan)
        return ReferiaComputeOutcome(
            ok=outcome.ok,
            value=outcome.value,
            error=outcome.error,
            llm_replies=tuple(replies),
        )

    def _registered_entry(self, name):
        """The registry entry for *name*, or an empty dict when there is none."""
        cache = self.__dict__.setdefault("_record_entry_cache", {})
        if name not in cache:
            cache[name] = next(
                (f for f in self._compute_functions_list() if f.get("name") == name),
                {},
            )
        return cache[name]

    def plan(self, data, compute, *, index=None, selector=None, subindex=None):
        """Plan as lynguine does; while row records are collected, add their inputs (CIP-0030).

        *index*, *selector* and *subindex* are passed on if given (lynguine CIP-0040).
        """
        from ..row_records import collecting_row_records

        plan = super().plan(data, compute, **_given(index, selector, subindex))
        if plan is None or not collecting_row_records() or not isinstance(compute, dict):
            return plan
        data_args = tuple(
            str(name)
            for key in _DATA_ARG_KEYS
            if isinstance(compute.get(key), dict)
            for name in compute[key]
        )
        entry = self._registered_entry(plan.function_name)
        version = entry.get("version")
        return ReferiaComputePlan(
            **{f.name: getattr(plan, f.name) for f in dataclass_fields(ComputePlan)},
            record_fn=entry.get("function"),
            data_args=data_args,
            record_version=None if version is None else str(version),
        )

    def apply(self, data, plan, outcome):
        """Apply as lynguine does, then record how the row's value was made (CIP-0030).

        A record is kept only for a successful outcome that wrote fields, and
        only while a populate batch is collecting records.
        """
        super().apply(data, plan, outcome)
        from ..row_records import add_row_record, collecting_row_records, record_from_plan

        if not outcome.ok or not plan.columns or not collecting_row_records():
            return
        try:
            add_row_record(record_from_plan(plan, outcome))
        except Exception as exc:
            log.warning(f"Could not build row record for {plan.function_name}: {exc}")
    
    def run_onchange(self, data, index, column):
        """
        Run computations triggered by changes to a specific data column.
        
        This method is called when a value in a specific column is modified. It runs any
        compute functions that are registered to respond to changes in that column.
        The method passes control to the parent class implementation after logging the event.
        
        :param data: The data frame containing the changed value.
        :type data: lynguine.assess.data.CustomDataFrame
        :param index: The index of the row where the change occurred.
        :type index: int, str, or other valid index type
        :param column: The name of the column where the change occurred.
        :type column: str
        :return: None
        :rtype: None
        
        .. note::
            This method provides a hook for reactive computations. When integrated with
            the Reviewer class, it allows for automatic updates to dependent values
            when input values change.
            
        **Example**:
        
        .. code-block:: python
        
            compute.run_onchange(data, 0, 'score')  # When the 'score' column changes
        """
        log.debug(f"Running onchange for {column} at index {index} (not yet implemented).")        
        super().run_onchange(data, index, column)
    
    def _compute_functions_list(self) -> list[dict]:
        """
        Return the YAML-callable compute registry.

        CIP-0028 Wave 3 / REQ-001B: no parallel referia YAML admission.
        Registry is lynguine access ∪ vongole-admitted only (composed on
        ``lynguine.Compute`` under restricted/unrestricted). Review-domain
        helpers remain as Python APIs (imports and ``self._…`` methods);
        they are not YAML-callable.

        :return: Parent registry entries only
        :rtype: list of dict

        .. seealso::
            :meth:`lynguine.assess.compute.Compute._compute_functions_list`
        """
        return super()._compute_functions_list()

    def _subject_grain_propose_split(
        self,
        embeddings,
        responsibilities,
        phrases=None,
        focus_topic="T0",
        sigma2: float = 0.05,
        em_accept: int = 40,
        mass_threshold: float = 0.05,
        n_children: int = 2,
        topic_labels=None,
        topic_parent=None,
        seed: int = 0,
        label_model: str = "stub",
        label_prompt=None,
        n_exemplars: int = 8,
        temperature: float = 0.2,
        cluster_method: str = "mppca",
        **_kwargs,
    ):
        """Propose a soft split, then name provisional children when not stub.

        Geometry / pending / undo come from
        :func:`subject_grain_propose_split`. Offline ``label_model=stub``
        keeps ``«Parent» → (unnamed t)`` placeholders; any other model
        runs :meth:`_subject_grain_name_focus_topic` so Focus / Topics /
        the Plotly overlay show real titles immediately after Propose.
        """
        packed = dict(
            subject_grain_propose_split(
                embeddings,
                responsibilities,
                phrases=phrases,
                focus_topic=focus_topic,
                sigma2=sigma2,
                em_accept=em_accept,
                mass_threshold=mass_threshold,
                n_children=n_children,
                topic_labels=topic_labels,
                topic_parent=topic_parent,
                seed=seed,
                cluster_method=cluster_method,
            )
        )
        model = str(label_model or "stub").strip().lower()
        if model in ("", "stub", "none", "off"):
            log.info(
                "subject_grain_propose_split: geometry only "
                f"(label_model={label_model!r}); children stay provisional"
            )
            return packed

        log.info(
            "subject_grain_propose_split: naming provisional children "
            f"with model={label_model!r}"
        )
        labels, parent, tree, uq_spec, uq_by_topic, pending = (
            self._subject_grain_name_focus_topic(
                phrases=phrases,
                responsibilities=packed["responsibilities"],
                focus_topic=packed["focus_topic"],
                topic_labels=packed["topic_labels"],
                topic_parent=packed["topic_parent"],
                topic_keys=packed["topic_keys"],
                label_prompt=label_prompt,
                label_model=label_model,
                pending_proposal=packed["pending_proposal"],
                uq_spec=packed["uq_spec"],
                uq_by_topic=packed["uq_by_topic"],
                n_exemplars=n_exemplars,
                temperature=temperature,
            )
        )
        packed.update(
            {
                "uq_spec": uq_spec,
                "uq_by_topic": uq_by_topic,
                "topic_labels": labels,
                "topic_parent": parent,
                "topic_tree": tree,
                "pending_proposal": pending,
            }
        )
        return packed

    def _subject_grain_ensure_seed_names(
        self,
        phrases,
        responsibilities,
        focus_topic="T0",
        topic_labels=None,
        topic_parent=None,
        topic_keys=None,
        label_prompt=None,
        label_model="stub",
        n_exemplars: int = 8,
        temperature: float = 0.2,
        **_kwargs,
    ):
        """Name provisional seed labels on open; no-op when already titled.

        Unlike an explicit Name click, this never re-LLMs a topic that already
        has a human title. Returns ``(topic_labels, topic_parent, topic_tree)``.
        """
        from referia.assess.compute.mppca import format_topic_tree_markdown
        from referia.assess.compute.topic_naming import _is_provisional_label

        labels = dict(topic_labels) if isinstance(topic_labels, dict) else {}
        keys = [str(k) for k in (topic_keys or list(labels.keys()))]
        if not keys and labels:
            keys = [str(k) for k in labels.keys()]
        provisional = [
            key
            for key in keys
            if _is_provisional_label(labels.get(key, key), key)
        ]
        model = str(label_model or "stub").strip().lower()
        if not provisional or model in ("", "stub", "none", "off"):
            focus = str(focus_topic) if str(focus_topic) in keys else (
                keys[0] if keys else "T0"
            )
            parent = (
                {str(k): (None if v in (None, "", "null") else str(v))
                 for k, v in topic_parent.items()}
                if isinstance(topic_parent, dict)
                else {key: None for key in keys}
            )
            tree = format_topic_tree_markdown(
                keys,
                labels,
                parent,
                focus,
                responsibilities=responsibilities,
            )
            log.info(
                "subject_grain_ensure_seed_names: skip LLM "
                f"(provisional={provisional!r} model={label_model!r})"
            )
            return labels, parent, tree

        log.info(
            "subject_grain_ensure_seed_names: naming "
            f"{provisional} with model={label_model!r}"
        )
        labels_out, parent_out, tree, *_ = self._subject_grain_name_focus_topic(
            phrases=phrases,
            responsibilities=responsibilities,
            focus_topic=focus_topic,
            topic_labels=labels,
            topic_parent=topic_parent,
            topic_keys=keys,
            label_prompt=label_prompt,
            label_model=label_model,
            n_exemplars=n_exemplars,
            temperature=temperature,
        )
        return labels_out, parent_out, tree

    def _subject_grain_name_one_topic(
        self,
        phrases,
        responsibilities,
        focus_topic,
        label_prompt,
        label_model,
        *,
        n_exemplars: int = 8,
        temperature: float = 0.2,
    ) -> tuple[str, str]:
        """Return ``(topic_key, label)`` for one topic via stub or live LLM."""
        prompt, exemplars, focus = subject_grain_prepare_label(
            phrases,
            responsibilities,
            focus_topic=focus_topic,
            label_prompt=label_prompt,
            n_exemplars=n_exemplars,
        )
        model = str(label_model or "stub").strip()
        use_live = (
            model.lower() not in {"", "stub", "none", "offline", "fake"}
            and LLM_AVAILABLE
            and get_llm_manager is not None
        )
        if use_live:
            try:
                llm_config = (
                    getattr(self, "interface", {}).get("llm", {})
                    if hasattr(self, "interface")
                    else {}
                )
                manager = get_llm_manager(llm_config)
                reply = manager.call(
                    prompt=prompt,
                    model=model,
                    temperature=float(temperature),
                    system_prompt=(
                        "You name soft consultation topics for human analysts. "
                        "Reply with JSON only: {\"label\": \"...\", \"description\": \"...\"}."
                    ),
                )
                return focus, subject_grain_parse_label_reply(reply, exemplars)
            except Exception as exc:  # noqa: BLE001 — surface failure to UI
                log.warning(
                    f"subject_grain_name_focus_topic: LLM failed for {focus} ({exc})"
                )
                raise ComputeError(
                    f"LLM naming failed for {focus} (model={model}): {exc}"
                ) from exc
        return focus, subject_grain_stub_label(exemplars, focus)

    def _subject_grain_name_focus_topic(
        self,
        phrases,
        responsibilities,
        focus_topic="T0",
        topic_labels=None,
        topic_parent=None,
        topic_keys=None,
        label_prompt=None,
        label_model="stub",
        pending_proposal=None,
        uq_spec=None,
        uq_by_topic=None,
        n_exemplars: int = 8,
        temperature: float = 0.2,
        **_kwargs,
    ):
        """Name focus + unnamed Propose children via stub or live LLM.

        Catalogue writes: ``topic_labels``, remapped ``topic_parent``, and
        derived ``topic_tree``. When a pending split overlay is present,
        also rewrites ``uq_spec`` / ``uq_by_topic`` / ``pending_proposal``
        display names so Plotly stops showing ``(unnamed…)``. Controls
        ``label_prompt`` / ``label_model`` are inputs and are never
        returned. Propose does not call an LLM — it only leaves
        ``(unnamed…)`` placeholders; this action fills them.
        """
        keys_to_name = subject_grain_keys_needing_names(
            topic_labels, focus_topic, topic_keys
        )
        log.info(
            f"subject_grain_name_focus_topic: focus={focus_topic} "
            f"model={label_model} keys_to_name={keys_to_name}"
        )
        labels = topic_labels
        parent = topic_parent
        tree = None
        for key in keys_to_name:
            named_key, label = self._subject_grain_name_one_topic(
                phrases,
                responsibilities,
                key,
                label_prompt,
                label_model,
                n_exemplars=n_exemplars,
                temperature=temperature,
            )
            log.info(
                f"subject_grain_name_focus_topic: named {named_key} → {label!r}"
            )
            labels, parent, tree = subject_grain_apply_focus_label(
                labels,
                named_key,
                label,
                topic_parent=parent,
                topic_keys=topic_keys,
                responsibilities=responsibilities,
            )
        if tree is None:
            # Nothing to name — still refresh derived view.
            labels, parent, tree = subject_grain_apply_focus_label(
                topic_labels,
                focus_topic,
                (
                    (topic_labels or {}).get(str(focus_topic), str(focus_topic))
                    if isinstance(topic_labels, dict)
                    else str(focus_topic)
                ),
                topic_parent=topic_parent,
                topic_keys=topic_keys,
                responsibilities=responsibilities,
            )

        uq_out = uq_spec
        uq_map = uq_by_topic
        pending_out = pending_proposal
        if isinstance(pending_proposal, dict) and pending_proposal:
            children = list(pending_proposal.get("children") or [])
            if children and isinstance(labels, dict):
                from referia.util.plotly_figures import (
                    relabel_proposed_split_plotly_spec,
                )

                child_display = [
                    str(labels.get(str(ck), ck)) for ck in children
                ]
                # Soft split replaces the parent topic with children, so
                # pending.parent often collides with a child key. Prefer a
                # live named parent when the key is still distinct; otherwise
                # keep the sealed Propose parent_label. Always sanitize so a
                # nested provisional never remains in the overlay title.
                from referia.assess.compute.topic_naming import (
                    _is_provisional_label,
                    _short_parent_for_placeholder,
                )

                parent_display = (
                    pending_proposal.get("parent_label") or "parent"
                )
                parent_key = pending_proposal.get("parent")
                children_set = {str(c) for c in children}
                if (
                    parent_key is not None
                    and str(parent_key) not in children_set
                    and isinstance(labels, dict)
                    and str(parent_key) in labels
                ):
                    parent_display = labels[str(parent_key)]
                parent_display = _short_parent_for_placeholder(
                    parent_display, parent_key
                )
                if _is_provisional_label(parent_display, parent_key):
                    # Seed parent after soft split — title uses short form;
                    # children carry the LLM names.
                    log.info(
                        "subject_grain_name_focus_topic: sanitized "
                        f"provisional overlay parent → {parent_display!r}"
                    )

                base_spec = uq_spec
                if not isinstance(base_spec, dict) and isinstance(
                    uq_by_topic, dict
                ):
                    focus = pending_proposal.get("focus") or children[0]
                    base_spec = uq_by_topic.get(str(focus)) or uq_by_topic.get(
                        children[0]
                    )
                if isinstance(base_spec, dict):
                    uq_out = relabel_proposed_split_plotly_spec(
                        base_spec,
                        child_labels=child_display,
                        parent_label=str(parent_display),
                    )
                    log.info(
                        "subject_grain_name_focus_topic: relabelled pending "
                        f"overlay children={child_display} "
                        f"parent={parent_display!r}"
                    )
                    if isinstance(uq_by_topic, dict):
                        uq_map = dict(uq_by_topic)
                        for ck in children:
                            uq_map[str(ck)] = uq_out
                    pending_out = dict(pending_proposal)
                    pending_out["parent_label"] = str(parent_display)
                    he = pending_out.get("history_entry")
                    if isinstance(he, dict):
                        he = dict(he)
                        he["parent_label"] = str(parent_display)
                        pending_out["history_entry"] = he

        return labels, parent, tree, uq_out, uq_map, pending_out
    
    def _llm_functions_list(self) -> list[dict]:
        """
        Build LLM helper descriptors (Python API catalog).

        CIP-0028 Wave 3 / REQ-001B: these entries are **not** appended to the
        YAML-callable registry. Call helpers from notebooks/drivers or via
        ``self`` methods; YAML only resolves lynguine access ∪ vongole-admitted
        names. Requires LLM extras (``uv sync --extra llm --group dev``) and
        API keys when invoked.

        :return: A list of dictionaries, each containing:
                 
                 * name (str): Helper name (not YAML-callable under sole mode)
                 * function (callable): The actual function to be called
                 * default_args (dict): Default arguments for the function
                 * docstr (str): Documentation string for the function
        :rtype: list of dict
        
        .. note::
            All LLM functions support these common arguments:
            
            * model (str): Model to use (e.g., 'gpt-4o-mini', 'claude-3-haiku-20240307')
            * temperature (float): Sampling temperature 0-1, higher = more creative
            * max_tokens (int): Maximum tokens in response
            * system_prompt (str): System prompt to guide the LLM's behavior
            * use_cache (bool): Whether to use cached responses (default: True)
            
        .. seealso::
            :class:`referia.util.llm.LLMManager` : Core LLM management class
        """
        
        def llm_complete(text: str, model: str = "gpt-4o-mini", temperature: float = 0.7,
                        max_tokens: int | None = None, system_prompt: str | None = None, **kwargs) -> str:
            """
            General-purpose LLM text completion.
            
            :param text: Input text/prompt
            :param model: Model to use
            :param temperature: Sampling temperature (0-1)
            :param max_tokens: Maximum tokens in response
            :param system_prompt: System prompt
            :return: LLM response text
            """
            llm_config = getattr(self, 'interface', {}).get("llm", {}) if hasattr(self, 'interface') else {}
            manager = get_llm_manager(llm_config)
            return manager.call(
                prompt=text,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                system_prompt=system_prompt,
                **kwargs
            )
        
        def llm_summarise(text: str, model: str = "gpt-4o-mini", temperature: float = 0.3,
                         max_tokens: int = 150, system_prompt: str | None = None, **kwargs) -> str:
            """
            Summarise text using an LLM.
            
            :param text: Text to summarise
            :param model: Model to use (default: gpt-4o-mini for cost efficiency)
            :param temperature: Sampling temperature (default: 0.3 for consistency)
            :param max_tokens: Maximum tokens in summary
            :param system_prompt: Custom system prompt
            :return: Summary text
            """
            if system_prompt is None:
                system_prompt = (
                    "You are an expert at summarising text concisely while preserving "
                    "key information. Provide a clear, factual summary."
                )
            
            prompt = f"Summarise the following text:\n\n{text}"
            llm_config = getattr(self, 'interface', {}).get("llm", {}) if hasattr(self, 'interface') else {}
            manager = get_llm_manager(llm_config)
            return manager.call(
                prompt=prompt,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                system_prompt=system_prompt,
                **kwargs
            )
        
        def llm_extract(text: str, extraction_type: str, model: str = "gpt-4o-mini",
                       temperature: float = 0.2, system_prompt: str | None = None, **kwargs) -> str:
            """
            Extract structured information from text.
            
            :param text: Text to extract from
            :param extraction_type: What to extract (e.g., 'key points', 'action items')
            :param model: Model to use
            :param temperature: Sampling temperature (default: 0.2 for precision)
            :param system_prompt: Custom system prompt
            :return: Extracted information
            """
            if system_prompt is None:
                system_prompt = (
                    "You are an expert at extracting structured information from text. "
                    "Provide clear, factual extractions."
                )
            
            prompt = f"Extract {extraction_type} from the following text:\n\n{text}"
            llm_config = getattr(self, 'interface', {}).get("llm", {}) if hasattr(self, 'interface') else {}
            manager = get_llm_manager(llm_config)
            return manager.call(
                prompt=prompt,
                model=model,
                temperature=temperature,
                system_prompt=system_prompt,
                **kwargs
            )
        
        def llm_classify(text: str, categories: list, model: str = "gpt-4o-mini",
                        temperature: float = 0.1, system_prompt: str | None = None, **kwargs) -> str:
            """
            Classify text into one of the provided categories.
            
            :param text: Text to classify
            :param categories: List of possible categories
            :param model: Model to use
            :param temperature: Sampling temperature (default: 0.1 for consistency)
            :param system_prompt: Custom system prompt
            :return: Selected category
            """
            if system_prompt is None:
                system_prompt = (
                    "You are an expert at classifying text. Select the most appropriate "
                    "category and respond with only the category name."
                )
            
            categories_str = ", ".join(f"'{c}'" for c in categories)
            prompt = (
                f"Classify the following text into one of these categories: {categories_str}\n\n"
                f"Text: {text}\n\n"
                f"Category:"
            )
            llm_config = getattr(self, 'interface', {}).get("llm", {}) if hasattr(self, 'interface') else {}
            manager = get_llm_manager(llm_config)
            return manager.call(
                prompt=prompt,
                model=model,
                temperature=temperature,
                system_prompt=system_prompt,
                **kwargs
            )
        
        def llm_chat(text: str, context: str | None = None, model: str = "gpt-4o-mini",
                    temperature: float = 0.7, system_prompt: str | None = None, **kwargs) -> str:
            """
            Chat-style interaction with context.
            
            :param text: User message
            :param context: Previous conversation context
            :param model: Model to use
            :param temperature: Sampling temperature
            :param system_prompt: System prompt
            :return: Assistant response
            """
            if system_prompt is None:
                system_prompt = "You are a helpful assistant."
            
            if context:
                prompt = f"Context: {context}\n\nUser: {text}\n\nAssistant:"
            else:
                prompt = text
            
            llm_config = getattr(self, 'interface', {}).get("llm", {}) if hasattr(self, 'interface') else {}
            manager = get_llm_manager(llm_config)
            return manager.call(
                prompt=prompt,
                model=model,
                temperature=temperature,
                system_prompt=system_prompt,
                **kwargs
            )
        
        def llm_pdf_review(filename: str, directory: str = "", review_type: str = "general",
                          max_chars: int = 30000, model: str = "gpt-4o-mini",
                          temperature: float = 0.3, system_prompt: str | None = None,
                          include_history: bool = False, history: str | None = None,
                          **kwargs) -> str:
            """
            Extract text from a PDF and generate an LLM-based review/summary.
            
            Combines pdf_extract_text with LLM capabilities to automatically generate
            reviews or summaries of PDF content. Perfect for thesis chapter reviews,
            document analysis, or automated commenting.
            
            Optionally includes previous conversation history as context, enabling
            reviews that build on prior analysis or avoid repetition.
            
            :param filename: PDF filename to review
            :param directory: Directory containing the PDF
            :param review_type: Type of review ('general', 'strengths', 'weaknesses', 'technical', 'summary', 'questions')
            :param max_chars: Maximum characters to extract from PDF (for LLM context limits)
            :param model: LLM model to use
            :param temperature: Sampling temperature
            :param system_prompt: Custom system prompt (overrides review_type)
            :param include_history: If True, include conversation history as context (default: False)
            :param history: Previous conversation text to include as context (optional)
            :return: LLM-generated review text
            
            **Example**:
            
            .. code-block:: yaml
            
                compute:
                  - function: llm_pdf_review
                    field: ch1GeneralComments
                    view_args:
                      filename:
                        display: "{Name}_thesis_ch1.pdf"
                    args:
                      directory: "$HOME/Documents/theses/examined"
                      review_type: "general"
                      model: "gpt-4o-mini"
            """
            # Extract text from PDF
            text = pdf_extract_text(filename, directory=directory, max_chars=max_chars)
            
            if not text:
                return ""
            
            # Build prompt with optional history
            prompt_parts = []
            
            # Add conversation history if enabled and available
            if include_history and history and str(history).strip():
                prompt_parts.append("## Previous Conversation\n\n")
                prompt_parts.append(str(history))
                prompt_parts.append("\n\n---\n\n")
            
            # Add document text
            prompt_parts.append("## Document Content\n\n")
            prompt_parts.append(text)
            
            full_prompt = "".join(prompt_parts)
            
            # Set system prompt based on review type if not provided
            if system_prompt is None:
                prompts = {
                    "general": (
                        "You are an expert academic reviewer. Provide a concise, constructive "
                        "general comment on the following text. Focus on clarity, structure, "
                        "and key contributions. Keep your response under 200 words."
                    ),
                    "strengths": (
                        "You are an expert academic reviewer. Identify and describe the key "
                        "strengths of the following text. Focus on methodology, contribution, "
                        "clarity, and rigor. Keep your response under 200 words."
                    ),
                    "weaknesses": (
                        "You are an expert academic reviewer. Identify constructive areas for "
                        "improvement in the following text. Be specific and helpful. "
                        "Keep your response under 200 words."
                    ),
                    "technical": (
                        "You are an expert technical reviewer. Provide a detailed technical "
                        "assessment of the following text. Focus on methodology, correctness, "
                        "and technical rigor. Keep your response under 250 words."
                    ),
                    "summary": (
                        "You are an expert at summarizing academic text. Provide a clear, "
                        "concise summary of the key points, methods, and findings. "
                        "Keep your response under 150 words."
                    ),
                    "questions": (

                        "You are an academic domain expert. You want to explore the authors "
                        "understanding of their work and the broader context. Provide three "
                        "general questions and 3 more detailed questions that would allow "
                        "the author to demonstrate both their general understanding and "
                        "their detailed understanding of this work."
                        "Keep your response under 150 words."
                    ),
                        
                }
                system_prompt = prompts.get(review_type, prompts["general"])
            
            # Generate review using LLM
            llm_config = getattr(self, 'interface', {}).get("llm", {}) if hasattr(self, 'interface') else {}
            manager = get_llm_manager(llm_config)
            
            return manager.call(
                prompt=full_prompt,
                model=model,
                temperature=temperature,
                system_prompt=system_prompt,
                max_tokens=300,  # Reasonable length for a review
                **kwargs
            )
        
        def llm_custom_query(custom_prompt: str, filename: str, 
                            start_page: int | None = None, end_page: int | None = None,
                            directory: str = "",
                            model: str = "gpt-4o-mini", 
                            max_chars: int = 50000,
                            temperature: float = 0.7,
                            system_prompt: str | None = None,
                            include_query: bool = False,
                            include_history: bool = False,
                            history: str | None = None,
                            **kwargs) -> str:
            """
            Answer a custom user prompt about a chapter using LLM.
            
            Extracts text from a PDF chapter and combines it with a user-provided
            prompt to generate a custom LLM response. This enables flexible 
            exploration of chapter content with arbitrary questions.
            
            Optionally includes previous conversation history as context, enabling
            follow-up questions that reference earlier exchanges.
            
            :param custom_prompt: The user's custom prompt/question (extracted from data via row_args)
            :param filename: PDF filename for the chapter
            :param start_page: First page to read, counted from the first page of the file (optional)
            :param end_page: Last page to read, counted in the same way (optional)
            :param directory: Directory containing the PDF
            :param model: LLM model to use (default: gpt-4o-mini)
            :param max_chars: Maximum characters to extract from PDF
            :param temperature: LLM temperature (default: 0.7)
            :param system_prompt: Optional system prompt to guide LLM behavior
            :param include_query: If True, include the question before the response (default: False)
            :param include_history: If True, include conversation history as context (default: False)
            :param history: Previous conversation text to include as context (optional)
            :return: LLM response text or error message (with question if include_query=True)
            
            **Example**:
            
            .. code-block:: yaml
            
                - type: Textarea
                  field: chapter1CustomPrompt
                  args:
                    description: "Ask a question about Chapter 1"
                    placeholder: "e.g., What are the key methodological contributions?"
                
                - type: Textarea
                  field: chapter1CustomResponse
                  args:
                    description: "LLM Response"
                
                - type: PopulateButton
                  args:
                    description: "Ask LLM"
                    target: chapter1CustomResponse
                    compute:
                      field: chapter1CustomResponse
                      function: llm_custom_query
                      view_args:
                        filename:
                          display: "{Name}_thesis.pdf"
                      row_args:
                        custom_prompt: chapter1CustomPrompt
                        start_page: Chapter1FP
                        end_page: Chapter1LP
                      args:
                        directory: $HOME/Documents/theses/examined/
                        model: "gpt-4o-mini"

            Here ``filename`` is the whole thesis. If each chapter is its own PDF, leave
            out ``start_page`` and ``end_page``: the chapter's page numbers in the thesis
            are not page numbers in that file.
            """
            # 1. Check the user's custom prompt
            if not custom_prompt or not str(custom_prompt).strip():
                return "⚠️ Please enter a question in the prompt field above."
            
            custom_prompt = str(custom_prompt).strip()
            
            # 2. Extract chapter text from PDF
            try:
                chapter_text = pdf_extract_text(
                    filename=filename,
                    directory=directory,
                    start_page=start_page,
                    end_page=end_page,
                    max_chars=max_chars
                )
                
                if not chapter_text or not chapter_text.strip():
                    message = f"⚠️ Could not extract text from {filename}"
                    if notempty(start_page) or notempty(end_page):
                        message += (
                            f" (start_page={start_page}, end_page={end_page}, "
                            "counted from the first page of this file)"
                        )
                    return message
                    
            except Exception as e:
                log.error(f"Error extracting PDF in llm_custom_query: {str(e)}")
                return f"❌ Error extracting PDF: {str(e)}"
            
            # 3. Build prompt with optional history
            prompt_parts = []
            
            # Add conversation history if enabled and available
            if include_history and history and str(history).strip():
                prompt_parts.append("## Previous Conversation\n\n")
                prompt_parts.append(str(history))
                prompt_parts.append("\n\n---\n\n")
            
            # Add chapter context
            prompt_parts.append("## Chapter Content\n\n")
            prompt_parts.append(chapter_text)
            prompt_parts.append("\n\n---\n\n")
            
            # Add current question
            prompt_parts.append("## Current Question\n\n")
            prompt_parts.append(custom_prompt)
            
            full_prompt = "".join(prompt_parts)
            
            # 4. Query LLM
            try:
                llm_config = getattr(self, 'interface', {}).get("llm", {}) if hasattr(self, 'interface') else {}
                manager = get_llm_manager(llm_config)
                
                # Use default system prompt if not provided
                if system_prompt is None:
                    system_prompt = (
                        "You are a helpful assistant analyzing academic thesis chapters. "
                        "Provide clear, structured answers to questions about the content. "
                        "Be specific and cite relevant parts of the text when appropriate."
                    )
                
                response = manager.call(
                    prompt=full_prompt,
                    model=model,
                    temperature=temperature,
                    system_prompt=system_prompt,
                    **kwargs
                )
                
                # Format output with question if requested
                if include_query:
                    return f"**Question:** {custom_prompt}\n\n**Response:** {response}"
                else:
                    return response
                
            except LLMError as e:
                log.error(f"LLM error in llm_custom_query: {str(e)}")
                return f"❌ LLM Error: {str(e)}"
            except Exception as e:
                log.error(f"Unexpected error in llm_custom_query: {str(e)}")
                return f"❌ Unexpected error: {str(e)}"
        
        return [
            {
                "name": "llm_complete",
                "function": llm_complete,
                "default_args": {
                    "model": "gpt-4o-mini",
                    "temperature": 0.7,
                },
                "docstr": "General-purpose LLM text completion.",
            },
            {
                "name": "llm_summarise",
                "function": llm_summarise,
                "default_args": {
                    "model": "gpt-4o-mini",
                    "temperature": 0.3,
                    "max_tokens": 150,
                },
                "docstr": "Summarise text using an LLM.",
            },
            {
                "name": "llm_extract",
                "function": llm_extract,
                "default_args": {
                    "model": "gpt-4o-mini",
                    "temperature": 0.2,
                },
                "docstr": "Extract structured information from text using an LLM.",
            },
            {
                "name": "llm_classify",
                "function": llm_classify,
                "default_args": {
                    "model": "gpt-4o-mini",
                    "temperature": 0.1,
                },
                "docstr": "Classify text into categories using an LLM.",
            },
            {
                "name": "llm_chat",
                "function": llm_chat,
                "default_args": {
                    "model": "gpt-4o-mini",
                    "temperature": 0.7,
                },
                "docstr": "Chat-style interaction with context using an LLM.",
            },
            {
                "name": "llm_pdf_review",
                "function": llm_pdf_review,
                "default_args": {
                    "model": "gpt-4o-mini",
                    "temperature": 0.3,
                    "max_chars": 30000,
                    "review_type": "general",
                },
                "docstr": "Extract text from PDF and generate LLM-based review/summary.",
            },
            {
                "name": "llm_custom_query",
                "function": llm_custom_query,
                "default_args": {
                    "model": "gpt-4o-mini",
                    "temperature": 0.7,
                    "max_chars": 50000,
                    "directory": "",
                    "include_query": False,
                },
                "docstr": "Answer a custom user prompt about a chapter using LLM.",
            },
        ]

