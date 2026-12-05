"""Brownian coverage walk for the MPPCA lens components (siding on 04_grain).

The VQ walk (CIP-001A) asks whether codebook cells are compact in many 2-D
views. This is the same question for the lens mixture: does each fitted
PPCA component's Gaussian cover the cells it claims, in random planes, or
only in the plane where the PCA snapshot happened to look good?

Read-only. Components are re-fitted from the current responsibilities ``R``
(one weighted-PPCA M-step, fixed shared sigma^2), so nothing here writes to
the grain store.
"""

from __future__ import annotations

from typing import Any, Sequence

import numpy as np

from .grain_catalogue import as_embedding_matrix, phrase_list
from .mppca import fit_weighted_ppca
from .vq import _as_bool, _as_float, _as_int, _spec_for_store

__all__ = ["ppca_coverage_walk", "ppca_coverage_walk_spec"]

# chi-square(2) quantile for a 95% ellipse; the Mahalanobis^2 cut-off.
_CHI2_2_95 = 5.991464547107979


def _plane_cov(fit: dict, P: np.ndarray, sigma2: float) -> np.ndarray:
    """Project the PPCA covariance ``s2 I + U (L - s2) U^T`` onto plane ``P``."""
    cov = sigma2 * np.eye(2)
    U = np.asarray(fit.get("U_q"))
    lam = np.asarray(fit.get("lambdas_q"), float).ravel()
    if U.ndim == 2 and U.shape[1] > 0 and lam.size:
        A = P.T @ U  # (2, q)
        cov = cov + (A * np.clip(lam - sigma2, 0.0, None)[None, :]) @ A.T
    return cov


def _stiefel_qr(U: np.ndarray) -> np.ndarray:
    q, _ = np.linalg.qr(U)
    for j in range(q.shape[1]):
        if q[0, j] < 0:
            q[:, j] *= -1.0
    return q


def ppca_coverage_walk_spec(
    C: np.ndarray,
    R: np.ndarray,
    fits: Sequence[dict],
    sigma2: float,
    *,
    names: Sequence[str] | None = None,
    phrases: Sequence[str] | None = None,
    n_frames: int = 48,
    speed: float = 0.08,
    subspace: int = 8,
    linger: bool = True,
    seed: int = 0,
    ellipse_n: int = 40,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return ``(figure_spec, stats)`` for the component coverage walk."""
    from referia.util.plotly_figures import (
        _UQ_PALETTE,
        _ellipse_polyline,
        stiefel_step_scale,
    )

    m, d = C.shape
    L = R.shape[1]
    hard = np.argmax(R, axis=1).astype(int)
    mean_c = C.mean(axis=0)
    Cc = C - mean_c
    _, svals, Vt = np.linalg.svd(Cc, full_matrices=False)
    q = int(max(2, min(int(subspace), Vt.shape[0])))
    V = Vt[:q].T  # (d, q) orthonormal leading-variance subspace of the codebook
    Cq = Cc @ V
    var_q = (svals[:q] ** 2) / max(m, 1)

    mus = np.vstack([np.asarray(f["mu"], float) for f in fits])  # (L, d)
    mus_q = (mus - mean_c) @ V
    names = list(names) if names is not None else [f"lens {j}" for j in range(L)]
    names = (names + [f"lens {j}" for j in range(len(names), L)])[:L]
    phrases = phrase_list(phrases, m)
    hover = []
    for i in range(m):
        t = " ".join(str(phrases[i]).split()) or "—"
        hover.append(f"{names[hard[i]]}: {t[:72]}")
    colours = [_UQ_PALETTE[int(h) % len(_UQ_PALETTE)] for h in hard]
    mass = R.sum(axis=0)
    size = 10.0 + 8.0 * np.sqrt(np.clip(mass, 1e-6, None) / max(float(mass.max()), 1e-6))

    rng = np.random.default_rng(int(seed))
    U = np.zeros((q, 2))
    U[0, 0] = 1.0
    U[1, 1] = 1.0
    frames: list[dict[str, Any]] = []
    cover_frames = np.zeros(n_frames)
    cover_lens = np.zeros((n_frames, L))
    first: dict[str, Any] = {}

    for t in range(n_frames):
        z2 = Cq @ U
        plane_var = float(z2.var(axis=0).sum())
        if t > 0:
            sigma = stiefel_step_scale(speed, plane_var, bool(linger))
            z = rng.normal(size=(q, 2)) * sigma
            z = z - U @ (U.T @ z)
            U = _stiefel_qr(U + z)
            z2 = Cq @ U
        P = V @ U  # (d, 2) plane in ambient space
        cx = (mus_q @ U)
        ex: list[float | None] = []
        ey: list[float | None] = []
        inside = np.zeros(m, dtype=bool)
        for j in range(L):
            cov = _plane_cov(fits[j], P, sigma2)
            poly = _ellipse_polyline(cx[j], cov * _CHI2_2_95, n=ellipse_n)
            if poly is not None:
                ex.extend(poly[0] + [None])
                ey.extend(poly[1] + [None])
            members = np.where(hard == j)[0]
            if members.size == 0:
                cover_lens[t, j] = np.nan
                continue
            diff = z2[members] - cx[j]
            try:
                inv = np.linalg.inv(cov)
            except np.linalg.LinAlgError:
                inv = np.linalg.pinv(cov)
            maha = np.einsum("ij,jk,ik->i", diff, inv, diff)
            ok = maha <= _CHI2_2_95
            inside[members] = ok
            cover_lens[t, j] = float(ok.mean())
        cover_frames[t] = float(inside.mean())
        out_idx = np.where(~inside)[0]
        frame = {
            "name": str(t),
            "data": [
                {"x": z2[:, 0].tolist(), "y": z2[:, 1].tolist()},
                {"x": cx[:, 0].tolist(), "y": cx[:, 1].tolist()},
                {"x": ex, "y": ey},
                {"x": z2[out_idx, 0].tolist(), "y": z2[out_idx, 1].tolist()},
            ],
            "layout": {
                "title": {
                    "text": (
                        f"PPCA component coverage — {100 * cover_frames[t]:.0f}% "
                        f"of cells inside own 95% ellipse (frame {t})"
                    )
                }
            },
        }
        frames.append(frame)
        if not first:
            first = frame

    dt = 90
    steps = [
        {
            "args": [
                [str(t)],
                {
                    "frame": {"duration": 0, "redraw": True},
                    "mode": "immediate",
                    "transition": {"duration": 0},
                },
            ],
            "label": str(t),
            "method": "animate",
        }
        for t in range(n_frames)
    ]
    spec = {
        "data": [
            {
                "type": "scatter",
                "mode": "markers",
                "name": "cells",
                "x": first["data"][0]["x"],
                "y": first["data"][0]["y"],
                "marker": {"color": colours, "size": 7, "opacity": 0.7},
                "text": hover,
                "hovertemplate": "%{text}<extra></extra>",
                "showlegend": False,
            },
            {
                "type": "scatter",
                "mode": "markers",
                "name": "components",
                "x": first["data"][1]["x"],
                "y": first["data"][1]["y"],
                "marker": {
                    "symbol": "diamond",
                    "size": size.tolist(),
                    "color": [_UQ_PALETTE[j % len(_UQ_PALETTE)] for j in range(L)],
                    "line": {"width": 1, "color": "#0b0b0b"},
                },
                "text": [f"{names[j]} · mass {mass[j]:.1f}" for j in range(L)],
                "hovertemplate": "%{text}<extra></extra>",
                "showlegend": False,
            },
            {
                "type": "scatter",
                "mode": "lines",
                "name": "95% ellipse",
                "x": first["data"][2]["x"],
                "y": first["data"][2]["y"],
                "line": {"color": "#5a6a7a", "width": 1},
                "hoverinfo": "skip",
                "showlegend": False,
            },
            {
                "type": "scatter",
                "mode": "markers",
                "name": "uncovered",
                "x": first["data"][3]["x"],
                "y": first["data"][3]["y"],
                "marker": {
                    "symbol": "circle-open",
                    "size": 14,
                    "line": {"width": 2, "color": "#c0262d"},
                },
                "hoverinfo": "skip",
                "showlegend": False,
            },
        ],
        "layout": {
            "title": {
                "text": first["layout"]["title"]["text"],
                "x": 0.0,
                "xanchor": "left",
                "font": {"size": 14, "color": "#0b0b0b"},
            },
            "xaxis": {
                "title": "plane 1",
                "zeroline": False,
                "scaleanchor": "y",
                "scaleratio": 1,
            },
            "yaxis": {"title": "plane 2", "zeroline": False},
            "plot_bgcolor": "white",
            "paper_bgcolor": "white",
            "margin": {"l": 50, "r": 20, "t": 70, "b": 70},
            "updatemenus": [
                {
                    "type": "buttons",
                    "showactive": False,
                    "x": 0.0,
                    "y": 1.16,
                    "xanchor": "left",
                    "yanchor": "top",
                    "direction": "left",
                    "pad": {"r": 10, "t": 0},
                    "buttons": [
                        {
                            "label": "Play",
                            "method": "animate",
                            "args": [
                                None,
                                {
                                    "frame": {"duration": dt, "redraw": True},
                                    "fromcurrent": True,
                                    "transition": {"duration": 0},
                                },
                            ],
                        },
                        {
                            "label": "Pause",
                            "method": "animate",
                            "args": [
                                [None],
                                {
                                    "frame": {"duration": 0, "redraw": False},
                                    "mode": "immediate",
                                    "transition": {"duration": 0},
                                },
                            ],
                        },
                    ],
                }
            ],
            "sliders": [
                {
                    "active": 0,
                    "y": 0.0,
                    "x": 0.12,
                    "len": 0.75,
                    "pad": {"t": 30, "b": 0},
                    "currentvalue": {"prefix": "frame ", "xanchor": "right"},
                    "steps": steps,
                }
            ],
        },
        "frames": frames,
    }
    stats = {
        "cover_frames": cover_frames,
        "cover_lens": cover_lens,
        "q_subspace": q,
        "subspace_variance_share": float(var_q.sum() / max(float((svals ** 2).sum() / max(m, 1)), 1e-12)),
    }
    return spec, stats


def _variance_explained(C: np.ndarray, w: np.ndarray, fit: dict) -> float:
    """Share of a lens's weighted cell variance carried by its q PPCA factors."""
    w = np.asarray(w, float).ravel()
    ws = float(w.sum())
    if ws <= 0:
        return float("nan")
    mu = np.asarray(fit["mu"], float)
    Xc = C - mu
    total = float((w * (Xc ** 2).sum(axis=1)).sum() / ws)
    U = np.asarray(fit.get("U_q"))
    if total <= 0 or U.ndim != 2 or U.shape[1] == 0:
        return 0.0
    proj = Xc @ U
    return float((w * (proj ** 2).sum(axis=1)).sum() / ws / total)


def ppca_coverage_walk(
    codebook_embeddings,
    responsibilities,
    codebook_phrases=None,
    topic_keys=None,
    topic_labels=None,
    sigma2: float = 0.001,
    vq_walk_speed: float = 0.08,
    vq_walk_frames: int = 48,
    vq_walk_subspace: int = 8,
    vq_walk_linger: Any = True,
    seed: int = 0,
    **_kwargs,
):
    """Coverage walk for the MPPCA lens components of the current grain.

    Return order: ``ppca_walk_spec`` (JSON string), ``ppca_coverage_md``,
    ``ppca_coverage_mean`` (mean over frames of the share of cells inside
    their own lens's 95% ellipse).
    """
    C = as_embedding_matrix(codebook_embeddings)
    R = np.asarray(responsibilities, dtype=float)
    if C.ndim != 2 or C.shape[0] < 3:
        raise ValueError("need at least 3 codebook cells for a walk")
    if R.ndim != 2 or R.shape[0] != C.shape[0] or R.shape[1] < 1:
        raise ValueError(
            f"responsibilities {R.shape} must be (m, L) for codebook m={C.shape[0]}"
        )
    s2 = _as_float(sigma2, 0.001)
    if s2 <= 0:
        raise ValueError(f"sigma2 must be positive, got {sigma2}")
    L = R.shape[1]
    fits = [fit_weighted_ppca(C, R[:, j], s2, seed=_as_int(seed, 0)) for j in range(L)]

    keys = list(topic_keys) if topic_keys is not None else []
    labels = topic_labels if isinstance(topic_labels, dict) else {}
    names = [str(labels.get(k, k)) for k in keys][:L]

    frames_n = _as_int(vq_walk_frames, 48)
    spec, stats = ppca_coverage_walk_spec(
        C,
        R,
        fits,
        s2,
        names=names,
        phrases=phrase_list(codebook_phrases, C.shape[0]),
        n_frames=frames_n,
        speed=_as_float(vq_walk_speed, 0.08),
        subspace=_as_int(vq_walk_subspace, 8),
        linger=_as_bool(vq_walk_linger, True),
        seed=_as_int(seed, 0),
    )

    cf = stats["cover_frames"]
    cl = stats["cover_lens"]
    hard = np.argmax(R, axis=1)
    all_names = (names + [f"lens {j}" for j in range(len(names), L)])[:L]
    rows = [
        "| lens | cells | q factors | variance in q | own-ellipse coverage (min / mean / max over planes) |",
        "|---|---:|---:|---:|---|",
    ]
    for j in range(L):
        n_j = int((hard == j).sum())
        ve = _variance_explained(C, R[:, j], fits[j])
        if n_j == 0:
            cov_txt = "no hard members"
        else:
            col = cl[:, j]
            cov_txt = f"{np.nanmin(col):.2f} / {np.nanmean(col):.2f} / {np.nanmax(col):.2f}"
        rows.append(
            f"| {all_names[j]} | {n_j} | {int(fits[j]['q'])} | {ve:.2f} | {cov_txt} |"
        )
    saturated = [
        all_names[j]
        for j in range(L)
        if (hard == j).sum() >= 2 and int(fits[j]["q"]) >= int((hard == j).sum()) - 1
    ]
    warn = ""
    if saturated:
        warn = (
            "\n\n**Saturated:** "
            + ", ".join(saturated)
            + " keep q ≥ cells − 1 factors, so the component spans its own "
            "cells exactly and high coverage is close to guaranteed. Raise σ² "
            "(fewer factors survive) before reading the coverage as evidence."
        )
    md = (
        f"**Coverage over {frames_n} planes** (σ² = {s2:g}): "
        f"{cf.mean():.2f} of cells sit inside their own lens's 95% ellipse "
        f"on average (worst plane {cf.min():.2f}, best {cf.max():.2f}). "
        f"The walk stays in the leading {stats['q_subspace']}-d subspace of the "
        f"codebook, which holds {stats['subspace_variance_share']:.2f} of its variance.\n\n"
        + "\n".join(rows)
        + warn
        + "\n\nA 95% ellipse of a well-specified Gaussian should cover about 0.95 "
        "of its members. Coverage far below that in most planes means the "
        "component is too narrow or the lens is not Gaussian; coverage near 1 "
        "with a large ellipse means σ² or the factors are too generous."
    )
    return _spec_for_store(spec), md, float(cf.mean())
