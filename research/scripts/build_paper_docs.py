"""Phase 7: Generate formatted DOCX and PDF editions of ClaimSense_AI_Research_Paper.md."""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Tuple
from xml.sax.saxutils import escape

from docx import Document  # type: ignore
from docx.shared import Inches, Pt, RGBColor  # type: ignore
from docx.enum.text import WD_ALIGN_PARAGRAPH  # type: ignore
from PIL import Image as PILImage  # type: ignore
from reportlab.lib import colors  # type: ignore
from reportlab.lib.pagesizes import LETTER  # type: ignore
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # type: ignore
from reportlab.lib.units import inch  # type: ignore
from reportlab.platypus import (  # type: ignore
    Image as RLImage,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PAPER_DIR = REPO_ROOT / "research" / "paper"
MD_PATH = PAPER_DIR / "ClaimSense_AI_Research_Paper.md"
DOCX_PATH = PAPER_DIR / "ClaimSense_AI_Research_Paper.docx"
PDF_PATH = PAPER_DIR / "ClaimSense_AI_Research_Paper.pdf"


def md_inline_to_plain(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    return text.strip()


def md_inline_to_rml(text: str) -> str:
    # Escape XML first, then restore supported bold/italic/code tags
    escaped = escape(text.strip())
    escaped = re.sub(r"`([^`]+)`", r"<font name='Courier' size='9'>\1</font>", escaped)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"\*(.+?)\*", r"<i>\1</i>", escaped)
    return escaped


def parse_blocks(lines: List[str]) -> List[Tuple[str, object]]:
    blocks: List[Tuple[str, object]] = []
    i = 0
    n = len(lines)
    while i < n:
        raw = lines[i].rstrip("\r\n")
        stripped = raw.strip()
        if not stripped or stripped == "---":
            i += 1
            continue

        if stripped.startswith("#"):
            lvl = len(stripped) - len(stripped.lstrip("#"))
            title = stripped[lvl:].strip()
            blocks.append(("heading", (lvl, title)))
            i += 1
            continue

        img_match = re.match(r"^!\[(.*?)\]\((.*?)\)$", stripped)
        if img_match:
            caption, rel_path = img_match.group(1), img_match.group(2)
            blocks.append(("image", (caption, (PAPER_DIR / rel_path).resolve())))
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < n and stripped.endswith("|"):
            table_lines = []
            while i < n and lines[i].strip().startswith("|"):
                table_lines.append(lines[i].strip())
                i += 1
            rows: List[List[str]] = []
            for row_idx, tline in enumerate(table_lines):
                cells = [c.strip() for c in tline.strip("|").split("|")]
                # Skip markdown separator row (--- / ---:)
                if row_idx == 1 and all(re.match(r"^:?-{2,}:?$", c) for c in cells):
                    continue
                rows.append(cells)
            if rows:
                blocks.append(("table", rows))
            continue

        # Bullet / numbered / paragraph accumulation
        if stripped.startswith("- ") or re.match(r"^\d+\.\s+", stripped):
            blocks.append(("list_item", stripped))
            i += 1
            continue

        para_parts = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt == "---"
                or nxt.startswith("#")
                or nxt.startswith("|")
                or nxt.startswith("![")
                or nxt.startswith("- ")
                or re.match(r"^\d+\.\s+", nxt)
            ):
                break
            para_parts.append(nxt)
            i += 1
        blocks.append(("paragraph", " ".join(para_parts)))
    return blocks


def build_docx(blocks: List[Tuple[str, object]]) -> None:
    doc = Document()
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)

    for btype, data in blocks:
        if btype == "heading":
            lvl, txt = data  # type: ignore
            clean = md_inline_to_plain(str(txt))
            if lvl == 1:
                p = doc.add_heading(clean, level=0)
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            else:
                doc.add_heading(clean, level=min(int(lvl), 4))
        elif btype == "paragraph":
            p = doc.add_paragraph(md_inline_to_plain(str(data)))
            p.paragraph_format.space_after = Pt(6)
        elif btype == "list_item":
            p = doc.add_paragraph(md_inline_to_plain(str(data)))
            p.paragraph_format.left_indent = Inches(0.25)
            p.paragraph_format.space_after = Pt(3)
        elif btype == "image":
            caption, img_path = data  # type: ignore
            if Path(img_path).exists():
                p_img = doc.add_paragraph()
                p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_img.add_run().add_picture(str(img_path), width=Inches(6.2))
                p_cap = doc.add_paragraph(f"Figure: {caption}")
                p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                if p_cap.runs:
                    p_cap.runs[0].italic = True
                    p_cap.runs[0].font.size = Pt(9)
                    p_cap.runs[0].font.color.rgb = RGBColor(0x4B, 0x55, 0x63)
        elif btype == "table":
            rows: List[List[str]] = data  # type: ignore
            tbl = doc.add_table(rows=len(rows), cols=len(rows[0]))
            tbl.style = "Table Grid"
            for r_i, row in enumerate(rows):
                for c_i, cell in enumerate(row):
                    if c_i < len(tbl.rows[r_i].cells):
                        p = tbl.rows[r_i].cells[c_i].paragraphs[0]
                        run = p.add_run(md_inline_to_plain(cell))
                        run.font.size = Pt(8.5)
                        if r_i == 0:
                            run.bold = True
            doc.add_paragraph().paragraph_format.space_after = Pt(4)

    doc.save(str(DOCX_PATH))


def build_pdf(blocks: List[Tuple[str, object]]) -> None:
    doc = SimpleDocTemplate(
        str(PDF_PATH),
        pagesize=LETTER,
        leftMargin=0.65 * inch,
        rightMargin=0.65 * inch,
        topMargin=0.65 * inch,
        bottomMargin=0.65 * inch,
        title="ClaimSense AI Research Paper",
    )
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("PaperTitle", parent=styles["Title"], fontSize=15, leading=19, spaceAfter=10, alignment=1)
    h2_st = ParagraphStyle("PaperH2", parent=styles["Heading2"], fontSize=12, leading=15, spaceBefore=10, spaceAfter=4, textColor=colors.HexColor("#1e3a8a"))
    h3_st = ParagraphStyle("PaperH3", parent=styles["Heading3"], fontSize=10.5, leading=13.5, spaceBefore=7, spaceAfter=3, textColor=colors.HexColor("#0f172a"))
    body_st = ParagraphStyle("PaperBody", parent=styles["BodyText"], fontSize=9.5, leading=13, spaceAfter=5)
    list_st = ParagraphStyle("PaperList", parent=body_st, leftIndent=14, spaceAfter=3)
    cap_st = ParagraphStyle("PaperCap", parent=body_st, fontSize=8.5, leading=11, alignment=1, textColor=colors.HexColor("#475569"), spaceAfter=8)
    tbl_hdr_st = ParagraphStyle("TblHdr", parent=body_st, fontSize=7.5, leading=9.5, textColor=colors.white)
    tbl_cell_st = ParagraphStyle("TblCell", parent=body_st, fontSize=7.5, leading=9.5)

    story = []
    avail_w = LETTER[0] - 1.3 * inch

    for btype, data in blocks:
        if btype == "heading":
            lvl, txt = data  # type: ignore
            rml = md_inline_to_rml(str(txt))
            if lvl == 1:
                story.append(Paragraph(rml, title_st))
            elif lvl == 2:
                story.append(Paragraph(rml, h2_st))
            else:
                story.append(Paragraph(rml, h3_st))
        elif btype == "paragraph":
            story.append(Paragraph(md_inline_to_rml(str(data)), body_st))
        elif btype == "list_item":
            story.append(Paragraph(md_inline_to_rml(str(data)), list_st))
        elif btype == "image":
            caption, img_path = data  # type: ignore
            p = Path(img_path)
            if p.exists():
                with PILImage.open(p) as im:
                    iw, ih = im.size
                target_w = min(avail_w, 6.4 * inch)
                target_h = target_w * (ih / iw)
                if target_h > 3.9 * inch:
                    target_h = 3.9 * inch
                    target_w = target_h * (iw / ih)
                story.append(Spacer(1, 4))
                story.append(RLImage(str(p), width=target_w, height=target_h))
                story.append(Paragraph(f"<i>Figure: {escape(str(caption))}</i>", cap_st))
        elif btype == "table":
            rows: List[List[str]] = data  # type: ignore
            ncols = max(len(r) for r in rows)
            col_w = avail_w / ncols
            rl_rows = []
            for r_i, row in enumerate(rows):
                st = tbl_hdr_st if r_i == 0 else tbl_cell_st
                rl_rows.append([Paragraph(md_inline_to_rml(c), st) for c in row])
            tbl = Table(rl_rows, colWidths=[col_w] * ncols, repeatRows=1)
            tbl.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]))
            story.append(Spacer(1, 4))
            story.append(tbl)
            story.append(Spacer(1, 6))

    doc.build(story)


def main() -> None:
    lines = MD_PATH.read_text(encoding="utf-8").splitlines()
    blocks = parse_blocks(lines)
    build_docx(blocks)
    build_pdf(blocks)
    print(f"DOCX generated ({DOCX_PATH.stat().st_size} bytes): {DOCX_PATH}")
    print(f"PDF  generated ({PDF_PATH.stat().st_size} bytes): {PDF_PATH}")


if __name__ == "__main__":
    main()
