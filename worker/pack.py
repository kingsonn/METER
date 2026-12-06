"""Pack identity: the fingerprint a lab cites to know it scored the same items.

Two builds agree on ``pack.id`` only when the generator sources, the run seed,
the spec count and the gate constants all match, so a published score can be
traced to the exact code that produced the pixels.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from worker.gates import admission

PACK_VERSION = "1"
ROOT = Path(__file__).resolve().parents[1]

GENERATOR_SOURCES = [
    "worker/mix.py",
    "worker/world/spec.py",
    "worker/tasks/compile.py",
    "worker/tasks/ir.py",
    "worker/render/scene.py",
    "worker/gates/admission.py",
    "worker/verify/oracles.py",
    "worker/verify/tiera.py",
    "worker/verify/dedupe.py",
]


def source_hashes(paths: list[str] | None = None) -> dict[str, str]:
    return {
        p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest()[:16]
        for p in (paths or GENERATOR_SOURCES)
    }


def gate_version() -> str:
    """Fingerprint of the admission thresholds, so a gate tweak changes the pack."""
    payload = json.dumps(
        {
            "min_glyph_px": admission.MIN_GLYPH_PX,
            "min_contrast": admission.MIN_CONTRAST,
            "min_contrast_primary": admission.MIN_CONTRAST_PRIMARY,
            "degraded_glyph_px": admission.DEGRADED_GLYPH_PX,
            "degraded_contrast": admission.DEGRADED_CONTRAST,
            "degraded_contrast_primary": admission.DEGRADED_CONTRAST_PRIMARY,
            "gates": [g[0] for g in admission.GATES],
            "max_share": 0.45,
        },
        sort_keys=True,
    )
    return "g" + hashlib.sha256(payload.encode()).hexdigest()[:8]


def pack_identity(run_seed: int, n_specs: int) -> dict[str, Any]:
    sources = source_hashes()
    gate = gate_version()
    payload = json.dumps(
        {"version": PACK_VERSION, "seed": run_seed, "specs": n_specs, "gate": gate, "sources": sources},
        sort_keys=True,
    )
    digest = hashlib.sha256(payload.encode()).hexdigest()[:16]
    return {
        "id": f"pk{PACK_VERSION}-{digest}",
        "version": PACK_VERSION,
        "seed": run_seed,
        "specs": n_specs,
        "gate_version": gate,
        "generator_sha256": hashlib.sha256(
            json.dumps(sources, sort_keys=True).encode()
        ).hexdigest()[:16],
        "sources": sources,
        "note": "Same id means the same generator, seed, spec count and gate constants. "
        "A rebuild that changes any of them is a new pack, not a new sample of this one.",
    }
