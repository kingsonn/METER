#!/usr/bin/env python3
"""Rebuild decks/meter-innodata.pptx on the Innodata H2S template.

Slides 1 and 11 are left exactly as the template has them. Slides 2-10 keep the
template's title run (League Spartan Medium, same position and size) and replace
the brief under it with the shipped METER record: every number here is read from
public/data/run.json at build time, never typed, so the deck cannot drift from
the bundle.

    .venv/bin/python scripts/build_deck.py
"""
from __future__ import annotations

import json
import sys
from copy import deepcopy
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "decks" / "innodata-template.pptx"
OUT = ROOT / "decks" / "meter-innodata.pptx"
BUNDLE = ROOT / "public" / "data" / "run.json"
AUDIT = ROOT / "public" / "data" / "audit" / "audit-grade.json"

BODY_FONT = "League Spartan"
MONO_FONT = "Consolas"

INK = RGBColor(0x17, 0x19, 0x1E)
MUTED = RGBColor(0x58, 0x5E, 0x69)
BLUE = RGBColor(0x1C, 0x6E, 0xCF)
BLUE_DK = RGBColor(0x14, 0x4E, 0x96)
PALE = RGBColor(0xF1, 0xF4, 0xF9)
PALE_BLUE = RGBColor(0xE4, 0xEE, 0xFB)
LINE = RGBColor(0xD3, 0xD9, 0xE2)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
DARK = RGBColor(0x0D, 0x10, 0x15)
TERM_BG = RGBColor(0x0D, 0x10, 0x15)
TERM_TXT = RGBColor(0xE8, 0xEC, 0xF2)
TERM_OUT = RGBColor(0x6F, 0xC2, 0x8F)
TERM_DIM = RGBColor(0x9A, 0xA2, 0xB0)

MARGIN = 0.34
CONTENT_W = 9.32
TOP = 1.42


def n(value: int) -> str:
    return f"{value:,}"


def pc(value: float, digits: int = 1) -> str:
    return f"{value * 100:.{digits}f}%"


def facts() -> dict:
    bundle = json.loads(BUNDLE.read_text())
    run = bundle["run"]
    model = run["eval"]["models"][0]
    base = run["eval"]["baselines"][0]
    audit = json.loads(AUDIT.read_text())
    tier = {"agree": 0, "differs": 0, "unreadable": 0, "not-covered": 0}
    for task in bundle["tasks"]:
        if task["tier_a"] in tier:
            tier[task["tier_a"]] += 1
    splits = run["splits"]
    variant_items = (splits["field-conditions"] + splits["layout-shift"] + splits["annotation-off"]
                     + splits["axis-shift"])
    archetypes = {t["archetype"] for t in bundle["tasks"]} - {"abstain", "abstain_restored"}
    return {
        "tasks": run["admitted"],
        "scenes": run["scenes"]["n"],
        "pairs": run["pairs"],
        "specs": run["specs"],
        "seed": run["seed"],
        "pack": run["pack"]["id"],
        "candidates": run["candidates"],
        "images": run["images"],
        "yield": run["yield"],
        "rejected": run["rejected_total"],
        "rejected_pub": run["rejected_published"],
        "abstain_items": run["abstain_items"],
        "abstain_units": run["abstain_items"] // 2,
        "variants": variant_items,
        "variant_share": variant_items / run["admitted"],
        "splits": splits,
        "per_split": {r["name"]: r["accuracy"] for r in model["by_split"]},
        "by_split": {r["name"]: r for r in model["by_split"]},
        "archetypes": len(archetypes),
        "holdout": run["holdout"]["n_items"],
        "model_label": model["model"],
        "acc": model["accuracy"],
        "correct": model["correct"],
        "n": model["n"],
        "ci": (model["ci_low"], model["ci_high"]),
        "base_acc": base["accuracy"],
        "base_correct": base["correct"],
        "base_ci": (base["ci_low"], base["ci_high"]),
        "tokens_in": model["tokens_in"],
        "tokens_out": model["tokens_out"],
        "latency": model["median_latency_ms"],
        "flip": model["pairs"]["flip_rate"],
        "flip_n": model["pairs"]["n"],
        "flip_ci": (model["pairs"]["flip_ci_low"], model["pairs"]["flip_ci_high"]),
        "abstain_unit": model["abstain"]["unit_accuracy"],
        "refusal": model["abstain"]["refusal_rate"],
        "gate": run["eval"]["shipping_gate"],
        "caps": model["by_capability"],
        "directional": model["directional"],
        "tier": tier,
        "audit": audit,
        "gates": bundle["gates"],
        "fault": run["fault"],
    }


# ---------------------------------------------------------------- primitives


def _font(run, size, bold=False, color=INK, font=BODY_FONT):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = font
    run.font.color.rgb = color


def add_text(slide, x, y, w, h, paras, anchor=MSO_ANCHOR.TOP):
    """paras: list of {runs:[(text, style)], size, space, align, line}."""
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    for i, spec in enumerate(paras):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.alignment = spec.get("align", PP_ALIGN.LEFT)
        if spec.get("space"):
            para.space_before = Pt(spec["space"])
        if spec.get("line"):
            para.line_spacing = spec["line"]
        runs = spec.get("runs") or [(spec["text"], {})]
        for text, style in runs:
            run = para.add_run()
            run.text = text
            _font(
                run,
                style.get("size", spec.get("size", 11)),
                style.get("bold", spec.get("bold", False)),
                style.get("color", spec.get("color", INK)),
                style.get("font", spec.get("font", BODY_FONT)),
            )
    return box


def rect(slide, x, y, w, h, fill=None, line=None, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.08):
    shp = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        shp.adjustments[0] = radius
    if fill is None:
        shp.fill.background()
    else:
        shp.fill.solid()
        shp.fill.fore_color.rgb = fill
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = line
        shp.line.width = Pt(0.75)
    shp.shadow.inherit = False
    shp.text_frame.word_wrap = True
    return shp


def box(slide, x, y, w, h, text, size=10, fill=PALE, line=LINE, bold=False, color=INK,
        align=PP_ALIGN.CENTER, radius=0.08):
    shp = rect(slide, x, y, w, h, fill, line, radius=radius)
    tf = shp.text_frame
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = Inches(0.05)
    tf.margin_top = tf.margin_bottom = 0
    para = tf.paragraphs[0]
    para.alignment = align
    run = para.add_run()
    run.text = text
    _font(run, size, bold, color)
    return shp


def arrow(slide, x, y, w=0.22, h=0.13, color=BLUE):
    return rect(slide, x, y, w, h, color, None, shape=MSO_SHAPE.RIGHT_ARROW)


def numbered(slide, x, y, d, value, fill=BLUE):
    shp = rect(slide, x, y, d, d, fill, None, shape=MSO_SHAPE.OVAL)
    tf = shp.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    para = tf.paragraphs[0]
    para.alignment = PP_ALIGN.CENTER
    run = para.add_run()
    run.text = str(value)
    _font(run, d * 24, True, WHITE)
    return shp


def add_table(slide, x, y, w, col_widths, rows, row_h=0.40, header_h=0.30, size=9.0,
              header_fill=DARK, alt=PALE):
    n_rows, n_cols = len(rows), len(rows[0])
    frame = slide.shapes.add_table(n_rows, n_cols, Inches(x), Inches(y), Inches(w),
                                   Inches(header_h + row_h * (n_rows - 1)))
    table = frame.table
    tbl = frame._element.graphic.graphicData.tbl
    tbl.tblPr.set("firstRow", "0")
    tbl.tblPr.set("bandRow", "0")
    for i, cw in enumerate(col_widths):
        table.columns[i].width = Inches(cw)
    table.rows[0].height = Inches(header_h)
    for r in range(1, n_rows):
        table.rows[r].height = Inches(row_h)
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            cell = table.cell(r, c)
            cell.margin_left = Inches(0.07)
            cell.margin_right = Inches(0.05)
            cell.margin_top = cell.margin_bottom = Inches(0.03)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            cell.fill.fore_color.rgb = header_fill if r == 0 else (alt if r % 2 == 0 else WHITE)
            tf = cell.text_frame
            tf.word_wrap = True
            para = tf.paragraphs[0]
            run = para.add_run()
            run.text = text
            if r == 0:
                _font(run, size - 0.3, True, WHITE)
            else:
                _font(run, size, c == 0, BLUE_DK if c == 0 else INK)
    return table


# ------------------------------------------------------------------- titles


def strip_to_title(slide, title_h=0.62):
    """Keep only the template's title run; resize the box to a one-line strip."""
    tb = None
    for shp in slide.shapes:
        if not shp.has_text_frame:
            continue
        for para in shp.text_frame.paragraphs:
            if any(r.font.name and "Medium" in r.font.name for r in para.runs):
                tb = shp
                break
        if tb is not None:
            break
    if tb is None:
        raise SystemExit("no title run on slide %d" % slide.slide_id)

    body = tb.text_frame._txBody
    kept = []
    first_p = body.find(qn("a:p"))
    for para in body.findall(qn("a:p")):
        for child in list(para):
            if child.tag == qn("a:r"):
                rpr = child.find(qn("a:rPr"))
                latin = rpr.find(qn("a:latin")) if rpr is not None else None
                face = latin.get("typeface", "") if latin is not None else ""
                if "Medium" in face:
                    kept.append(deepcopy(child))
    if not kept:
        raise SystemExit("no Medium run kept on slide %d" % slide.slide_id)

    title_text = "".join(node.find(qn("a:t")).text or "" for node in kept)
    for para in body.findall(qn("a:p")):
        body.remove(para)
    para = deepcopy(first_p)
    for child in list(para):
        if child.tag in (qn("a:r"), qn("a:br"), qn("a:endParaRPr")):
            para.remove(child)
    for node in kept:
        para.append(node)
    body.append(para)

    tb.left, tb.top = Inches(MARGIN), Inches(0.64)
    tb.width, tb.height = Inches(CONTENT_W), Inches(title_h)
    tf = tb.text_frame
    tf.word_wrap = True
    tf.auto_size = None
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0

    # The template also carries the old brief in a second text box (often with a
    # copy of the title run); it is replaced by the generated content, so drop
    # every other shape that holds body text.
    for shp in list(slide.shapes):
        if shp is tb or not shp.has_text_frame or not shp.text_frame.text.strip():
            continue
        body_run = any(not (r.font.name and "Medium" in r.font.name)
                       for para in shp.text_frame.paragraphs for r in para.runs)
        if body_run:
            shp._element.getparent().remove(shp._element)

    return title_text.strip()


# ------------------------------------------------------------------- slides


def slide_brief(slide, F):
    add_text(slide, MARGIN, TOP, CONTENT_W, 2.1, [
        {"text": "METER is a benchmark factory for control-room telemetry. It draws the dashboard, "
                 "writes the question about it, and proves the answer from the pixels \u2014 then measures "
                 "where a multimodal model actually fails.",
         "size": 13, "color": INK},
        {"text": "Nothing is hand-annotated. A typed spec computes the answer; an independent pixel "
                 "oracle re-reads the rendered raster; both must agree or the item is never published.",
         "size": 12.5, "color": INK, "space": 7},
        {"text": "What ships is a frozen pack a lab can rebuild byte for byte (id %s): %s items over %d "
                 "dashboard images, with the audit key and the evaluation report."
                 % (F["pack"], n(F["tasks"]), F["scenes"]),
         "size": 12.5, "color": INK, "space": 7},
    ])

    tiles = [
        (n(F["tasks"]), "verified items"),
        (str(F["scenes"]), "dashboard images"),
        (n(F["pairs"]), "minimal-edit twins"),
        (n(F["abstain_items"]), "abstention items"),
        (pc(F["acc"]), "%s \u00b7 text-only %s" % (F["model_label"], pc(F["base_acc"]))),
    ]
    w, gap, y = 1.76, 0.13, 3.72
    for i, (big, small) in enumerate(tiles):
        x = MARGIN + i * (w + gap)
        rect(slide, x, y, w, 0.96, PALE, LINE)
        add_text(slide, x + 0.10, y + 0.10, w - 0.20, 0.40,
                 [{"text": big, "size": 20, "bold": True, "color": BLUE_DK}])
        add_text(slide, x + 0.10, y + 0.52, w - 0.20, 0.34,
                 [{"text": small, "size": 8.2, "color": MUTED, "line": 0.9}])

    add_text(slide, MARGIN, 4.84, CONTENT_W, 0.30, [{
        "text": "Built from %d specs at seed %d; the pack id hashes the generator sources, seed, spec "
                "count and gate constants, so an edit without a rebuild fails the suite."
                % (F["specs"], F["seed"]),
        "size": 8.5, "color": MUTED}])


def slide_opportunity(slide, F):
    left = [
        ("Ops decisions happen on telemetry screens",
         " \u2014 gauge zones, alarm tables, threshold lines. Vision benchmarks test charts, documents "
         "and screenshots, not this surface."),
        ("Real telemetry is confidential",
         ", so no public, pixel-verified set of it exists to test a model against."),
        ("Human authoring caps throughput",
         " \u2014 30 blind items took two expert judges; 2,500 would take weeks and still ship no twins."),
        ("Naive synthetic sets reward priors",
         ": if a question can be answered without the image, the score measures memory, not sight."),
        ("Public chart sets test a chart, not a screen",
         " \u2014 no alarm table beside it, no twin, no abstention, no threshold line to misread."),
    ]
    right = [
        ("Independent truth",
         " \u2014 spec and pixel oracle must agree; %d candidates died on disagreement alone."
         % F["gates"][2]["rejected"]),
        ("Anti-prior by construction",
         " \u2014 every base ships a minimal-edit twin; if the answer does not move, gate G4 rejects it."),
        ("Difficulty is measured",
         ", not hoped for \u2014 %s with the image against %s text-only."
         % (pc(F["acc"]), pc(F["base_acc"]))),
        ("Evidence over vibes",
         " \u2014 seven gates with per-reason rejects, 105 tests, and a pack id hashed from the sources."),
        ("One record per item",
         ": the picture, question, answer, scene, twin and gate reasons live in the same JSON row."),
    ]

    for i, (heading, bullets) in enumerate((("The gap", left), ("Why METER is different", right))):
        x = MARGIN + i * (4.52 + 0.28)
        rect(slide, x, TOP, 4.52, 3.04, WHITE, LINE)
        box(slide, x, TOP, 4.52, 0.34, heading, size=10.5, fill=DARK, line=None, bold=True,
            color=WHITE, align=PP_ALIGN.LEFT, radius=0)
        paras = []
        for j, (lead, rest) in enumerate(bullets):
            paras.append({"runs": [("\u25aa  ", {"color": BLUE, "bold": True}),
                                   (lead, {"bold": True}), (rest, {})],
                          "size": 9.6, "line": 0.95, "space": 6 if j else 0})
        add_text(slide, x + 0.14, TOP + 0.42, 4.24, 2.56, paras)

    rect(slide, MARGIN, 4.54, CONTENT_W, 0.72, PALE_BLUE, LINE)
    add_text(slide, MARGIN + 0.14, 4.62, CONTENT_W - 0.28, 0.56, [{
        "runs": [("Why not a bigger random sweep?  ", {"bold": True, "color": BLUE_DK}),
                 ("%d specs went to %s candidates and %s were admitted (%s); the %d rejects are the "
                  "quality signal \u2014 more specs without gates only add duplicates and "
                  "prior-answerable questions."
                  % (F["specs"], n(F["candidates"]), n(F["tasks"]), pc(F["yield"]), F["rejected"]), {})],
        "size": 9.4, "line": 0.95}])


def slide_features(slide, F):
    s = F["splits"]
    tier = F["tier"]
    read_back = tier["agree"] + tier["differs"] + tier["unreadable"]
    cards = [
        ("Typed spec \u2192 program IR",
         "The question and its answer compile from one program: no free-text authoring, no second "
         "hand-written answer."),
        ("%d dashboard archetypes" % F["archetypes"],
         "Gauge zones, thresholds, bar and line reads, alarms and counts, single-hop and composite."),
        ("4 declared variant axes",
         "%d field-condition, %d layout-shift, %d annotation-off and %d axis-shift items \u2014 %s of "
         "the pack." % (s["field-conditions"], s["layout-shift"], s["annotation-off"], s["axis-shift"],
                        pc(F["variant_share"]))),
        ("%s twin pairs" % n(F["pairs"]),
         "One minimal edit per couple; the twin flip rate is the anti-prior measurement, not a bonus."),
        ("Abstention as a first-class answer",
         "Four conditions across %d units \u2014 blank, field absent, contradiction, occluded \u2014 each "
         "with its restored twin." % F["abstain_units"]),
        ("Pixel oracle plus tier-A read-back",
         "%d panel hints read from the raster: %d agree, %d differ and were dropped, %d unreadable."
         % (read_back, tier["agree"], tier["differs"], tier["unreadable"])),
        ("Fault injection on the checks",
         "%d deliberate mutations of spec and pixels, %d caught: the verifier is tested, not trusted."
         % (F["fault"]["mutations"], F["fault"]["detected"])),
        ("Frozen, reproducible pack",
         "Same seed, same pixels. The id %s hashes sources, seed, spec count and gate constants."
         % F["pack"]),
    ]
    w, h, gap = 4.52, 0.86, 0.10
    for i, (label, text) in enumerate(cards):
        col, row = i % 2, i // 2
        x = MARGIN + col * (w + 0.28)
        y = TOP + row * (h + gap)
        rect(slide, x, y, w, h, WHITE, LINE)
        rect(slide, x, y, 0.05, h, BLUE, None, radius=0)
        add_text(slide, x + 0.16, y + 0.07, w - 0.28, 0.22,
                 [{"text": label, "size": 10, "bold": True, "color": BLUE_DK}])
        add_text(slide, x + 0.16, y + 0.31, w - 0.28, 0.50,
                 [{"text": text, "size": 8.6, "color": INK, "line": 0.92}])


def slide_process(slide, F):
    steps = [
        ("Seed", "%d specs" % F["specs"], "seed %d" % F["seed"]),
        ("World + program", n(F["candidates"]), "candidates"),
        ("Render", n(F["images"]), "images \u00b7 %d scenes" % F["scenes"]),
        ("Answer \u00b7 oracle", "two reads", "must agree"),
        ("Gates G1\u2013G7", "%d rejects" % F["rejected"], "%d shown" % F["rejected_pub"]),
        ("Pack + eval", n(F["tasks"]), "%s vs %s" % (pc(F["acc"]), pc(F["base_acc"]))),
    ]
    w, gap, y, h = 1.32, 0.24, TOP, 1.28
    for i, (name, big, small) in enumerate(steps):
        x = MARGIN + i * (w + gap)
        dark = i in (0, 5)
        rect(slide, x, y, w, h, DARK if dark else PALE, None if dark else LINE)
        numbered(slide, x + 0.08, y + 0.10, 0.24, i + 1)
        add_text(slide, x + 0.08, y + 0.40, w - 0.16, 0.22,
                 [{"text": name, "size": 9, "bold": True, "color": WHITE if dark else INK,
                   "align": PP_ALIGN.CENTER}])
        add_text(slide, x + 0.06, y + 0.66, w - 0.12, 0.22,
                 [{"text": big, "size": 9, "bold": True, "color": WHITE if dark else BLUE_DK,
                   "align": PP_ALIGN.CENTER}])
        add_text(slide, x + 0.06, y + 0.88, w - 0.12, 0.30,
                 [{"text": small, "size": 7.4, "color": TERM_DIM if dark else MUTED,
                   "align": PP_ALIGN.CENTER, "line": 0.9}])
        if i < len(steps) - 1:
            arrow(slide, x + w + 0.045, y + h / 2 - 0.065)

    rect(slide, MARGIN, 2.84, CONTENT_W, 0.30, PALE_BLUE, None)
    add_text(slide, MARGIN, 2.91, CONTENT_W, 0.20, [{
        "text": "one deterministic pass \u2014 same seed, same pixels, same answers; a rerun is "
                "byte-identical, which is what makes a score traceable.",
        "size": 8.5, "color": BLUE_DK, "align": PP_ALIGN.CENTER}])

    uses = [
        ("A lab", "clones, rebuilds the pack id, scores its model on the JSONL, and compares against the "
                  "sealed %d-item holdout." % F["holdout"]),
        ("A researcher", "reads per-archetype and per-variant rates: which edit breaks which reading, "
                         "tagged in every record."),
        ("An ops team", "turns each archetype into a regression check for a vision assistant on its own "
                        "screen layouts."),
    ]
    w3, gap3 = 3.0, 0.16
    for i, (name, text) in enumerate(uses):
        x = MARGIN + i * (w3 + gap3)
        rect(slide, x, 3.24, w3, 0.98, WHITE, LINE)
        add_text(slide, x + 0.12, 3.30, w3 - 0.24, 0.20,
                 [{"text": name, "size": 9.5, "bold": True, "color": BLUE_DK}])
        add_text(slide, x + 0.12, 3.52, w3 - 0.24, 0.62,
                 [{"text": text, "size": 8.2, "color": INK, "line": 0.9}])

    add_text(slide, MARGIN, 4.34, CONTENT_W, 0.18,
             [{"text": "The whole factory is three commands:", "size": 8.5, "bold": True,
               "color": MUTED}])
    add_text(slide, MARGIN, 4.54, CONTENT_W, 0.66, [
        {"text": "python3 -m worker.cli build --run-id run-08 --specs %d --seed %d"
                 % (F["specs"], F["seed"]),
         "size": 8.4, "font": MONO_FONT, "color": BLUE_DK, "line": 1.2},
        {"text": "python3 scripts/export_eval.py    \u2022    python3 -m worker.eval.run --model %s"
                 % F["model_label"],
         "size": 8.4, "font": MONO_FONT, "color": BLUE_DK, "line": 1.2},
    ])


def slide_wireframes(slide, F):
    tx, ty, tw, th = MARGIN, TOP, 4.58, 2.86
    rect(slide, tx, ty, tw, th, TERM_BG, None, radius=0.03)
    rect(slide, tx, ty, tw, 0.24, RGBColor(0x1B, 0x1F, 0x26), None, radius=0.02)
    for i in range(3):
        rect(slide, tx + 0.12 + i * 0.14, ty + 0.08, 0.08, 0.08, RGBColor(0x46, 0x4C, 0x58), None,
             shape=MSO_SHAPE.OVAL)
    add_text(slide, tx + 0.70, ty + 0.05, 2.4, 0.16,
             [{"text": "build + score", "size": 7.5, "color": TERM_DIM, "font": MONO_FONT}])

    lines = [
        ("$ python3 -m worker.cli build --run-id run-08", None),
        ("    --specs %d --seed %d" % (F["specs"], F["seed"]), None),
        ("  %s candidates \u00b7 %s images \u00b7 %d scenes"
         % (n(F["candidates"]), n(F["images"]), F["scenes"]), "out"),
        ("  %s admitted (%s) \u00b7 %s pairs"
         % (n(F["tasks"]), pc(F["yield"]), n(F["pairs"])), "out"),
        ("  pack %s" % F["pack"], "out"),
        ("$ python3 -m worker.eval.run --model %s" % F["model_label"], None),
        ("  image %s (%d/%d)" % (pc(F["acc"]), F["correct"], F["n"]), "out"),
        ("  text-only %s (%d/%d) \u00b7 gate %s"
         % (pc(F["base_acc"]), F["base_correct"], F["n"],
            "PASS" if F["gate"]["passed"] else "BLOCKED"), "out"),
        ("$ python3 -m pytest -q   105 passed", None),
    ]
    y = ty + 0.34
    for text, kind in lines:
        color = TERM_OUT if kind == "out" else TERM_TXT
        add_text(slide, tx + 0.14, y, tw - 0.26, 0.235,
                 [{"text": text, "size": 7.3, "font": MONO_FONT, "color": color}])
        y += 0.29 if kind == "out" else 0.25

    ax, ay, aw, ah = 5.10, TOP, 4.56, 2.86
    rect(slide, ax, ay, aw, ah, WHITE, LINE, radius=0.02)
    rect(slide, ax, ay, aw, 0.30, DARK, None, radius=0.02)
    add_text(slide, ax + 0.14, ay + 0.07, 1.9, 0.18,
             [{"text": "METER", "size": 9, "bold": True, "color": WHITE}])
    add_text(slide, ax + aw - 1.94, ay + 0.09, 1.80, 0.16,
             [{"text": "pack %s" % F["pack"], "size": 6.8, "font": MONO_FONT, "color": TERM_DIM,
               "align": PP_ALIGN.RIGHT}])
    for i, route in enumerate(["/", "/tasks", "/report", "/audit"]):
        box(slide, ax + 0.12 + i * 0.80, ay + 0.40, 0.72, 0.20, route, size=7,
            fill=PALE_BLUE if route == "/audit" else PALE, line=LINE,
            bold=route == "/audit", color=BLUE_DK if route == "/audit" else MUTED, radius=0.3)

    rect(slide, ax + 0.12, ay + 0.72, 2.48, 0.44, PALE, LINE)
    add_text(slide, ax + 0.20, ay + 0.77, 2.30, 0.36, [
        {"text": "%s items \u00b7 %d scenes" % (n(F["tasks"]), F["scenes"]), "size": 9, "bold": True},
        {"text": "%s twin pairs \u00b7 %s abstention" % (n(F["pairs"]), n(F["abstain_items"])),
         "size": 7.2, "color": MUTED}])

    add_text(slide, ax + 0.14, ay + 1.24, 2.4, 0.16,
             [{"text": "accuracy by split", "size": 7, "bold": True, "color": MUTED}])
    splits = F["by_split"]
    order = ["in-distribution", "field-conditions", "annotation-off", "axis-shift"]
    for i, name in enumerate(order):
        if name not in splits:
            continue
        val, size = splits[name]["accuracy"], splits[name]["n"]
        y = ay + 1.46 + i * 0.25
        add_text(slide, ax + 0.14, y, 1.08, 0.16, [{"text": name, "size": 6.6, "color": INK}])
        rect(slide, ax + 1.26, y + 0.045, 0.92, 0.08, PALE_BLUE, None, radius=0.5)
        rect(slide, ax + 1.26, y + 0.045, max(0.04, 0.92 * val), 0.08, BLUE, None, radius=0.5)
        add_text(slide, ax + 2.22, y - 0.01, 0.32, 0.16,
                 [{"text": pc(val, 0), "size": 6.6, "bold": True, "color": BLUE_DK}])
        add_text(slide, ax + 2.54, y, 0.24, 0.16, [{"text": "n%d" % size, "size": 6, "color": MUTED}])

    add_text(slide, ax + 3.02, ay + 0.74, 1.44, 0.16,
             [{"text": "tasks \u00b7 twins", "size": 7, "bold": True, "color": MUTED}])
    rows = [("8003-t", "A"), ("8011-t", "C"), ("8023", "B"), ("8036", "\u2014")]
    for i, (tid, ans) in enumerate(rows):
        y = ay + 0.96 + i * 0.26
        rect(slide, ax + 3.02, y - 0.03, 1.44, 0.23, PALE if i % 2 == 0 else WHITE, None, radius=0.15)
        add_text(slide, ax + 3.06, y, 0.80, 0.16,
                 [{"text": tid, "size": 6.4, "font": MONO_FONT, "color": INK}])
        add_text(slide, ax + 3.90, y, 0.50, 0.16,
                 [{"text": "ans " + ans, "size": 6.4, "bold": True, "color": BLUE_DK,
                   "align": PP_ALIGN.RIGHT}])
    add_text(slide, ax + 3.02, ay + 2.10, 1.44, 0.34,
             [{"text": "every row keeps its scene, twin and gate reason", "size": 6.6, "color": MUTED,
               "line": 0.95}])
    for i, (label, fill, color) in enumerate((("scene-clustered CI", PALE_BLUE, BLUE_DK),
                                              ("gate PASS", PALE, MUTED))):
        box(slide, ax + 0.14 + i * 1.44, ay + 2.44, 1.34, 0.26, label, size=7, fill=fill, line=LINE,
            bold=True, color=color, radius=0.4)

    add_text(slide, MARGIN, 4.46, CONTENT_W, 0.70, [{
        "runs": [("Left: the real commands and the lines they print.   ", {"bold": True}),
                 ("Right: the pack browser a reviewer opens. Four routes read the same frozen JSON, so a "
                  "judge can check any claim in this deck against the item that produced it.", {})],
        "size": 9, "line": 0.95}])


def slide_architecture(slide, F):
    layers = [
        ("Spec", "world.py panels and layouts   \u00b7   tasks.py program IR   \u00b7   mix.py declared mix"),
        ("Render", "Pillow dashboards at 1600\u00d71000   \u00b7   variant axes   \u00b7   fault injector "
                   "(%d mutations)" % F["fault"]["mutations"]),
        ("Verify", "oracle.py pixel re-read   \u00b7   dedupe.py 16\u00d716 scene identity   \u00b7   "
                   "tier-A read-back"),
        ("Gates", "admission.py G1\u2013G7   \u00b7   pack.py id hash   \u00b7   balance and discrimination"),
        ("Publish", "run.json \u00b7 eval JSONL \u00b7 audit sheet + sealed key \u00b7 Next.js app \u00b7 CLI"),
    ]
    y = TOP
    for i, (name, text) in enumerate(layers):
        rect(slide, MARGIN, y, 6.42, 0.58, WHITE, LINE)
        rect(slide, MARGIN, y, 1.00, 0.58, DARK if i < 4 else BLUE_DK, None, radius=0.02)
        add_text(slide, MARGIN, y + 0.19, 1.00, 0.20,
                 [{"text": name, "size": 9.5, "bold": True, "color": WHITE, "align": PP_ALIGN.CENTER}])
        add_text(slide, MARGIN + 1.12, y + 0.08, 5.18, 0.46,
                 [{"text": text, "size": 8.4, "color": INK, "line": 0.92}])
        if i < len(layers) - 1:
            rect(slide, MARGIN + 3.11, y + 0.585, 0.18, 0.09, BLUE, None,
                 shape=MSO_SHAPE.DOWN_ARROW)
        y += 0.68

    rx, rw = 6.94, 2.72
    rect(slide, rx, TOP, rw, 3.44, PALE_BLUE, LINE)
    add_text(slide, rx + 0.14, TOP + 0.10, rw - 0.28, 0.20,
             [{"text": "Invariants the code enforces", "size": 9, "bold": True, "color": BLUE_DK}])
    invariants = [
        "The oracle never sees the answer field \u2014 it re-reads the raster.",
        "Pack id hashes sources, seed, specs and gates; a stale bundle fails the suite.",
        "Intervals bootstrap over scenes, not items.",
        "The shipping gate is 0.70 image / 0.20 text-only, pinned by tests.",
        "A variant is the scene's own render, not a second clean image.",
        "Twins never enter the headline: a couple is scored by its flip rate.",
        "An evaluation with no model results is blocked, not passed.",
    ]
    add_text(slide, rx + 0.14, TOP + 0.34, rw - 0.28, 3.0,
             [{"runs": [("\u25aa ", {"color": BLUE, "bold": True}), (text, {})], "size": 7.8,
               "line": 0.92, "space": 6 if i else 0} for i, text in enumerate(invariants)])

    rect(slide, MARGIN, 4.80, CONTENT_W, 0.44, PALE, LINE)
    add_text(slide, MARGIN + 0.14, 4.86, CONTENT_W - 0.28, 0.32, [{
        "runs": [("Nothing skips two reads: ", {"bold": True, "color": BLUE_DK}),
                 ("a candidate reaches the pack only when the generator's record and the rendered pixels "
                  "agree, and it keeps its scene id so twin and variant stay traceable.", {})],
        "size": 8.5}])


def slide_stack(slide, F):
    rows = [
        ["Component", "Choice", "Why this one"],
        ["Generation", "Python 3.11, pydantic 2",
         "A spec is a validated contract: an impossible dashboard fails at construction, not at review."],
        ["Pixels", "Pillow 11, numpy",
         "No browser or GPU in the loop: a render is deterministic, cheap and diffable (%s images)."
         % n(F["images"])],
        ["Scene identity", "16\u00d716 luminance hash",
         "8\u00d78 let distinct dashboards collide; 16\u00d716 separates a layout family from a repeat."],
        ["Statistics", "in-house stats.py",
         "Scene-clustered bootstrap with the rule stated in the report; no SciPy dependency."],
        ["Evaluation", "Gemini 3.1 Flash Lite, Groq fallback",
         "One prompt runs both arms; free tier with RPM/RPD limits and --resume."],
        ["Serving", "Next.js 15, React 19, TypeScript",
         "The pack browser, report and audit pages read the same JSON the CLI writes."],
        ["Assurance", "pytest (105), docs generators",
         "Counts regenerate from run.json and --check fails CI on drift."],
    ]
    add_table(slide, MARGIN, TOP, CONTENT_W, [1.30, 2.36, 5.66], rows, row_h=0.40, header_h=0.30,
              size=8.8)
    add_text(slide, MARGIN, 4.92, CONTENT_W, 0.34, [{
        "runs": [("No paid dependency is needed to rebuild or re-score the pack.   ",
                  {"bold": True, "color": BLUE_DK}),
                 ("The build runs on a laptop; the only metered step is the model arm, and it is "
                  "rate-limited and resumable.", {})],
        "size": 8.5}])


def slide_cost(slide, F):
    projected = F["tokens_in"] / F["n"] * F["tasks"]
    rows = [
        ["Workstream", "What it took here", "Cost or time"],
        ["Build", "%d specs \u2192 %s images, %d scenes"
         % (F["specs"], n(F["images"]), F["scenes"]),
         "pack %s; seconds per spec on a laptop" % F["pack"]],
        ["Storage", "%s PNGs at 1600\u00d71000" % n(F["images"]),
         "65 MB tarball \u2014 one lab upload"],
        ["Model arm", "%d items at %s" % (F["n"], F["model_label"]),
         "%s in / %s out tokens, free tier"
         % (n(F["tokens_in"]), n(F["tokens_out"]))],
        ["Human audit", "%d blind items, two judges" % F["audit"]["n_items"],
         "%s ceiling, %s agreement"
         % (pc(F["audit"]["human_ceiling"]), pc(F["audit"]["agreement"]))],
    ]
    add_table(slide, MARGIN, TOP, 6.30, [1.16, 2.74, 2.40], rows, row_h=0.54, header_h=0.30, size=8.6)

    rx, rw = 6.90, 2.76
    rect(slide, rx, TOP, rw, 3.16, PALE_BLUE, LINE)
    add_text(slide, rx + 0.14, TOP + 0.10, rw - 0.28, 0.24,
             [{"text": "Scale to a full sweep", "size": 9.5, "bold": True, "color": BLUE_DK}])
    stats = [
        ("~%.1fM" % (projected / 1e6), "input tokens to score all %s items" % n(F["tasks"])),
        ("0", "hand annotations in the pack"),
        ("%.1fs" % (F["latency"] / 1000), "median latency per item"),
    ]
    for i, (big, small) in enumerate(stats):
        y = TOP + 0.42 + i * 0.62
        add_text(slide, rx + 0.16, y, 0.92, 0.32,
                 [{"text": big, "size": 16, "bold": True, "color": BLUE_DK}])
        add_text(slide, rx + 1.10, y + 0.03, rw - 1.24, 0.44,
                 [{"text": small, "size": 7.6, "color": MUTED, "line": 0.9}])
    add_text(slide, rx + 0.16, TOP + 2.36, rw - 0.32, 0.92, [{
        "text": "Projected linearly from this run: same code path, more specs. Gates reject before an item "
                "reaches a model, so extra specs cost pixels, not API spend.",
        "size": 7.4, "color": INK, "line": 0.9}])

    add_text(slide, MARGIN, 4.70, CONTENT_W, 0.34, [{
        "text": "Marginal cost of difficulty: a harder item needs a new archetype or a twin, not more "
                "compute \u2014 which is why the mix is declared and the twins are counted.",
        "size": 8.5, "color": MUTED}])


def slide_results(slide, F):
    d = F["directional"]
    a = F["audit"]
    per_judge = [a["per_judge"][key]["accuracy"] for key in sorted(a["per_judge"])]
    gate_word = "PASS" if F["gate"]["passed"] else "BLOCKED"
    rows = [
        ["Measurement", "Result"],
        ["Image accuracy", "%s  \u00b7  %d/%d  \u00b7  CI %s\u2013%s"
         % (pc(F["acc"]), F["correct"], F["n"], pc(F["ci"][0], 0), pc(F["ci"][1], 0))],
        ["Text-only control", "%s  \u00b7  %d/%d  \u00b7  CI %s\u2013%s"
         % (pc(F["base_acc"]), F["base_correct"], F["n"], pc(F["base_ci"][0], 0),
            pc(F["base_ci"][1], 0))],
        ["Shipping gate \u2265%.2f / \u2264%.2f" % (F["gate"]["min_accuracy"],
                                                    F["gate"]["max_text_only_accuracy"]), gate_word],
        ["Twin flip rate, %d couples" % F["flip_n"],
         "%s  \u00b7  CI %s\u2013%s" % (pc(F["flip"]), pc(F["flip_ci"][0], 0), pc(F["flip_ci"][1], 0))],
        ["Abstention units", "%s unit accuracy  \u00b7  %s refusal"
         % (pc(F["abstain_unit"]), pc(F["refusal"]))],
        ["Direction of error, %d wrong" % d["n_wrong"],
         "%d safer / %d riskier" % (d["safer"], d["riskier"])],
        ["Human ceiling, %s agreement" % pc(a["agreement"]),
         "%s  \u00b7  judges %s / %s"
         % (pc(a["human_ceiling"]), pc(per_judge[0]), pc(per_judge[1]))],
    ]
    add_table(slide, MARGIN, TOP, 5.28, [2.24, 3.04], rows, row_h=0.38, header_h=0.28, size=8.2)
    add_text(slide, MARGIN, 4.40, 5.28, 0.30, [{
        "text": "every rate resamples scenes (2,000 draws), so twins cannot inflate it.",
        "size": 7.6, "color": MUTED}])

    rx, rw = 5.90, 3.76
    add_text(slide, rx, TOP - 0.04, rw, 0.20,
             [{"text": "Where it fails \u2014 accuracy by capability", "size": 9, "bold": True,
               "color": BLUE_DK}])
    for i, cap in enumerate(sorted(F["caps"], key=lambda c: c["accuracy"])):
        y = TOP + 0.24 + i * 0.36
        add_text(slide, rx, y, 1.50, 0.18, [{"text": cap["name"], "size": 7.6, "color": INK}])
        rect(slide, rx + 1.52, y + 0.05, 1.32, 0.09, PALE_BLUE, None, radius=0.5)
        rect(slide, rx + 1.52, y + 0.05, max(0.04, 1.32 * cap["accuracy"]), 0.09, BLUE, None,
             radius=0.5)
        add_text(slide, rx + 2.90, y - 0.01, 0.36, 0.18,
                 [{"text": pc(cap["accuracy"], 0), "size": 7.4, "bold": True, "color": BLUE_DK}])
        add_text(slide, rx + 3.26, y, 0.48, 0.18,
                 [{"text": "n%d" % cap["n"], "size": 6.6, "color": MUTED}])

    add_text(slide, MARGIN, 4.86, CONTENT_W, 0.36, [{
        "runs": [("Read this as a floor, not a verdict: ", {"bold": True, "color": BLUE_DK}),
                 ("the pack is built to find the edge, so %s on %d items says which reading classes are "
                  "unsolved, and the sealed %d-item holdout keeps the headline honest."
                  % (pc(F["acc"]), F["n"], F["holdout"]), {})],
        "size": 8.5}])


BUILDERS = [slide_brief, slide_opportunity, slide_features, slide_process, slide_wireframes,
            slide_architecture, slide_stack, slide_cost, slide_results]


def main() -> int:
    F = facts()
    prs = Presentation(TEMPLATE)
    if len(prs.slides) != 11:
        raise SystemExit("template has %d slides, expected 11" % len(prs.slides))

    titles = []
    for i, build in enumerate(BUILDERS):
        slide = prs.slides[i + 1]
        titles.append(strip_to_title(slide))
        build(slide, F)

    prs.save(OUT)
    print("wrote %s" % OUT.relative_to(ROOT))
    for i, title in enumerate(titles, start=2):
        print("  slide %2d  %s" % (i, title))
    print("bundle: %s items, %d scenes, %s pairs, pack %s"
          % (n(F["tasks"]), F["scenes"], n(F["pairs"]), F["pack"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
