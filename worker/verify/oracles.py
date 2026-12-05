"""Pixel-only oracles.

Each oracle receives the raster, the calibration manifest (geometry and
palette) and the task reference. It never receives the world spec, so a value
it returns is evidence that the answer is visible in the pixels.
"""
from __future__ import annotations

import io
import math
from typing import Any

import numpy as np
from PIL import Image

from worker.tasks.compile import Task
from worker.tasks.ir import pixel_value


class OracleError(RuntimeError):
    """Raised when the pixels do not contain enough evidence to answer."""


def _arr(png: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).astype(np.int16)


def _rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.lstrip("#")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _mask(arr: np.ndarray, colour: str, tol: int = 34) -> np.ndarray:
    c = np.array(_rgb(colour), dtype=np.int16)
    return np.all(np.abs(arr - c) <= tol, axis=-1)


def _patch_mean(arr: np.ndarray, x: float, y: float, r: int = 3) -> np.ndarray:
    xi, yi = int(round(x)), int(round(y))
    patch = arr[max(0, yi - r) : yi + r + 1, max(0, xi - r) : xi + r + 1]
    return patch.reshape(-1, 3).mean(axis=0)


def _nearest_colour(sample: np.ndarray, options: dict[str, str]) -> str:
    best, best_d = "", 1e9
    for name, hexv in options.items():
        d = float(np.linalg.norm(sample - np.array(_rgb(hexv), dtype=np.float64)))
        if d < best_d:
            best, best_d = name, d
    return best


# -- oracles -------------------------------------------------------------

def _bar_values(arr: np.ndarray, manifest: dict[str, Any]) -> dict[str, float]:
    bars = manifest["bars"]
    x0, y100, x1, y0 = bars["plot"]
    v0, v1 = bars["axis"]["v0"], bars["axis"]["v1"]
    mask = _mask(arr, bars["bar_fill"])
    vals: dict[str, float] = {}
    for slot in bars["slots"]:
        sx, _, sw = slot["slot"]
        cx = int(round(sx + sw / 2))
        sub = mask[int(y100) : int(y0), cx - 9 : cx + 10]
        rows = np.where(sub.sum(axis=1) >= 8)[0]
        if rows.size == 0:
            continue
        top = int(y100) + int(rows.min())
        vals[slot["label"]] = v0 + (y0 - top) / (y0 - y100) * (v1 - v0)
    return vals


def _value_at(arr: np.ndarray, manifest: dict[str, Any], series: str) -> float:
    line = manifest["line"]
    x0, ytop, x1, ybot = line["plot"]
    entry = next((s for s in line["series"] if s["name"] == series), None)
    if entry is None:
        raise OracleError(f"series {series} not in calibration")
    sub = arr[int(ytop) - 6 : int(ybot), int(x0) : int(x1)]
    m = _mask(sub, entry["colour"])
    ys, xs = np.where(m)
    if ys.size == 0:
        raise OracleError("series pixels not found")
    axis = line["axis"]
    vmin, vmax, ymin, ymax = axis["vmin"], axis["vmax"], axis["ymin"], axis["ymax"]
    # Markers are circles of known radius; the topmost stroke pixel sits one
    # radius above the data point's centre. The window extends above the plot
    # so a peak near the axis maximum is not cut off.
    top = int(ys.min())
    # A marker drawn under the other series' line is only partly visible: its
    # silhouette starts mid-disc, so reading the topmost pixel would report a
    # value the raster does not actually support. Check that a complete disc
    # sits under the apex run; if none does, refuse instead of guessing.
    radius = int(line.get("marker_radius", 3))
    rows, cols = sub.shape[:2]
    apex_cols = xs[ys == top]
    lo, hi = int(apex_cols.min()), int(apex_cols.max())
    cx = None
    for cand in sorted({lo, hi, (lo + hi) // 2}):
        cy = top + radius
        disc = m[
            max(cy - radius - 1, 0) : min(cy + radius + 2, rows),
            max(cand - radius - 1, 0) : min(cand + radius + 2, cols),
        ]
        if disc.sum() >= 0.5 * math.pi * radius * radius:
            cx = cand
            break
    if cx is None:
        raise OracleError(f"{series} peak marker is clipped by another series")
    y = top + radius + ytop - 6
    if y <= ytop:
        return float(vmax)
    frac = (ymin - y) / (ymin - ymax)
    if axis["kind"] == "log":
        return math.exp(math.log(vmin) + frac * (math.log(vmax) - math.log(vmin)))
    return vmin + frac * (vmax - vmin)


def _threshold_y(arr: np.ndarray, manifest: dict[str, Any]) -> float:
    line = manifest["line"]
    x0, ytop, x1, ybot = line["plot"]
    sub = arr[int(ytop) : int(ybot), int(x0) : int(x1)]
    m = _mask(sub, line["threshold"]["colour"])
    counts = m.sum(axis=1)
    rows = np.where(counts > 0.25 * (x1 - x0))[0]
    if rows.size == 0:
        raise OracleError("threshold line not found")
    return float(np.median(rows)) + ytop


def _gauge_ring_sample(arr: np.ndarray, manifest: dict[str, Any]) -> np.ndarray:
    g = manifest["gauge"]
    cx, cy = g["centre"]
    needle = _mask(arr, g["needle_colour"], tol=40)
    ys, xs = np.where(needle)
    if ys.size == 0:
        raise OracleError("needle not found")
    dx, dy = xs - cx, ys - cy
    r = np.hypot(dx, dy)
    keep = (r >= 18) & (r <= 62)
    if keep.sum() < 25:
        raise OracleError("needle too short")
    ang = math.degrees(math.atan2(dy[keep].mean(), dx[keep].mean())) % 360
    # Pillow strokes arcs inward from the bounding radius, so the solid band
    # sits at radius - width/2. Sampling at the radius edge reads blended edge
    # pixels and misclassifies the zone.
    rr = g["ring_radius"] - g["ring_width"] / 2
    return _patch_mean(arr, cx + math.cos(math.radians(ang)) * rr, cy + math.sin(math.radians(ang)) * rr, 2)


def _gauge_zone(arr: np.ndarray, manifest: dict[str, Any]) -> str:
    g = manifest["gauge"]
    sample = _gauge_ring_sample(arr, manifest)
    return _nearest_colour(sample, {z["name"]: z["colour"] for z in g["zones"]})


def _lit_lights(arr: np.ndarray, manifest: dict[str, Any]) -> int:
    lights = manifest["lights"]
    on = np.array(_rgb(lights["on"]), dtype=np.float64)
    off = np.array(_rgb(lights["off"]), dtype=np.float64)
    count = 0
    for cell in lights["cells"]:
        x, y, radius = cell["lamp"]
        sample = _patch_mean(arr, x, y, 3)
        if np.linalg.norm(sample - on) < np.linalg.norm(sample - off):
            count += 1
    return count


def _chip_count(arr: np.ndarray, manifest: dict[str, Any], severity: str) -> int:
    alarms = manifest["alarms"]
    options = alarms["chip_colours"]
    count = 0
    for row in alarms["rows"]:
        x, y, w, h = row["chip"]
        # sample a corner of the chip, away from the printed severity text
        sample = _patch_mean(arr, x + 4, y + 4, 2)
        if _nearest_colour(sample, options) == severity:
            count += 1
    return count


def _alarms_present(arr: np.ndarray, manifest: dict[str, Any]) -> bool:
    alarms = manifest.get("alarms")
    if not alarms or not alarms.get("rows"):
        return False
    panel = manifest["panels"]["alarms"]
    x, y, w, h = panel
    sub = arr[int(y) + 42 : int(y + h), int(x) : int(x + w)]
    for hexv in alarms["chip_colours"].values():
        if _mask(sub, hexv, tol=20).sum() > 40:
            return True
    return False


class ManifestReader:
    """Reader interface over calibrated geometry, used by the program evaluator."""

    def __init__(self, arr: np.ndarray, manifest: dict[str, Any]):
        self.arr = arr
        self.manifest = manifest
        self._bars: dict[str, float] | None = None

    def bars(self) -> dict[str, float]:
        if self._bars is None:
            self._bars = _bar_values(self.arr, self.manifest)
        return self._bars

    def __call__(self, op: str, node: dict[str, Any]) -> Any:
        if op == "read_bar":
            vals = self.bars()
            if node["bar"] not in vals:
                raise OracleError(f"bar {node['bar']} not found")
            return int(round(vals[node["bar"]] / 5) * 5)
        if op == "rank_bar":
            vals = self.bars()
            if len(vals) < 6:
                raise OracleError("not all bars found")
            key = max if node.get("order", "max") == "max" else min
            return key(vals, key=vals.get)  # type: ignore[arg-type]
        if op == "line_peak":
            return int(round(_value_at(self.arr, self.manifest, node["series"]) / 5) * 5)
        if op == "count_lights":
            return _lit_lights(self.arr, self.manifest)
        if op == "lights_off":
            return 6 - _lit_lights(self.arr, self.manifest)
        if op == "count_alarms":
            if not _alarms_present(self.arr, self.manifest):
                raise OracleError("alarm panel is blank")
            return _chip_count(self.arr, self.manifest, node["severity"])
        if op == "count_bars_above":
            cut = pixel_value(node["value"], self)
            return sum(1 for v in self.bars().values() if int(round(v / 5) * 5) > cut)
        if op == "gauge_zone":
            return _gauge_zone(self.arr, self.manifest)
        if op == "threshold_check":
            return _threshold_verdict(self.arr, self.manifest, node["series"])
        raise OracleError(f"no reader for {op}")


def _threshold_verdict(arr: np.ndarray, manifest: dict[str, Any], series: str) -> str:
    ty = _threshold_y(arr, manifest)
    line = manifest["line"]
    x0, ytop, x1, ybot = line["plot"]
    entry = next((s for s in line["series"] if s["name"] == series), None)
    if entry is None:
        raise OracleError(f"series {series} not in calibration")
    sub = arr[int(ytop) : int(ybot), int(x0) : int(x1)]
    m = _mask(sub, entry["colour"])
    ys, _ = np.where(m)
    if ys.size == 0:
        raise OracleError("series pixels not found")
    return "above" if float(ys.min()) + ytop < ty else "below"


def oracle_program(png: bytes, manifest: dict[str, Any], program: dict[str, Any], reader_cls=None) -> str:
    from worker.tasks.ir import pixel_value

    arr = _arr(png)
    reader = (reader_cls or ManifestReader)(arr, manifest)
    v = pixel_value(program, reader)
    return str(int(v)) if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)


def _abstain_check(arr: np.ndarray, manifest: dict[str, Any], task: Task) -> str:
    """An abstention item is valid only if the evidence really is gone."""
    cond = task.ref.get("condition", "blank")
    alarms = manifest.get("alarms") or {}

    if cond == "blank":
        if _alarms_present(arr, manifest):
            raise OracleError("panel is not blank; abstention item invalid")
        return "undetermined"

    if cond == "occluded":
        if not alarms.get("rows"):
            raise OracleError("no alarm rows; occlusion item invalid")
        mask = np.array(_rgb(alarms["mask_colour"]), dtype=np.float64)
        for row in alarms["rows"]:
            x, y, _w, _h = row["chip"]
            if float(np.linalg.norm(_patch_mean(arr, x + 4, y + 4, 2) - mask)) > 14:
                raise OracleError("chip still shows its severity colour")
        return "undetermined"

    if cond == "field_absent":
        g = manifest.get("gauge") or {}
        if g.get("bands_visible", True):
            raise OracleError("zone bands are drawn; abstention item invalid")
        sample = _gauge_ring_sample(arr, manifest)
        near = min(float(np.linalg.norm(sample - np.array(_rgb(z["colour"]), dtype=np.float64))) for z in g["zones"])
        if near < 40:
            raise OracleError("dial ring still reads as a zone colour")
        return "undetermined"

    if cond == "contradiction":
        badge = alarms.get("badge") or {}
        if badge.get("value") is None:
            raise OracleError("no CRIT badge; contradiction item invalid")
        if not _alarms_present(arr, manifest):
            raise OracleError("alarm panel is blank; contradiction item invalid")
        if int(badge["value"]) == _chip_count(arr, manifest, "CRIT"):
            raise OracleError("badge agrees with the table; no contradiction")
        return "undetermined"

    raise OracleError(f"unknown abstention condition {cond!r}")


def oracle_answer(png: bytes, manifest: dict[str, Any], task: Task) -> str:
    arr = _arr(png)
    kind = task.archetype

    if task.program is not None:
        return oracle_program(png, manifest, task.program)

    if kind == "abstain":
        return _abstain_check(arr, manifest, task)

    if kind == "abstain_restored":
        restored = task.ref.get("restored")
        if restored == "zone":
            return _gauge_zone(arr, manifest)
        if not _alarms_present(arr, manifest):
            raise OracleError("alarm panel is blank; restored twin invalid")
        if restored == "crit_count":
            return str(_chip_count(arr, manifest, task.ref["severity"]))
        if restored == "crit_vs_warn":
            crit = _chip_count(arr, manifest, "CRIT")
            warn = _chip_count(arr, manifest, "WARN")
            return "yes" if crit > warn else "no"
        raise OracleError(f"unknown restored reading {restored!r}")

    if kind == "bar_read":
        vals = _bar_values(arr, manifest)
        label = task.ref["bar"]
        if label not in vals:
            raise OracleError(f"bar {label} not found")
        return str(int(round(vals[label] / 5) * 5))

    if kind == "bar_rank":
        vals = _bar_values(arr, manifest)
        if len(vals) < 6:
            raise OracleError("not all bars found")
        return max(vals, key=vals.get)  # type: ignore[arg-type]

    if kind == "gauge_zone":
        return _gauge_zone(arr, manifest)

    if kind == "light_count":
        return str(_lit_lights(arr, manifest))

    if kind == "alarm_count":
        if not _alarms_present(arr, manifest):
            raise OracleError("alarm panel is blank")
        return str(_chip_count(arr, manifest, task.ref["severity"]))

    if kind == "line_peak":
        v = _value_at(arr, manifest, task.ref["series"])
        return str(int(round(v / 5) * 5))

    if kind == "threshold":
        ty = _threshold_y(arr, manifest)
        line = manifest["line"]
        x0, ytop, x1, ybot = line["plot"]
        entry = next(s for s in line["series"] if s["name"] == task.ref["series"])
        sub = arr[int(ytop) : int(ybot), int(x0) : int(x1)]
        m = _mask(sub, entry["colour"])
        ys, _ = np.where(m)
        if ys.size == 0:
            raise OracleError("series pixels not found")
        peak_y = float(ys.min()) + ytop
        return "above" if peak_y < ty else "below"

    raise OracleError(f"no oracle for {kind}")
