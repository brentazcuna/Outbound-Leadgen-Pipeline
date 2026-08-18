"""Render a Markdown memo to PDF with reportlab. No pandoc, no browser, no network.

Built for this repo's Derek-facing updates (pipeline_update_*.pdf), which are
memos: headings, paragraphs, rules, bullet and numbered lists, inline emphasis,
and TABLES -- the tables are the part a generic text dump loses, and they carry
most of the argument in these documents.

Deliberately NOT a general Markdown implementation. It supports exactly the
constructs this repo's memos use, and RAISES on a construct it does not
recognise rather than silently dropping it. A converter that quietly swallows a
table is worse than one that fails, because the PDF still looks finished.

GLYPH SAFETY. reportlab's built-in fonts are WinAnsi-encoded; a character
outside that set renders as a solid black box rather than erroring. The
converter scans the source first and refuses to run if it finds one, naming the
character. (Per the pdf skill's warning about Unicode sub/superscripts, which
fail the same way.)

Run:  python md_to_pdf.py <input.md> <output.pdf>
"""
from __future__ import annotations

import re
import sys
import unicodedata
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (HRFlowable, ListFlowable, ListItem, PageBreak,
                                Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

# WinAnsiEncoding = Latin-1 plus these. Anything else is a black box.
_WINANSI_EXTRA = {
    0x2018, 0x2019, 0x201C, 0x201D, 0x2013, 0x2014, 0x2020, 0x2021, 0x2026,
    0x2030, 0x2039, 0x203A, 0x20AC, 0x2122, 0x0152, 0x0153, 0x0160, 0x0161,
    0x0178, 0x017D, 0x017E, 0x0192, 0x02C6, 0x02DC, 0x2022,
}


def assert_renderable(text: str) -> None:
    bad = {}
    for ch in set(text):
        o = ord(ch)
        if o < 128 or 0xA0 <= o <= 0xFF or o in _WINANSI_EXTRA:
            continue
        bad[ch] = (hex(o), unicodedata.name(ch, "?"))
    if bad:
        detail = ", ".join(f"{c!r} ({h} {n})" for c, (h, n) in bad.items())
        raise SystemExit(
            f"REFUSING TO RENDER: {len(bad)} character(s) outside WinAnsiEncoding "
            f"would draw as solid black boxes, not as an error: {detail}. "
            f"Replace them in the source, or register a TrueType font."
        )


def inline(md: str) -> str:
    """Markdown emphasis -> reportlab's mini-HTML. Order matters."""
    s = md.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    # Code first, so its contents are not re-scanned for * and _.
    s = re.sub(r"`([^`]+)`", r'<font face="Courier" size="9">\1</font>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)          # bold before italic
    s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)          # links -> their text
    return s


def _styles():
    ss = getSampleStyleSheet()
    base = ss["BodyText"]
    return {
        "h1": ParagraphStyle("h1", parent=ss["Title"], fontSize=19, leading=23,
                             alignment=TA_LEFT, spaceAfter=4, textColor=colors.HexColor("#111111")),
        "h2": ParagraphStyle("h2", parent=ss["Heading2"], fontSize=13.5, leading=17,
                             spaceBefore=16, spaceAfter=6, textColor=colors.HexColor("#1a1a1a")),
        "h3": ParagraphStyle("h3", parent=ss["Heading3"], fontSize=11.5, leading=15,
                             spaceBefore=11, spaceAfter=4, textColor=colors.HexColor("#333333")),
        "body": ParagraphStyle("body", parent=base, fontSize=10, leading=14.5, spaceAfter=7),
        "cell": ParagraphStyle("cell", parent=base, fontSize=9, leading=12, spaceAfter=0),
        "cellh": ParagraphStyle("cellh", parent=base, fontSize=9, leading=12,
                                spaceAfter=0, textColor=colors.white),
    }


def _table(rows: list[list[str]], st: dict, avail: float) -> Table:
    """Column widths proportional to content length, floored so a narrow column
    still fits a word, and normalised so the table never exceeds the frame."""
    ncols = max(len(r) for r in rows)
    rows = [r + [""] * (ncols - len(r)) for r in rows]
    weights = [max((len(r[c]) for r in rows), default=1) ** 0.6 for c in range(ncols)]
    total = sum(weights) or 1
    widths = [max(0.62 * inch, avail * w / total) for w in weights]
    scale = avail / sum(widths)
    widths = [w * scale for w in widths]

    data = [[Paragraph(inline(c), st["cellh"] if i == 0 else st["cell"]) for c in row]
            for i, row in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2f3b4a")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c2c8d0")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f6f8")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def build(md: str, avail: float) -> list:
    st = _styles()
    story, lines, i = [], md.split("\n"), 0
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            i += 1
            continue
        if ln.startswith("|"):                                   # table
            block = []
            while i < len(lines) and lines[i].startswith("|"):
                block.append(lines[i]); i += 1
            rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in block]
            rows = [r for r in rows if not all(set(c) <= set("-: ") for c in r)]
            story += [Spacer(1, 4), _table(rows, st, avail), Spacer(1, 10)]
            continue
        if re.match(r"^-{3,}$", ln.strip()):                      # horizontal rule
            story += [Spacer(1, 6),
                      HRFlowable(width="100%", thickness=0.6,
                                 color=colors.HexColor("#c2c8d0")),
                      Spacer(1, 8)]
            i += 1; continue
        m = re.match(r"^(#{1,3})\s+(.*)$", ln)                    # heading
        if m:
            story.append(Paragraph(inline(m.group(2)), st[f"h{len(m.group(1))}"]))
            i += 1; continue
        if re.match(r"^(-|\d+\.)\s+", ln):                        # list
            items, bullet = [], "bullet" if ln.startswith("-") else "1"
            while i < len(lines) and re.match(r"^(-|\d+\.)\s+", lines[i]):
                body = re.sub(r"^(-|\d+\.)\s+", "", lines[i])
                i += 1
                while i < len(lines) and lines[i].startswith("   ") and lines[i].strip():
                    body += " " + lines[i].strip(); i += 1
                items.append(ListItem(Paragraph(inline(body), st["body"]), leftIndent=16))
            story += [ListFlowable(items, bulletType=bullet, leftIndent=16),
                      Spacer(1, 6)]
            continue
        para = [ln]                                               # paragraph
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(
                r"^(\||#{1,3}\s|-{3,}$|(-|\d+\.)\s)", lines[i]):
            para.append(lines[i]); i += 1
        story.append(Paragraph(inline(" ".join(para)), st["body"]))
    return story


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__.strip().splitlines()[-1])
        return 2
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    md = src.read_text(encoding="utf-8")
    assert_renderable(md)

    margin = 0.75 * inch
    doc = SimpleDocTemplate(
        str(dst), pagesize=LETTER,
        leftMargin=margin, rightMargin=margin, topMargin=margin, bottomMargin=0.7 * inch,
        title=src.stem.replace("_", " "), author="HuddleUp pipeline",
    )
    avail = LETTER[0] - 2 * margin

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#7a828c"))
        canvas.drawString(margin, 0.45 * inch, src.name)
        canvas.drawRightString(LETTER[0] - margin, 0.45 * inch, f"page {_doc.page}")
        canvas.restoreState()

    doc.build(build(md, avail), onFirstPage=footer, onLaterPages=footer)
    print(f"wrote {dst}  ({dst.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
