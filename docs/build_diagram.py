#!/usr/bin/env python3
"""
Generates the Jury PFE AI workflow diagram in two formats from ONE description:
  - jury-pfe-workflow.excalidraw  (open it on https://excalidraw.com -> Open)
  - jury-pfe-workflow.svg         (for the report / README)

Style: black & white, hand-drawn. Only two accents:
  grey fill  = Generative-AI step
  dashed     = human step (human in the loop)
  red        = follow-up loop (the jury digs deeper)
"""
import json
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent
BLACK, GREY, RED = "#1e1e1e", "#e9ecef", "#c92a2a"
FONT = 5          # Excalifont (hand-drawn). Use 1 (Virgil) on old Excalidraw versions.
random.seed(7)

elements: list[dict] = []
svg: list[str] = []


def _base(kind, x, y, w, h, **kw):
    el = {
        "id": kw.pop("id", f"{kind}-{len(elements)}"), "type": kind,
        "x": x, "y": y, "width": w, "height": h, "angle": 0,
        "strokeColor": kw.pop("stroke", BLACK), "backgroundColor": kw.pop("bg", "transparent"),
        "fillStyle": "solid", "strokeWidth": kw.pop("sw", 2),
        "strokeStyle": kw.pop("style", "solid"), "roughness": 1, "opacity": 100,
        "groupIds": [], "frameId": None, "roundness": kw.pop("roundness", None),
        "seed": random.randint(1, 2**31), "version": 1, "versionNonce": random.randint(1, 2**31),
        "isDeleted": False, "boundElements": [], "updated": 1763229600000,
        "link": None, "locked": False,
    }
    el.update(kw)
    elements.append(el)
    return el


def text(x, y, s, size=16, align="left", container=None, color=BLACK, bold=False):
    lines = s.split("\n")
    w = max(len(l) for l in lines) * size * 0.52
    h = len(lines) * size * 1.25
    if container is not None:
        cx = container["x"] + container["width"] / 2
        cy = container["y"] + container["height"] / 2
        x, y = cx - w / 2, cy - h / 2
    el = _base("text", x, y, w, h, stroke=color, text=s, originalText=s, fontSize=size,
               fontFamily=FONT, textAlign=align, verticalAlign="middle",
               containerId=container["id"] if container else None, lineHeight=1.25, autoResize=True)
    if container is not None:
        container["boundElements"].append({"type": "text", "id": el["id"]})
    # SVG
    anchor = {"left": "start", "center": "middle"}[align]
    tx = (x + w / 2) if align == "center" else x
    weight = ' font-weight="bold"' if bold else ""
    for i, line in enumerate(lines):
        ly = y + size * (1.0 + 1.25 * i)
        safe = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        svg.append(f'<text x="{tx:.0f}" y="{ly:.0f}" font-size="{size}" text-anchor="{anchor}" fill="{color}"{weight}>{safe}</text>')
    return el


def box(x, y, w, h, label, shape="rectangle", human=False, ai=False, stroke=BLACK, size=16, align="center"):
    kw = dict(stroke=stroke, bg=GREY if ai else "transparent", style="dashed" if human else "solid")
    if shape == "rectangle":
        kw["roundness"] = {"type": 3}
    el = _base(shape, x, y, w, h, **kw)
    dash = ' stroke-dasharray="8 6"' if human else ""
    fill = GREY if ai else "white"
    if shape == "rectangle":
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{fill}" stroke="{stroke}" stroke-width="2"{dash}/>')
    elif shape == "ellipse":
        svg.append(f'<ellipse cx="{x+w/2}" cy="{y+h/2}" rx="{w/2}" ry="{h/2}" fill="{fill}" stroke="{stroke}" stroke-width="2"{dash}/>')
    elif shape == "diamond":
        pts = f"{x+w/2},{y} {x+w},{y+h/2} {x+w/2},{y+h} {x},{y+h/2}"
        svg.append(f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="2"{dash}/>')
    text(0, 0, label, size=size, align=align, container=el, color=stroke if stroke != BLACK else BLACK)
    return el


def arrow(points, start=None, end=None, label=None, stroke=BLACK, dashed=False, label_at=None):
    x0, y0 = points[0]
    rel = [[px - x0, py - y0] for px, py in points]
    xs, ys = [p[0] for p in rel], [p[1] for p in rel]
    el = _base("arrow", x0, y0, max(xs) - min(xs), max(ys) - min(ys), stroke=stroke,
               style="dashed" if dashed else "solid", roundness=None,
               points=rel, lastCommittedPoint=None, startArrowhead=None, endArrowhead="arrow",
               startBinding={"elementId": start["id"], "focus": 0, "gap": 4} if start else None,
               endBinding={"elementId": end["id"], "focus": 0, "gap": 4} if end else None,
               elbowed=False)
    for target in (start, end):
        if target:
            target["boundElements"].append({"type": "arrow", "id": el["id"]})
    dash = ' stroke-dasharray="8 6"' if dashed else ""
    d = " ".join(f"{px},{py}" for px, py in points)
    svg.append(f'<polyline points="{d}" fill="none" stroke="{stroke}" stroke-width="2"{dash} marker-end="url(#{"ar" if stroke == RED else "ab"})"/>')
    if label:
        lx, ly = label_at or ((points[0][0] + points[-1][0]) / 2 + 8, (points[0][1] + points[-1][1]) / 2 - 10)
        text(lx, ly, label, size=14, color=stroke)
    return el


def down(a, b, label=None, **kw):
    cx = a["x"] + a["width"] / 2
    return arrow([(cx, a["y"] + a["height"]), (cx, b["y"])], a, b, label, **kw)


# =========================================================================== #
# LEFT - BEFORE (usual preparation)
# =========================================================================== #
LX, LW = 100, 320
text(LX - 20, 0, "BEFORE - usual preparation", size=28, bold=True)
text(LX - 20, 40, "the student prepares alone", size=16, color="#868e96")

m1 = box(LX, 100, LW, 70, "Student finishes\nthe PFE report", human=True)
m2 = box(LX, 220, LW, 80, "Rehearses alone or with the supervisor\n(limited time, rarely realistic)", human=True)
m3 = box(LX, 350, LW, 80, "Guesses the jury's questions\nfrom generic lists", human=True)
m4 = box(LX + 60, 480, 200, 120, "Question\nanticipated?", shape="diamond")
m5 = box(LX, 660, LW, 70, "Prepared answer")
m6 = box(LX + 290, 505, 190, 70, "Improvised answer\nunder stress")
down(m1, m2); down(m2, m3); down(m3, m4)
down(m4, m5, label="yes")
arrow([(LX + 260, 540), (LX + 290, 540)], m4, m6, label="no", label_at=(LX + 262, 512))
text(LX - 20, 790,
     "Pain points\n- no realistic rehearsal of the Q&A\n- no feedback on the answers\n- supervisors have little time\n"
     "- weak points of the report are\n  discovered on defense day", size=16)

# =========================================================================== #
# RIGHT - AFTER (Jury PFE AI)
# =========================================================================== #
RX = 700
CX = RX + 350
text(RX, 0, "AFTER - Jury PFE AI", size=28, bold=True)
text(RX, 40, "a simulated jury that read the student's report and slides", size=16, color="#868e96")

a1 = box(CX - 190, 90, 380, 80, "Student uploads report + slides\nand picks the jury (role x temperament)", shape="ellipse", human=True)
a2 = box(CX - 230, 210, 460, 70, "Extract text (PDF / DOCX / PPTX), detect\nsections and language (French / English)")
l1 = box(RX, 330, 330, 190,
         "1. Checks (deterministic, no AI)\n\n- missing sections, length\n- figures, references\n- slide count and density\n- figures on slides vs report",
         size=16)
l2 = box(RX + 370, 330, 330, 190,
         "2. Analysis (Gemini, JSON schema)\n\n- summary, weak points\n- slides / report inconsistencies\n- question bank: jury member,\n  topic, difficulty, expected points",
         ai=True, size=16)
a4 = box(CX - 210, 580, 420, 70, "Jury member asks the next question\nin their role and temperament")
a5 = box(CX - 210, 700, 420, 70, "Student answers\n(typed or dictated, timed)", human=True)
a6 = box(CX - 210, 820, 420, 80, "Guard, then evaluation (Gemini)\nexcerpt + history -> reaction, grade /20\nfeedback + stronger answer", ai=True)
d1 = box(CX - 100, 950, 200, 120, "Answer\nincomplete?", shape="diamond")
fu = box(CX + 190, 975, 260, 70, "Follow-up question\n(jury digs deeper)", stroke=RED)
d2 = box(CX - 100, 1130, 200, 120, "Questions\nleft?", shape="diamond")
a8 = box(CX - 230, 1310, 460, 80, "Debrief (deterministic)\ngrade /20 - weakest topic - points to prepare\nexport Markdown + JSON")
a9 = box(CX - 210, 1440, 420, 80, "Student works on the weak points\nand runs a new session", human=True)

down(a1, a2)
arrow([(CX - 120, 280), (RX + 165, 330)], a2, l1)
arrow([(CX + 120, 280), (RX + 535, 330)], a2, l2)
arrow([(RX + 165, 520), (CX - 120, 580)], l1, a4)
arrow([(RX + 535, 520), (CX + 120, 580)], l2, a4)
down(a4, a5); down(a5, a6); down(a6, d1)
arrow([(CX + 100, 1010), (CX + 190, 1010)], d1, fu, stroke=RED, label="yes", label_at=(CX + 125, 985))
arrow([(CX + 450, 1010), (CX + 520, 1010), (CX + 520, 735), (CX + 210, 735)], fu, a5, stroke=RED,
      label="answer again", label_at=(CX + 530, 860))
down(d1, d2, label="no")
arrow([(CX - 100, 1190), (RX - 40, 1190), (RX - 40, 615), (CX - 210, 615)], d2, a4,
      label="yes:\nnext\nquestion", label_at=(RX - 30, 880))
down(d2, a8, label="no")
down(a8, a9)

# vertical separator between BEFORE and AFTER
_base("line", 610, 0, 0, 1600, stroke="#ced4da", style="dashed", points=[[0, 0], [0, 1600]],
      lastCommittedPoint=None, startBinding=None, endBinding=None, startArrowhead=None, endArrowhead=None)

# Legend
LGX, LGY = RX, 1570
text(LGX, LGY, "Legend", size=18, bold=True)
lg1 = box(LGX, LGY + 35, 170, 46, "automated step", size=14)
lg2 = box(LGX + 190, LGY + 35, 170, 46, "LLM step", ai=True, size=14)
lg3 = box(LGX + 380, LGY + 35, 170, 46, "human step", human=True, size=14)
text(LGX + 570, LGY + 48, "red = follow-up loop", size=14, color=RED)

# =========================================================================== #
# Write files
# =========================================================================== #
scene = {"type": "excalidraw", "version": 2, "source": "https://excalidraw.com",
         "elements": elements, "appState": {"viewBackgroundColor": "#ffffff", "gridSize": None},
         "files": {}}
(OUT / "jury-pfe-workflow.excalidraw").write_text(json.dumps(scene, indent=1), encoding="utf-8")

W, H = 1820, 1730
header = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-60 -30 {W} {H}" width="{W}" height="{H}" '
          f'font-family="Arial, Helvetica, sans-serif">'
          f'<defs>'
          f'<marker id="ab" markerWidth="12" markerHeight="10" refX="10" refY="5" orient="auto"><path d="M0,0 L10,5 L0,10" fill="none" stroke="{BLACK}" stroke-width="2"/></marker>'
          f'<marker id="ar" markerWidth="12" markerHeight="10" refX="10" refY="5" orient="auto"><path d="M0,0 L10,5 L0,10" fill="none" stroke="{RED}" stroke-width="2"/></marker>'
          f'</defs><rect x="-60" y="-30" width="{W}" height="{H}" fill="white"/>'
          f'<line x1="610" y1="0" x2="610" y2="1600" stroke="#ced4da" stroke-width="2" stroke-dasharray="4 8"/>')
# draw shapes first, then arrows, then text, for clean layering
shapes = [s for s in svg if s.startswith(("<rect", "<ellipse", "<polygon"))]
lines = [s for s in svg if s.startswith("<polyline")]
texts = [s for s in svg if s.startswith("<text")]
(OUT / "jury-pfe-workflow.svg").write_text(header + "".join(shapes + lines + texts) + "</svg>", encoding="utf-8")
print(f"wrote {len(elements)} Excalidraw elements + SVG to {OUT}")
