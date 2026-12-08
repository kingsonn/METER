#!/usr/bin/env python3
"""Rasterise decks/meter-innodata.pptx with Pillow and report text that does not fit.

This is a layout check, not PowerPoint: Liberation Sans stands in for League
Spartan (a little wider, so a line that fits here fits in PowerPoint), and the
fonts are the ones this machine has. It reads the saved file, so what it measures
is what ships.

    .venv/bin/python scripts/preview_deck.py [slide ...]
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu

ROOT = Path(__file__).resolve().parents[1]
DECK = ROOT / "decks" / "meter-innodata.pptx"
OUTDIR = ROOT / ".mlai" / "deck-preview"
DPI = 150
FONT_DIR = Path("/usr/share/fonts/truetype/liberation")

FONTS = {
    (False, False): FONT_DIR / "LiberationSans-Regular.ttf",
    (False, True): FONT_DIR / "LiberationSans-Bold.ttf",
    (True, False): FONT_DIR / "LiberationMono-Regular.ttf",
    (True, True): FONT_DIR / "LiberationMono-Bold.ttf",
}
_cache: dict = {}


def font_for(size_pt: float, bold: bool, mono: bool):
    key = (round(size_pt * 4), bold, mono)
    if key not in _cache:
        px = max(4, round(size_pt * DPI / 72))
        _cache[key] = ImageFont.truetype(str(FONTS[(mono, bold)]), px)
    return _cache[key]


def emu_in(value) -> float:
    return Emu(value).inches


def px(inches: float) -> float:
    return inches * DPI


def rgb(color, default=(30, 30, 34)):
    try:
        if color is not None and color.type is not None and color.rgb is not None:
            c = color.rgb
            return (c[0], c[1], c[2])
    except Exception:
        pass
    return default


def tokens_of(paragraph):
    out = []
    for run in paragraph.runs:
        size = run.font.size.pt if run.font.size else 12
        mono = (run.font.name or "").lower().startswith("consolas")
        font = font_for(size, bool(run.font.bold), mono)
        color = rgb(run.font.color)
        for word in run.text.split(" "):
            if word:
                out.append((word, font, color, size))
            out.append((" ", font, color, size))
        if out:
            out.pop()
    return out


def wrap(tokens, width_px):
    lines, line, used = [], [], 0.0
    for word, font, color, size in tokens:
        w = font.getlength(word)
        space = font.getlength(" ")
        if line and used + space + w > width_px:
            lines.append(line)
            line, used = [], 0.0
            if word.strip() == "":
                continue
        if line:
            used += space
            line.append((" ", font, color, size, space))
        line.append((word, font, color, size, w))
        used += w
    lines.append(line)
    return lines


def draw_text_frame(draw, shape, report, slide_no, bounds):
    tf = shape.text_frame
    left, top = px(emu_in(shape.left)), px(emu_in(shape.top))
    width, height = px(emu_in(shape.width)), px(emu_in(shape.height))
    ml = px(emu_in(tf.margin_left or 0))
    mr = px(emu_in(tf.margin_right or 0))
    mt = px(emu_in(tf.margin_top or 0))
    mb = px(emu_in(tf.margin_bottom or 0))
    inner_w = max(1.0, width - ml - mr)
    inner_h = max(1.0, height - mt - mb)

    blocks = []
    total = 0.0
    for para in tf.paragraphs:
        tokens = tokens_of(para)
        spacing = para.line_spacing if isinstance(para.line_spacing, float) else 1.0
        if not tokens:
            size = max([r.font.size.pt for r in para.runs if r.font.size] or [12])
            line_h = size * 1.2 * spacing * DPI / 72
            blocks.append(([], 0.0, line_h, para.alignment))
            total += line_h
            continue
        lines = wrap(tokens, inner_w)
        size = max(t[3] for t in tokens)
        line_h = size * 1.2 * spacing * DPI / 72
        gap = para.space_before.pt if para.space_before else 0
        gap_px = gap * DPI / 72
        blocks.append((lines, gap_px, line_h, para.alignment))
        total += gap_px + line_h * len(lines)

    if total > inner_h + 1.0:
        report.append((slide_no, shape.shape_id, shape.name, "overflow",
                       round(total / DPI * 72, 1), round(inner_h / DPI * 72, 1),
                       tf.text[:60].replace("\n", " / ")))
    if tf.text.strip() and (left < -2 or top < -2 or left + width > bounds[0] + 2 or
                            top + height > bounds[1] + 2):
        report.append((slide_no, shape.shape_id, shape.name, "off-slide", 0, 0, tf.text[:40]))

    anchor = tf.vertical_anchor
    y = top + mt
    if anchor == MSO_ANCHOR.MIDDLE:
        y = top + mt + (inner_h - total) / 2
    elif anchor == MSO_ANCHOR.BOTTOM:
        y = top + mt + inner_h - total

    for lines, gap, line_h, align in blocks:
        y += gap
        for line in lines:
            line_w = sum(t[4] for t in line)
            x = left + ml
            if align == PP_ALIGN.CENTER:
                x = left + ml + (inner_w - line_w) / 2
            elif align == PP_ALIGN.RIGHT:
                x = left + ml + inner_w - line_w
            for word, font, color, size, w in line:
                draw.text((x, y + line_h * 0.08), word, font=font, fill=color)
                x += w
            y += line_h


def bounds_inches(prs):
    return px(emu_in(prs.slide_width)), px(emu_in(prs.slide_height))


def render(slide, prs, slide_no):
    W, H = bounds_inches(prs)
    img = Image.new("RGB", (int(W), int(H)), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    report = []

    for shape in slide.shapes:
        st = shape.shape_type
        if st == MSO_SHAPE_TYPE.PICTURE:
            pic = Image.open(io.BytesIO(shape.image.blob)).convert("RGBA")
            box = (int(px(emu_in(shape.left))), int(px(emu_in(shape.top))),
                   int(px(emu_in(shape.left + shape.width))), int(px(emu_in(shape.top + shape.height))))
            sized = pic.resize((box[2] - box[0], box[3] - box[1]))
            plate = Image.new("RGBA", sized.size, (255, 255, 255, 255))
            plate.alpha_composite(sized)
            img.paste(plate.convert("RGB"), box[:2])
            continue

        if shape.has_table:
            table = shape.table
            x0, y0 = px(emu_in(shape.left)), px(emu_in(shape.top))
            for r, row in enumerate(table.rows):
                h = px(emu_in(row.height))
                x = x0
                for c, col in enumerate(table.columns):
                    w = px(emu_in(col.width))
                    cell = table.cell(r, c)
                    fill = rgb(cell.fill.fore_color, (255, 255, 255)) if cell.fill.type is not None else (255, 255, 255)
                    draw.rectangle([x, y0, x + w, y0 + h], fill=fill)
                    para = cell.text_frame.paragraphs[0]
                    tokens = tokens_of(para)
                    if tokens:
                        size = max(t[3] for t in tokens)
                        lines = wrap(tokens, w - px(0.12))
                        line_h = size * 1.2 * DPI / 72
                        ty = y0 + (h - line_h * len(lines)) / 2
                        if h - line_h * len(lines) < -1:
                            report.append((slide_no, shape.shape_id, "table r%d c%d" % (r, c),
                                           "cell-overflow", round(line_h * len(lines) / DPI * 72, 1),
                                           round(h / DPI * 72, 1), para.text[:40]))
                        for line in lines:
                            tx = x + px(0.07)
                            for word, font, color, fsize, wd in line:
                                draw.text((tx, ty + line_h * 0.08), word, font=font, fill=color)
                                tx += wd
                            ty += line_h
                    x += w
                y0 += h
            continue

        if not shape.has_text_frame and st not in (MSO_SHAPE_TYPE.AUTO_SHAPE, MSO_SHAPE_TYPE.OLE_OBJECT):
            continue

        left, top = px(emu_in(shape.left)), px(emu_in(shape.top))
        w, h = px(emu_in(shape.width)), px(emu_in(shape.height))
        fill = None
        if shape.fill.type is not None and shape.fill.type == 1:
            fill = rgb(shape.fill.fore_color, (241, 244, 249))
        outline = None
        try:
            if shape.line.color and shape.line.color.type is not None:
                outline = rgb(shape.line.color, (211, 217, 226))
        except Exception:
            outline = None

        kind = shape.auto_shape_type if st == MSO_SHAPE_TYPE.AUTO_SHAPE else None
        if kind in (MSO_SHAPE.RIGHT_ARROW,):
            if fill:
                cy = top + h / 2
                draw.polygon([(left, cy - h / 2), (left + w * 0.55, cy - h / 2), (left + w * 0.55, top),
                              (left + w, cy), (left + w * 0.55, top + h), (left + w * 0.55, cy + h / 2),
                              (left, cy + h / 2)], fill=fill)
        elif kind == MSO_SHAPE.OVAL:
            draw.ellipse([left, top, left + w, top + h], fill=fill, outline=outline)
        elif kind == MSO_SHAPE.ROUNDED_RECTANGLE:
            draw.rounded_rectangle([left, top, left + w, top + h], radius=min(w, h) * 0.12,
                                   fill=fill, outline=outline, width=1)
        elif fill is not None or outline is not None:
            draw.rectangle([left, top, left + w, top + h], fill=fill, outline=outline, width=1)

        if shape.has_text_frame and shape.text_frame.text.strip():
            draw_text_frame(draw, shape, report, slide_no, (W, H))

    return img, report


def main(argv):
    prs = Presentation(DECK)
    want = {int(a) for a in argv} or set(range(1, len(prs.slides) + 1))
    OUTDIR.mkdir(parents=True, exist_ok=True)
    problems = 0
    for i, slide in enumerate(prs.slides, start=1):
        if i not in want:
            continue
        img, report = render(slide, prs, i)
        path = OUTDIR / ("slide-%02d.png" % i)
        img.save(path)
        for row in report:
            problems += 1
            print("slide %2d  %-14s %-9s need %5.1fpt have %5.1fpt  %s"
                  % (row[0], row[3], "id%s" % row[1], row[4], row[5], row[6]))
        print("slide %2d  -> %s" % (i, path.relative_to(ROOT)))
    print("%d layout problem(s)" % problems)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
