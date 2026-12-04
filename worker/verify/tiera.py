"""Tier-A oracle: calibration-light readers.

Tier B (``oracles.ManifestReader``) trusts the renderer's manifest: element
rects, palette and axis mapping all come from the same code that drew the
pixels, so agreement is partly tautological. Tier A keeps one coarse hint per
panel — which 60px cell the panel sits in — and re-derives everything else from
the raster:

* palette colours, by clustering the panel's pixels;
* element positions, by scanning the resulting masks;
* the value axis, by OCR of the printed tick labels (template match against the
  same mono font, which is part of the rendering convention, like a known tick
  style).

What Tier A cannot do is reported, not guessed: label text under bars is not
OCR'd, so ``bar_read``/``bar_rank``/``gauge_gated_rank`` stay on Tier B.
"""
from __future__ import annotations

import io
import math
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from worker.render.scene import FONT_REG
from worker.verify.oracles import OracleError

TEXT_LUM = 105  # tick labels are MUTED (#98A1AC) on #171B21
CELL = 60
_DIGITS = ["0", "5", "10", "25", "50", "75", "100", "150", "200", "250", "300", "400", "500"]
_templates: dict[tuple[str, int], np.ndarray] = {}


def _hsv(arr: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    a = arr.astype(np.float32) / 255.0
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    diff = mx - mn
    h = np.zeros_like(mx)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    mask = diff > 1e-6
    idx = (mx == r) & mask
    h[idx] = ((g[idx] - b[idx]) / diff[idx]) % 6
    idx = (mx == g) & mask
    h[idx] = (b[idx] - r[idx]) / diff[idx] + 2
    idx = (mx == b) & mask
    h[idx] = (r[idx] - g[idx]) / diff[idx] + 4
    h = (h * 60) % 360
    s = np.where(mx > 0, diff / np.maximum(mx, 1e-6), 0)
    return h, s, mx


def _luma(arr: np.ndarray) -> np.ndarray:
    a = arr.astype(np.float32)
    return 0.2126 * a[:, :, 0] + 0.7152 * a[:, :, 1] + 0.0722 * a[:, :, 2]


def _template(s: str, size: int) -> np.ndarray:
    key = (s, size)
    if key in _templates:
        return _templates[key]
    font = ImageFont.truetype(FONT_REG, size)
    img = Image.new("L", (120, 30), 0)
    d = ImageDraw.Draw(img)
    d.text((2, 2), s, font=font, fill=255)
    a = np.asarray(img)
    ys, xs = np.where(a > 60)
    crop = a[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    _templates[key] = crop.astype(np.float32) / 255.0
    return _templates[key]


def _score(crop: np.ndarray, templ: np.ndarray) -> float:
    """IoU of two binary glyph strips, searched over ±1px shifts."""
    c = (crop > 0.55).astype(np.float32)
    t = (templ > 0.55).astype(np.float32)
    if c.size == 0 or t.size == 0:
        return 0.0
    ch, cw = c.shape
    th, tw = t.shape
    H, W = max(ch, th) + 2, max(cw, tw) + 2
    canvas_t = np.zeros((H, W), np.float32)
    canvas_t[1 : 1 + th, 1 : 1 + tw] = t
    best = 0.0
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            canvas_c = np.zeros((H, W), np.float32)
            y0 = 1 + dy + (th - ch) // 2
            x0 = 1 + dx + (tw - cw) // 2
            if y0 < 0 or x0 < 0 or y0 + ch > H or x0 + cw > W:
                continue
            canvas_c[y0 : y0 + ch, x0 : x0 + cw] = c
            inter = np.minimum(canvas_c, canvas_t).sum()
            union = np.maximum(canvas_c, canvas_t).sum()
            if union:
                best = max(best, float(inter / union))
    return best


def ocr_number(crop: np.ndarray) -> float:
    """Best template match for a small tick-label crop (binary float array)."""
    best, val = 0.0, None
    for s in _DIGITS:
        for size in (8, 9, 10, 11, 12):
            sc = _score(crop, _template(s, size))
            if sc > best:
                best, val = sc, float(s)
    if val is None or best < 0.8:
        raise OracleError(f"axis label unreadable (best {best:.2f})")
    return val


def _fit_circle(xs: np.ndarray, ys: np.ndarray) -> tuple[float, float, float]:
    """Algebraic (Kasa) circle fit over arc pixels."""
    a = np.column_stack([xs, ys, np.ones_like(xs)])
    b = xs**2 + ys**2
    sol, *_ = np.linalg.lstsq(a, b, rcond=None)
    cx = sol[0] / 2
    cy = sol[1] / 2
    r = math.sqrt(max(sol[2] + cx**2 + cy**2, 1.0))
    return float(cx), float(cy), float(r)


def _components(mask: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Bounding boxes of 4-connected regions, via run-length union-find."""
    parent: dict[int, int] = {}

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    runs: list[tuple[int, int, int, int]] = []  # id, row, start, end
    prev: list[tuple[int, int, int]] = []  # id, start, end
    for y in range(mask.shape[0]):
        xs = np.where(mask[y])[0]
        cur: list[tuple[int, int, int]] = []
        if xs.size:
            cuts = np.where(np.diff(xs) > 1)[0]
            starts = np.concatenate(([0], cuts + 1))
            ends = np.concatenate((cuts, [xs.size - 1]))
            for s, e in zip(starts, ends):
                a, b = int(xs[s]), int(xs[e])
                rid = len(runs)
                runs.append((rid, y, a, b))
                parent[rid] = rid
                for pid, pa, pb in prev:
                    if pa <= b + 1 and a <= pb + 1:
                        union(rid, pid)
                cur.append((rid, a, b))
        prev = cur
    boxes: dict[int, list[int]] = {}
    for rid, y, a, b in runs:
        r = find(rid)
        if r not in boxes:
            boxes[r] = [a, y, b + 1, y + 1]
        else:
            bx = boxes[r]
            bx[0] = min(bx[0], a)
            bx[1] = min(bx[1], y)
            bx[2] = max(bx[2], b + 1)
            bx[3] = max(bx[3], y + 1)
    return [tuple(v) for v in boxes.values()]


class TierAReader:
    """Reader interface over pixels with a 60px panel hint."""

    def __init__(self, arr: np.ndarray, manifest: dict[str, Any], frame: dict[str, Any] | None = None):
        self.arr = arr
        self.h, self.w = arr.shape[:2]
        self.hue, self.sat, self.val = _hsv(arr)
        self.lum = _luma(arr)
        self.frame = frame or {}
        self.hints = {k: (round(v[0] / CELL), round(v[1] / CELL)) for k, v in manifest["panels"].items()}
        self._panels: dict[str, tuple[int, int, int, int]] = {}
        self._bars: dict[str, float] | None = None
        self._axis: dict[str, tuple[float, float, bool]] = {}

    # -- panel location ----------------------------------------------------
    def panel(self, name: str) -> tuple[int, int, int, int]:
        """Panel rectangle found by flood-filling the panel body nearest the hint.

        Panels share a body colour that is distinct from the canvas colour, so
        connected regions of "panel body or panel header" are exactly the five
        panels. The 60px hint only selects which region; its exact rect comes
        from the region's bounding box, not from the manifest.
        """
        if name in self._panels:
            return self._panels[name]
        body = np.array([23, 27, 33])
        head = np.array([28, 34, 42])
        m = np.all(np.abs(self.arr.astype(int) - body) <= 2, axis=2) | np.all(
            np.abs(self.arr.astype(int) - head) <= 2, axis=2
        )
        comps = _components(m)
        if not comps:
            raise OracleError("no panels found")
        cx, cy = self.hints[name]
        hx, hy = min(cx * CELL + CELL // 2, self.w - 1), min(cy * CELL + CELL // 2, self.h - 1)
        best = None
        for (x0, y0, x1, y1) in comps:
            if x1 - x0 < 120 or y1 - y0 < 120:
                continue
            dx = max(x0 - hx, 0, hx - x1)
            dy = max(y0 - hy, 0, hy - y1)
            d = dx * dx + dy * dy
            if best is None or d < best[0]:
                best = (d, (x0, y0, x1, y1))
        if best is None:
            raise OracleError(f"panel {name} not found near hint")
        rect = best[1]
        self._panels[name] = rect
        return rect

    def _sub(self, rect: tuple[int, int, int, int]) -> tuple[np.ndarray, ...]:
        x0, y0, x1, y1 = rect
        return (
            self.arr[y0:y1, x0:x1],
            self.hue[y0:y1, x0:x1],
            self.sat[y0:y1, x0:x1],
            self.val[y0:y1, x0:x1],
            self.lum[y0:y1, x0:x1],
        )

    def _dominant(self, rect, *, min_sat=0.25, min_frac=0.004) -> list[np.ndarray]:
        rgb, _, sat, val, _ = self._sub(rect)
        cols, counts = np.unique(rgb.reshape(-1, 3), axis=0, return_counts=True)
        keep = []
        for c, n in zip(cols, counts):
            if n < min_frac * rgb.shape[0] * rgb.shape[1]:
                continue
            h, s, v = _hsv(c.reshape(1, 1, 3))
            if s[0, 0] >= min_sat and v[0, 0] >= 0.15:
                keep.append((int(n), c))
        keep.sort(reverse=True)
        return [c for _, c in keep[:8]]

    # -- axis --------------------------------------------------------------
    def _plot_rows(self, panel: str) -> tuple[float, float, float]:
        """Top, bottom and left edge of the plotted area, from the gridlines."""
        x0, y0, x1, y1 = self.panel(panel)
        rgb = self.arr[y0:y1, x0:x1]
        grid = np.array([36, 43, 52])
        m = np.all(np.abs(rgb.astype(int) - grid) <= 2, axis=2)
        rows = np.where(m.sum(axis=1) > 0.35 * (x1 - x0))[0]
        if rows.size < 2:
            frame = np.array([42, 49, 58])
            fm = np.all(np.abs(rgb.astype(int) - frame) <= 3, axis=2)
            rr = np.where(fm.sum(axis=1) > 0.5 * (x1 - x0))[0]
            if rr.size < 2:
                raise OracleError(f"plot area of {panel} not found")
            return float(rr.min() + y0), float(rr.max() + y0), float(x0 + 40)
        return float(rows.min() + y0), float(rows.max() + y0), float(x0 + 40)

    def _plot(self, panel: str) -> tuple[int, int, int, int]:
        x0, y0, x1, y1 = self.panel(panel)
        top, bot, _ = self._plot_rows(panel)
        return x0 + 44, int(top), x1 - 24, int(bot)

    def _frame(self, panel: str) -> tuple[float, float, float, bool]:
        key = f"{panel}_vmin"
        f = self.frame or {}
        vmin = float(f.get(key, 0.0))
        vmax = float(f.get(f"{panel}_vmax", 100.0))
        is_log = f.get(f"{panel}_scale") == "log"
        return vmin, vmax, 0.0, is_log

    def _value(self, panel: str, y: float) -> float:
        top, bot, _ = self._plot_rows(panel)
        vmin, vmax, _, is_log = self._frame(panel)
        frac = (bot - y) / max(bot - top, 1.0)
        frac = min(max(frac, 0.0), 1.05)
        if is_log:
            lo, hi = math.log(max(vmin, 1e-6)), math.log(vmax)
            return math.exp(lo + frac * (hi - lo))
        return vmin + frac * (vmax - vmin)

    # -- readers -----------------------------------------------------------
    def bars(self) -> dict[str, float]:
        if self._bars is not None:
            return self._bars
        rect = self.panel("bars")
        x0, y0, x1, y1 = rect
        best: dict[str, float] | None = None
        for colour in self._dominant(rect):
            mask = np.all(self.arr[y0:y1, x0:x1] == colour, axis=2)
            cols = mask.sum(axis=0)
            on = cols > 3
            runs: list[tuple[int, int]] = []
            start = None
            for i, f in enumerate(on):
                if f and start is None:
                    start = i
                elif not f and start is not None:
                    if i - start >= 18:
                        runs.append((start, i))
                    start = None
            if start is not None and len(on) - start >= 18:
                runs.append((start, len(on)))
            if 5 <= len(runs) <= 8:
                vals = {}
                for j, (a, b) in enumerate(runs):
                    col = mask[:, a:b]
                    yy = np.where(col.any(axis=1))[0]
                    if yy.size == 0:
                        continue
                    vals[f"slot{j}"] = self._value("bars", y0 + float(yy.min()))
                if vals:
                    best = vals
                    break
        if not best:
            raise OracleError("Bars: no 6-column colour found")
        self._bars = best
        return best

    def _series_colours(self) -> list[np.ndarray]:
        rect = self.panel("line")
        x0, y0, x1, y1 = rect
        rgb = self.arr[y0:y1, x0:x1]
        band = np.zeros(rgb.shape[:2], dtype=bool)
        band[:36, :] = True  # legend swatches sit in the panel's top strip
        cols, counts = np.unique(rgb.reshape(-1, 3), axis=0, return_counts=True)
        found: list[tuple[int, np.ndarray]] = []
        for c, n in zip(cols, counts):
            if n < 10:
                continue
            hh, ss, vv = _hsv(c.reshape(1, 1, 3))
            if ss[0, 0] < 0.25 or vv[0, 0] < 0.2:
                continue
            mask = np.all(rgb == c, axis=2) & band
            if mask.sum() < 10:
                continue
            found.append((int(np.where(mask)[1].min()), c))
        found.sort(key=lambda t: t[0])
        return [c for _, c in found[:2]]

    def _line_peak(self, colour: np.ndarray) -> float:
        px0, py0, px1, py1 = self._plot("line")
        sub = self.arr[py0:py1, px0:px1]
        mask = np.all(sub == colour, axis=2)
        ys = np.where(mask)[0]
        if ys.size == 0:
            raise OracleError("series pixels not found")
        # markers are 7px circles: the stroke top sits ~3px above the point
        return self._value("line", py0 + float(ys.min()) + 3)

    def lights_on(self) -> int:
        rect = self.panel("lights")
        x0, y0, x1, y1 = rect
        h, s, v = self.hue[y0:y1, x0:x1], self.sat[y0:y1, x0:x1], self.val[y0:y1, x0:x1]
        warm = (s > 0.45) & (v > 0.45) & (h < 55)
        ys, xs = np.where(warm)
        if ys.size == 0:
            return 0
        # cluster into lamps over a fine grid, then merge neighbours
        cells = {(int(x) // 6, int(y) // 6) for x, y in zip(xs, ys)}
        seen: set[tuple[int, int]] = set()
        blobs = 0
        for c in cells:
            if c in seen:
                continue
            blobs += 1
            stack = [c]
            while stack:
                cur = stack.pop()
                if cur in seen:
                    continue
                seen.add(cur)
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        nb = (cur[0] + dx, cur[1] + dy)
                        if nb in cells and nb not in seen:
                            stack.append(nb)
        return blobs

    def chip_count(self, severity: str) -> int:
        rect = self.panel("alarms")
        x0, y0, x1, y1 = rect
        h, s, v = self.hue[y0:y1, x0:x1], self.sat[y0:y1, x0:x1], self.val[y0:y1, x0:x1]
        if severity == "CRIT":
            m = (s > 0.4) & ((h < 14) | (h > 340))
        elif severity == "WARN":
            m = (s > 0.4) & (h >= 20) & (h <= 55)
        else:
            m = (s > 0.3) & (h >= 185) & (h <= 235)
        rows = np.where(m.sum(axis=1) > 6)[0]
        if rows.size == 0:
            return 0
        groups = 1
        for a, b in zip(rows, rows[1:]):
            if b - a > 4:
                groups += 1
        return groups

    def alarms_present(self) -> bool:
        try:
            rect = self.panel("alarms")
        except OracleError:
            return False
        _, _, sat, val, _ = self._sub(rect)
        return bool(((sat > 0.4) & (val > 0.3)).sum() > 200)

    def gauge_zone(self) -> str:
        rect = self.panel("gauge")
        x0, y0, x1, y1 = rect
        h, s, v = self.hue[y0:y1, x0:x1], self.sat[y0:y1, x0:x1], self.val[y0:y1, x0:x1]
        arc = (s > 0.35) & (v > 0.3) & ((h < 20) | ((h > 25) & (h < 60)) | ((h > 90) & (h < 150)))
        ys, xs = np.where(arc)
        if ys.size < 50:
            raise OracleError("gauge arc not found")
        # the 270-degree arc is open at the bottom, so its bbox centre is biased
        # upward; fit the circle instead.
        cx, cy, r = _fit_circle(xs.astype(float), ys.astype(float))
        dist = np.hypot(np.arange(x1 - x0)[None, :] - cx, np.arange(y1 - y0)[:, None] - cy)
        white = (s < 0.2) & (v > 0.6)
        band = white & (dist > 0.3 * r) & (dist < 0.8 * r)
        wys, wxs = np.where(band)
        if wys.size < 8:
            raise OracleError("gauge needle not found")
        angs = np.degrees(np.arctan2(wys - cy, wxs - cx)) % 360
        hist, edges = np.histogram(angs, bins=180, range=(0, 360))
        peak = int(hist.argmax())
        ang = float((edges[peak] + edges[peak + 1]) / 2)
        if hist[peak] < 6:
            raise OracleError("gauge needle ambiguous")
        # read the zone colour from arc pixels inside a +-6 degree wedge
        ays, axs = np.where(arc)
        aangs = np.degrees(np.arctan2(ays - cy, axs - cx)) % 360
        delta = np.minimum(np.abs(aangs - ang), 360 - np.abs(aangs - ang))
        wedge = delta <= 6
        if wedge.sum() < 5:
            raise OracleError("gauge zone unreadable at needle")
        hh = float(np.median(h[ays[wedge], axs[wedge]]))
        if 100 < hh < 160:
            return "nominal"
        if 25 < hh < 60:
            return "warning"
        return "critical"

    def threshold_verdict(self, series: str) -> str:
        rect = self.panel("line")
        x0, y0, x1, y1 = rect
        h, s, v = self.hue[y0:y1, x0:x1], self.sat[y0:y1, x0:x1], self.val[y0:y1, x0:x1]
        red = (s > 0.5) & (v > 0.4) & ((h < 12) | (h > 345))
        rows = red.sum(axis=1)
        if rows.max() < 20:
            raise OracleError("threshold line not found")
        ty = int(rows.argmax())
        colours = self._series_colours()
        if not colours:
            raise OracleError("series colours not found")
        idx = 0 if series == "FLOW-A" else 1
        if idx >= len(colours):
            raise OracleError("series colour missing")
        peak = self._line_peak(colours[idx])
        tval = self._value("line", y0 + ty)
        return "above" if peak > tval else "below"

    # -- reader interface --------------------------------------------------
    def __call__(self, op: str, node: dict[str, Any]) -> Any:
        if op == "line_peak":
            cols = self._series_colours()
            idx = 0 if node["series"] == "FLOW-A" else 1
            if idx >= len(cols):
                raise OracleError("series colour missing")
            return int(round(self._line_peak(cols[idx]) / 5) * 5)
        if op == "threshold_check":
            return self.threshold_verdict(node["series"])
        if op == "count_bars_above":
            cut = _pixel(node["value"], self)
            vals = self.bars()
            return sum(1 for v in vals.values() if int(round(v / 5) * 5) > cut)
        if op == "count_lights":
            return self.lights_on()
        if op == "lights_off":
            return 6 - self.lights_on()
        if op == "count_alarms":
            if not self.alarms_present():
                raise OracleError("alarm panel is blank")
            return self.chip_count(node["severity"])
        if op == "gauge_zone":
            return self.gauge_zone()
        raise OracleError(f"Tier A cannot read {op} (needs label OCR)")


def _pixel(node: dict[str, Any], reader: "TierAReader") -> Any:
    from worker.tasks.ir import pixel_value

    return pixel_value(node, reader)


def tier_a_covered(archetype: str) -> bool:
    return archetype in {
        "gauge_zone",
        "light_count",
        "alarm_count",
        "line_peak",
        "threshold",
        "bar_above_peak",
        "series_higher_peak",
        "alarm_gated_lights",
        "abstain",
    }


def oracle_answer_tier_a(png: bytes, manifest: dict[str, Any], task) -> str:
    from worker.tasks.ir import pixel_value

    if not tier_a_covered(task.archetype):
        raise OracleError(f"Tier A does not cover {task.archetype} (bar label text)")
    arr = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
    reader = TierAReader(arr, manifest, task.frame)
    if task.program is not None:
        v = pixel_value(task.program, reader)
    elif task.archetype == "abstain":
        if reader.alarms_present():
            raise OracleError("alarm evidence present")
        return "undetermined"
    else:
        ref = task.ref or {}
        op = {
            "gauge_zone": "gauge_zone",
            "light_count": "count_lights",
            "alarm_count": "count_alarms",
            "line_peak": "line_peak",
            "threshold": "threshold_check",
        }[task.archetype]
        v = reader(op, ref)
    return str(int(v)) if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)
