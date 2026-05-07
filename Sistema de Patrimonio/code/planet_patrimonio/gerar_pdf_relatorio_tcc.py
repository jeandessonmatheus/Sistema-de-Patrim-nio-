from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


BASE_DIR = Path(__file__).resolve().parent
MD_FILE = BASE_DIR / "RELATORIO_TCC_AVALIACAO_SISTEMA_PATRIMONIO_2026.md"
PDF_FILE = BASE_DIR / "RELATORIO_TCC_AVALIACAO_SISTEMA_PATRIMONIO_2026.pdf"


def _styles():
    styles = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "TitleCustom",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=18,
            leading=22,
            alignment=TA_CENTER,
            spaceAfter=12,
            textColor=colors.HexColor("#102a43"),
        ),
        "subtitle": ParagraphStyle(
            "SubtitleCustom",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=13,
            leading=17,
            spaceBefore=8,
            spaceAfter=6,
            textColor=colors.HexColor("#243b53"),
        ),
        "section": ParagraphStyle(
            "SectionCustom",
            parent=styles["Heading3"],
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=15,
            spaceBefore=8,
            spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "BodyCustom",
            parent=styles["BodyText"],
            fontName="Helvetica",
            fontSize=10.5,
            leading=14,
            alignment=TA_JUSTIFY,
            spaceAfter=6,
        ),
        "bullet": ParagraphStyle(
            "BulletCustom",
            parent=styles["BodyText"],
            fontName="Helvetica",
            fontSize=10.5,
            leading=14,
            leftIndent=14,
            firstLineIndent=-8,
            alignment=TA_JUSTIFY,
            spaceAfter=3,
        ),
    }


def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def build_pdf():
    if not MD_FILE.exists():
        raise FileNotFoundError(f"Arquivo nao encontrado: {MD_FILE}")

    styles = _styles()
    content = MD_FILE.read_text(encoding="utf-8")
    lines = content.splitlines()

    story = []
    for raw in lines:
        line = raw.rstrip()
        if not line:
            story.append(Spacer(1, 6))
            continue
        if line.strip() == "---":
            story.append(Spacer(1, 10))
            continue

        escaped = _escape(line)
        if line.startswith("# "):
            story.append(Paragraph(escaped[2:].strip(), styles["title"]))
        elif line.startswith("## "):
            story.append(Paragraph(escaped[3:].strip(), styles["subtitle"]))
        elif line.startswith("### "):
            story.append(Paragraph(escaped[4:].strip(), styles["section"]))
        elif line[:2].isdigit() and line[1] == ".":
            story.append(Paragraph(escaped, styles["bullet"]))
        elif line.startswith("- "):
            story.append(Paragraph(f"• {escaped[2:].strip()}", styles["bullet"]))
        else:
            story.append(Paragraph(escaped, styles["body"]))

    doc = SimpleDocTemplate(
        str(PDF_FILE),
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36,
        title="Relatorio TCC - Sistema de Patrimonio",
        author="Codex",
    )
    doc.build(story)
    return PDF_FILE


if __name__ == "__main__":
    out = build_pdf()
    print(f"PDF gerado com sucesso: {out}")

