"""Pillow renderer + calibration manifest for synthetic ops dashboards.

The renderer is the only place that knows how the spec becomes pixels. The
manifest it returns describes *where things are* and *what colour they are*,
never what value they encode. Oracles must re-derive values from the raster.
"""
from __future__ import annotations

import io
import math
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from worker.world.spec import DashboardSpec

W, H = 1200, 760
PAD = 16
HEADER_H = 54

PANEL_RECTS = {
    "bars": (16, 66, 584, 400),
    "line": (616, 66, 568, 400),
    "gauge": (16, 482, 300, 262),
    "lights": (332, 482, 250, 262),
    "alarms": (598, 482, 586, 262),
}

# Out-of-distribution layout: same components, different positions. Panels are
# drawn once at their canonical positions and then moved as whole tiles, so the
# move is exact (no re-layout inside a panel) and the manifest is translated by
# the same offset.
LAYOUTS: dict[str, dict[str, tuple[int, int]]] = {
    "standard": {},
    "swapped": {
        "bars": (584, 0),
        "line": (-600, 0),
        "gauge": (868, 0),
        "lights": (-316, 0),
        "alarms": (-316, 0),
    },
}

# Console-style dark board. Values are chosen for contrast against panel bg.
PAPER = "#F2EFE8"  # unused on image; kept for parity with the console tokens
BG = "#0F1216"
PANEL_BG = "#171B21"
PANEL_BORDER = "#2A313A"
HEADER_BG = "#141920"
INK = "#EDEAE3"
MUTED = "#98A1AC"
DIM = "#6D7681"
GRID = "#242B34"
BAR_FILL = "#6E9FBF"
SERIES = ["#F5A623", "#7FB3D5"]
THRESHOLD = "#E05252"
LAMP_ON = "#F0A33C"
LAMP_OFF = "#2E3742"
ZONE_COLOURS = {"nominal": "#4C9A6A", "warning": "#D9A441", "critical": "#D9534F"}
MASK_RGB = (0x3A, 0x40, 0x48)

FONT_REG = "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf"

_fonts: dict[int, ImageFont.FreeTypeFont] = {}


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    key = size * 2 + int(bold)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)
    return _fonts[key]


def _rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.lstrip("#")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _luminance(hex_str: str) -> float:
    def channel(c: float) -> float:
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = _rgb(hex_str)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast_ratio(a: str, b: str) -> float:
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return round((hi + 0.05) / (lo + 0.05), 2)


class Scene:
    def __init__(
        self,
        spec: DashboardSpec,
        rects: dict[str, tuple[int, int, int, int]] | None = None,
        annotate: bool = True,
    ):
        self.spec = spec
        self.rects = rects or PANEL_RECTS
        # Annotation-off draws the same geometry without the numeric scale, so a
        # value can only be judged by comparing shapes, never by reading a number.
        self.annotate = annotate
        self.img = Image.new("RGB", (W, H), BG)
        self.draw = ImageDraw.Draw(self.img)
        self.elements: list[dict[str, Any]] = []
        self.manifest: dict[str, Any] = {
            "canvas": [W, H],
            "panels": {k: list(v) for k, v in self.rects.items()},
            "elements": self.elements,
        }

    # -- primitives -------------------------------------------------------
    def text(
        self,
        xy: tuple[float, float],
        s: str,
        size: int,
        fill: str = INK,
        *,
        bold: bool = False,
        anchor: str = "la",
        bg: str = PANEL_BG,
        panel: str | None = None,
        record: bool = True,
    ) -> list[float]:
        font = _font(size, bold)
        self.draw.text(xy, s, font=font, fill=_rgb(fill), anchor=anchor)
        box = self.draw.textbbox(xy, s, font=font, anchor=anchor)
        if record:
            self.elements.append(
                {
                    "kind": "text",
                    "text": s,
                    "rect": [round(v, 1) for v in box],
                    "font_px": size,
                    "contrast": contrast_ratio(fill, bg),
                    "panel": panel,
                }
            )
        return [round(v, 1) for v in box]

    def panel(self, name: str, title: str) -> tuple[int, int, int, int]:
        x, y, w, h = self.rects[name]
        self.draw.rectangle([x, y, x + w - 1, y + h - 1], fill=_rgb(PANEL_BG), outline=_rgb(PANEL_BORDER))
        self.text((x + 18, y + 14), title, 12, INK, bold=True, panel=name)
        self.draw.line([x, y + 40, x + w - 1, y + 40], fill=_rgb(PANEL_BORDER))
        return x, y, w, h

    def blank(self, name: str) -> None:
        x, y, w, h = self.rects[name]
        self.draw.rectangle([x + 1, y + 41, x + w - 2, y + h - 2], fill=_rgb(PANEL_BG))
        self.text(
            (x + w / 2, y + h / 2 + 10),
            "SENSOR OFFLINE",
            12,
            MUTED,
            anchor="mm",
            panel=name,
        )

    # -- panels -----------------------------------------------------------
    def draw_header(self) -> None:
        self.draw.rectangle([0, 0, W, HEADER_H], fill=_rgb(HEADER_BG))
        self.draw.line([0, HEADER_H, W, HEADER_H], fill=_rgb(PANEL_BORDER))
        self.text((PAD + 4, 17), "NORTHFIELD PLANT / CONTROL ROOM", 15, INK, bold=True)
        self.text((PAD + 360, 19), f"{self.spec.shift}  ·  {self.spec.clock}", 12, MUTED)
        self.draw.ellipse([W - 126, 22, W - 114, 34], fill=_rgb(LAMP_ON))
        self.text((W - 104, 20), "LIVE", 12, LAMP_ON, bold=True)

    def draw_bars(self) -> None:
        x, y, w, h = self.panel("bars", self.spec.bars.title)
        if self.spec.blank_panel == "bars":
            self.blank("bars")
            return
        plot = [66, 150, 566, 424]  # x0, y100, x1, y0
        x0, y100, x1, y0 = plot
        for v in (0, 25, 50, 75, 100):
            gy = y0 - (v / 100) * (y0 - y100)
            self.draw.line([x0, gy, x1, gy], fill=_rgb(GRID))
            if self.annotate:
                self.text((x0 - 8, gy), str(v), 10, MUTED, anchor="rm", panel="bars")
        self.draw.line([x0, y100 - 8, x0, y0], fill=_rgb(PANEL_BORDER))
        if self.annotate:
            self.text((x0 + 4, 128), self.spec.bars.unit, 10, DIM, panel="bars")

        slot_w = (x1 - x0) / 6
        bar_w = 42
        slots = []
        for i, item in enumerate(self.spec.bars.items):
            sx = x0 + i * slot_w
            cx = sx + slot_w / 2
            top = y0 - (item.value / 100) * (y0 - y100)
            rect = [round(cx - bar_w / 2, 1), round(top, 1), round(cx + bar_w / 2, 1), y0]
            self.draw.rectangle(rect, fill=_rgb(BAR_FILL))
            self.draw.line([rect[0], rect[1], rect[2], rect[1]], fill="#A9C8DC")
            self.text((cx, 432), item.label, 11, MUTED, anchor="ma", panel="bars")
            self.elements.append(
                {
                    "kind": "bar",
                    "id": f"bar-{i}",
                    "label": item.label,
                    "rect": [round(sx, 1), y100, round(slot_w, 1), y0 - y100],
                    "fill": BAR_FILL,
                    "panel": "bars",
                }
            )
            slots.append({"label": item.label, "slot": [round(sx, 1), y100, round(slot_w, 1)]})
        self.manifest["bars"] = {
            "plot": plot,
            "axis": {"v0": 0.0, "v1": 100.0, "y0": y0, "y1": y100},
            "slots": slots,
            "bar_fill": BAR_FILL,
        }

    def _y_linear(self, v: float, plot: list[float], vmax: float, vmin: float) -> float:
        x0, ytop, x1, ybot = plot
        return ybot - ((v - vmin) / (vmax - vmin)) * (ybot - ytop)

    def draw_line(self) -> None:
        x, y, w, h = self.panel("line", self.spec.line.title)
        if self.spec.blank_panel == "line":
            self.blank("line")
            return
        plot = [662, 152, 1150, 412]
        x0, ytop, x1, ybot = plot
        vmax = self.spec.line.max_value
        vmin = self.spec.line.min_value
        is_log = self.spec.line.axis == "log"

        def to_y(v: float) -> float:
            if is_log:
                return ybot - (math.log(v) - math.log(vmin)) / (math.log(vmax) - math.log(vmin)) * (ybot - ytop)
            return self._y_linear(v, plot, vmax, vmin)

        if is_log:
            ticks = [t for t in (5, 10, 25, 50, 100, 250, 500) if vmin <= t <= vmax]
            if not ticks:
                ticks = [vmin, vmax]
        else:
            ticks = sorted({round(vmin + i * (vmax - vmin) / 4, 6) for i in range(5)})
        for t in ticks:
            gy = to_y(t)
            self.draw.line([x0, gy, x1, gy], fill=_rgb(GRID))
            if self.annotate:
                self.text((x0 - 8, gy), f"{t:g}", 10, MUTED, anchor="rm", panel="line")
        if self.annotate:
            self.text((x0 + 4, 130), "LOG" if is_log else "LINEAR", 10, DIM, panel="line")

        # legend: colour swatch + series name (no values)
        lx = x1 - 210
        for i, s in enumerate(self.spec.line.series[:2]):
            cx = lx + i * 110
            self.draw.rectangle([cx, 128, cx + 14, 138], fill=_rgb(SERIES[i]))
            self.text((cx + 20, 126), s.name, 10, MUTED, panel="line")

        # threshold dashed line, labelled LIMIT
        ty = to_y(self.spec.line.threshold)
        dash = 10
        xx = x0
        while xx < x1:
            self.draw.line([xx, ty, min(xx + dash, x1), ty], fill=_rgb(THRESHOLD), width=2)
            xx += dash * 2
        self.text((x1, ty - 4), "LIMIT", 10, THRESHOLD, anchor="rs", panel="line")

        step = (x1 - x0) / (len(self.spec.line.series[0].values) - 1)
        for i, s in enumerate(self.spec.line.series[:2]):
            pts = [(x0 + j * step, to_y(v)) for j, v in enumerate(s.values)]
            self.draw.line(pts, fill=_rgb(SERIES[i]), width=3, joint="curve")
            for px, py in pts:
                self.draw.ellipse([px - 3, py - 3, px + 3, py + 3], fill=_rgb(SERIES[i]))
            self.elements.append(
                {
                    "kind": "series",
                    "id": f"series-{i}",
                    "label": s.name,
                    "rect": [x0, ytop, x1 - x0, ybot - ytop],
                    "colour": SERIES[i],
                    "panel": "line",
                }
            )
        self.manifest["line"] = {
            "plot": plot,
            "axis": {
                "kind": self.spec.line.axis,
                "vmin": vmin,
                "vmax": vmax,
                "ymin": ybot,
                "ymax": ytop,
            },
            "series": [{"name": s.name, "colour": SERIES[i]} for i, s in enumerate(self.spec.line.series[:2])],
            "threshold": {"colour": THRESHOLD, "value": self.spec.line.threshold},
            "marker_radius": 3,
        }

    def draw_gauge(self) -> None:
        x, y, w, h = self.panel("gauge", self.spec.gauge.label)
        if self.spec.blank_panel == "gauge":
            self.blank("gauge")
            return
        cx, cy, r = 166, 624, 78
        g = self.spec.gauge

        def angle(v: float) -> float:
            return 135 + (v / 100) * 270

        zones = [
            ("nominal", 0, g.nominal_max),
            ("warning", g.nominal_max, g.warning_max),
            ("critical", g.warning_max, 100),
        ]
        for name, a, b in zones:
            self.draw.arc(
                [cx - r, cy - r, cx + r, cy + r],
                angle(a),
                angle(b),
                fill=_rgb(ZONE_COLOURS[name] if self.spec.gauge_bands else DIM),
                width=11,
            )
        if self.annotate:
            for v in (0, 50, 100):
                a = math.radians(angle(v))
                tx = cx + math.cos(a) * (r + 17)
                ty = cy + math.sin(a) * (r + 17)
                self.text((tx, ty), str(v), 10, MUTED, anchor="mm", panel="gauge")

        # needle
        a = math.radians(angle(g.value))
        nx = cx + math.cos(a) * 56
        ny = cy + math.sin(a) * 56
        self.draw.line([cx, cy, nx, ny], fill=_rgb(INK), width=4)
        self.draw.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], fill=_rgb(INK))
        if self.annotate:
            self.text((cx, y + h - 26), f"{g.unit} / 0-100", 10, DIM, anchor="mm", panel="gauge")
        self.elements.append(
            {
                "kind": "gauge",
                "id": "gauge",
                "rect": [cx - r, cy - r, 2 * r, 2 * r],
                "needle": [cx, cy, round(nx, 1), round(ny, 1)],
                "panel": "gauge",
            }
        )
        self.manifest["gauge"] = {
            "centre": [cx, cy],
            "ring_radius": r,
            "ring_width": 11,
            "angle": {"a0": 135, "a1": 405},
            "zones": [
                {"name": name, "colour": ZONE_COLOURS[name], "a0": angle(a0), "a1": angle(a1)}
                for name, a0, a1 in zones
            ],
            "needle_colour": INK,
            "dial_bg": PANEL_BG,
            "bands_visible": self.spec.gauge_bands,
        }

    def draw_lights(self) -> None:
        x, y, w, h = self.panel("lights", "INDICATORS / 6")
        if self.spec.blank_panel == "lights":
            self.blank("lights")
            return
        cells = []
        cw, ch = 102, 52
        for i, light in enumerate(self.spec.lights):
            col = i % 2
            row = i // 2
            lx = x + 16 + col * (cw + 14)
            ly = y + 54 + row * (ch + 12)
            self.draw.rounded_rectangle(
                [lx, ly, lx + cw, ly + ch], radius=3, fill=_rgb("#1E242B"), outline=_rgb("#2A313A")
            )
            lamp_c = (lx + 20, ly + ch / 2)
            self.draw.ellipse(
                [lamp_c[0] - 9, lamp_c[1] - 9, lamp_c[0] + 9, lamp_c[1] + 9],
                fill=_rgb(LAMP_ON if light.on else LAMP_OFF),
            )
            self.draw.ellipse(
                [lamp_c[0] - 13, lamp_c[1] - 13, lamp_c[0] + 13, lamp_c[1] + 13],
                outline=_rgb("#2A313A"),
            )
            self.text((lx + 38, ly + ch / 2), light.label, 11, INK, anchor="lm", panel="lights")
            cells.append(
                {
                    "label": light.label,
                    "cell": [lx, ly, cw, ch],
                    "lamp": [lamp_c[0], lamp_c[1], 9],
                }
            )
        self.manifest["lights"] = {
            "cells": cells,
            "on": LAMP_ON,
            "off": LAMP_OFF,
        }

    def draw_alarms(self) -> None:
        x, y, w, h = self.panel("alarms", "ALARMS / LAST 5")
        if self.spec.blank_panel == "alarms":
            self.blank("alarms")
            return
        chip_colours = {"CRIT": ZONE_COLOURS["critical"], "WARN": ZONE_COLOURS["warning"], "INFO": "#4E7FA8"}
        badge = self.spec.alarm_crit_badge
        badge_rect = None
        if badge is not None:
            badge_rect = self.text(
                (x + w - 16, y + 22),
                f"ALM / {badge} CRIT ACTIVE",
                11,
                "#E2645F",
                bold=True,
                anchor="rm",
                panel="alarms",
            )
        mask = f"#{MASK_RGB[0]:02X}{MASK_RGB[1]:02X}{MASK_RGB[2]:02X}"
        rows = []
        rh = 38
        for i, a in enumerate(self.spec.alarms[:5]):
            ry = y + 52 + i * (rh + 4)
            row_rect = [x + 16, ry, w - 32, rh]
            self.draw.rectangle(
                [row_rect[0], row_rect[1], row_rect[0] + row_rect[2], row_rect[1] + rh],
                fill=_rgb("#1C222A"),
            )
            chip = [row_rect[0] + 6, ry + 9, 48, 20]
            chip_fill = mask if self.spec.mask_alarm_chips else chip_colours[a.severity]
            self.draw.rectangle(
                [chip[0], chip[1], chip[0] + chip[2], chip[1] + chip[3]],
                fill=_rgb(chip_fill),
            )
            if not self.spec.mask_alarm_chips:
                self.text(
                    (chip[0] + chip[2] / 2, chip[1] + chip[3] / 2),
                    a.severity,
                    10,
                    "#101418",
                    bold=True,
                    anchor="mm",
                    bg=chip_colours[a.severity],
                    panel="alarms",
                )
            self.text((row_rect[0] + 62, ry + 19), a.code, 11, INK, anchor="lm", panel="alarms")
            self.text((row_rect[0] + 132, ry + 19), a.text, 11, MUTED, anchor="lm", panel="alarms")
            self.text(
                (row_rect[0] + row_rect[2] - 8, ry + 19),
                "ACK" if i % 2 else "OPEN",
                10,
                DIM,
                anchor="rm",
                panel="alarms",
            )
            self.elements.append(
                {
                    "kind": "alarm-chip",
                    "id": f"chip-{i}",
                    "severity": a.severity,
                    "rect": [chip[0], chip[1], chip[2], chip[3]],
                    "colour": chip_fill,
                    "panel": "alarms",
                }
            )
            rows.append(
                {
                    "code": a.code,
                    "row": row_rect,
                    "chip": chip,
                    "colour": chip_fill,
                }
            )
        self.manifest["alarms"] = {
            "rows": rows,
            "chip_colours": chip_colours,
            "masked": self.spec.mask_alarm_chips,
            "mask_colour": mask,
            "badge": {"value": badge, "rect": badge_rect} if badge is not None else None,
        }

    def render(self) -> tuple[bytes, dict[str, Any]]:
        self.draw_header()
        self.draw_bars()
        self.draw_line()
        self.draw_gauge()
        self.draw_lights()
        self.draw_alarms()
        buf = io.BytesIO()
        self.img.save(buf, format="PNG", optimize=True)
        self.manifest["spec_seed"] = self.spec.seed
        return buf.getvalue(), self.manifest


# How much of the drawn glyph size survives each degradation, for the manifest.
DEGRADE_GLYPH_SCALE = {"downscale": 0.55}


def degrade(png: bytes, kind: str) -> bytes:
    """Field-conditions variant of the same spec (answer unchanged).

    These are the conditions a control-room phone screenshot actually arrives
    in: downscaled, JPEG'd, glared. They are OOD by design and scored as a
    separate split, never mixed into the clean number.
    """
    img = Image.open(io.BytesIO(png)).convert("RGB")
    if kind == "downscale":
        small = img.resize((img.width * 55 // 100, img.height * 55 // 100), Image.LANCZOS)
        img = small.resize((img.width, img.height), Image.BILINEAR)
    elif kind == "jpeg":
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=42)
        img = Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    elif kind == "glare":
        overlay = Image.new("RGBA", img.size, (255, 255, 255, 0))
        d = ImageDraw.Draw(overlay)
        d.polygon([(img.width * 0.42, 0), (img.width * 0.68, 0), (img.width * 0.5, img.height), (img.width * 0.24, img.height)],
                  fill=(255, 255, 255, 46))
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    elif kind == "occlude":
        d = ImageDraw.Draw(img)
        d.rectangle([img.width * 0.7, img.height * 0.1, img.width * 0.9, img.height * 0.28], fill=(20, 23, 27))
    else:
        raise ValueError(f"unknown degrade kind {kind}")
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _translate(manifest: dict[str, Any], offsets: dict[str, tuple[int, int]]) -> None:
    for panel, (dx, dy) in offsets.items():
        if dx == 0 and dy == 0:
            continue
        x, y, w, h = manifest["panels"][panel]
        manifest["panels"][panel] = [x + dx, y + dy, w, h]
        for el in manifest["elements"]:
            if el.get("panel") != panel:
                continue
            r = el.get("rect")
            if r:
                # element rects are absolute bounding boxes [x1, y1, x2, y2],
                # unlike panel rects which are [x, y, w, h]
                el["rect"] = [r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy]
            n = el.get("needle")
            if n:
                el["needle"] = [n[0] + dx, n[1] + dy, n[2] + dx, n[3] + dy]
    if "bars" in offsets:
        dx, dy = offsets["bars"]
        m = manifest.get("bars")
        if m:
            m["plot"] = [m["plot"][0] + dx, m["plot"][1] + dy, m["plot"][2] + dx, m["plot"][3] + dy]
            m["axis"]["y0"] += dy
            m["axis"]["y1"] += dy
            for s in m["slots"]:
                s["slot"] = [s["slot"][0] + dx, s["slot"][1] + dy, s["slot"][2]]
    if "line" in offsets:
        dx, dy = offsets["line"]
        m = manifest.get("line")
        if m:
            m["plot"] = [m["plot"][0] + dx, m["plot"][1] + dy, m["plot"][2] + dx, m["plot"][3] + dy]
            m["axis"]["ymin"] += dy
            m["axis"]["ymax"] += dy
    if "gauge" in offsets:
        dx, dy = offsets["gauge"]
        m = manifest.get("gauge")
        if m:
            m["centre"] = [m["centre"][0] + dx, m["centre"][1] + dy]
    if "lights" in offsets:
        dx, dy = offsets["lights"]
        m = manifest.get("lights")
        if m:
            for c in m["cells"]:
                c["cell"] = [c["cell"][0] + dx, c["cell"][1] + dy, c["cell"][2], c["cell"][3]]
                c["lamp"] = [c["lamp"][0] + dx, c["lamp"][1] + dy, c["lamp"][2]]
    if "alarms" in offsets:
        dx, dy = offsets["alarms"]
        m = manifest.get("alarms")
        if m:
            for r in m["rows"]:
                r["row"] = [r["row"][0] + dx, r["row"][1] + dy, r["row"][2], r["row"][3]]
                r["chip"] = [r["chip"][0] + dx, r["chip"][1] + dy, r["chip"][2], r["chip"][3]]


def repanel(img: Image.Image, manifest: dict[str, Any], layout: str) -> Image.Image:
    offsets = LAYOUTS[layout]
    if not offsets:
        return img
    canvas = Image.new("RGB", (W, H), BG)
    canvas.paste(img.crop((0, 0, W, HEADER_H + 4)), (0, 0))
    src = {k: tuple(v) for k, v in manifest["panels"].items()}
    for name in offsets:
        x, y, w, h = src[name]
        dx, dy = offsets[name]
        canvas.paste(img.crop((x, y, x + w, y + h)), (x + dx, y + dy))
    draw = ImageDraw.Draw(canvas)
    for name in offsets:
        x, y, w, h = src[name]
        dx, dy = offsets[name]
        draw.rectangle([x + dx, y + dy, x + dx + w - 1, y + dy + h - 1], outline=_rgb(PANEL_BORDER))
    _translate(manifest, offsets)
    return canvas


def render(
    spec: DashboardSpec,
    *,
    layout: str = "standard",
    degrade_kind: str | None = None,
    axis: str | None = None,
    annotate: bool = True,
) -> tuple[bytes, dict[str, Any]]:
    if axis is not None and axis != spec.line.axis:
        spec = spec.model_copy(deep=True)
        spec.line.axis = axis  # type: ignore[assignment]
    png, manifest = Scene(spec, annotate=annotate).render()
    img = repanel(Image.open(io.BytesIO(png)).convert("RGB"), manifest, layout)
    manifest["layout"] = layout
    manifest["axis"] = spec.line.axis
    manifest["annotated"] = annotate
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    png = buf.getvalue()
    if degrade_kind:
        png = degrade(png, degrade_kind)
        manifest["degraded"] = degrade_kind
        # G1 measures the pixels that ship, not the pixels that were drawn: a
        # 55% downscale turns a 12px label into 6.6px on the canvas the model
        # receives, so the manifest has to say so.
        scale = DEGRADE_GLYPH_SCALE.get(degrade_kind)
        if scale:
            manifest["glyph_scale"] = scale
            for element in manifest["elements"]:
                if element["kind"] == "text":
                    element["font_px"] = max(1, round(element["font_px"] * scale))
    return png, manifest
