"""Render the approved memo and its evidence as a native Word document."""
import re
from decimal import Decimal
from io import BytesIO
from urllib.parse import urlsplit

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

LABELS = {
    "pool_balance": "Ending pool balance",
    "late_count": "Loans over 30 days late",
    "late_balance": "Balance over 30 days late",
    "late_share_pct": "Late balance share, loan-file basis",
    "late_share_report_basis_pct": "Late balance share, report basis",
}


def clean_text(text):
    return re.sub(r"[^\u0009\u000a\u000d\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text)


def sec_url(value):
    url = urlsplit(value)
    return url.scheme == "https" and url.hostname in {"www.sec.gov", "sec.gov", "data.sec.gov"} and not url.username


def add_link(paragraph, label, url):
    relationship = paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), relationship)
    run = OxmlElement("w:r")
    style = OxmlElement("w:rPr")
    for tag, value in (("color", "075985"), ("u", "single")):
        element = OxmlElement("w:" + tag)
        element.set(qn("w:val"), value)
        style.append(element)
    run.append(style)
    text = OxmlElement("w:t")
    text.text = clean_text(label)
    run.append(text)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def display(value, unit):
    if value is None:
        return "Unavailable"
    number = Decimal(value)
    if unit == "USD":
        return f"${number:,.2f}"
    if unit == "percent":
        return f"{number:.4f}%"
    return f"{number:,.0f}"


def render_memo(approved):
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Inches(8.5), Inches(11)
    section.top_margin = section.bottom_margin = section.left_margin = section.right_margin = Inches(1)
    for name, size in (("Normal", 12), ("Title", 18), ("Heading 1", 15), ("Heading 2", 12)):
        style = doc.styles[name]
        style.font.name, style.font.size = "Times New Roman", Pt(size)
        fonts = style.element.get_or_add_rPr().get_or_add_rFonts()
        for attr in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            fonts.attrib.pop(qn("w:" + attr), None)
        style.font.color.rgb = RGBColor(0, 0, 0)
    normal = doc.styles["Normal"]
    normal.paragraph_format.line_spacing = 1.1
    normal.paragraph_format.space_after = Pt(6)
    for border in doc.styles["Title"].element.xpath("./w:pPr/w:pBdr/w:bottom"):
        border.set(qn("w:val"), "nil")

    doc.add_heading(clean_text(approved["title"]), 0)
    doc.add_paragraph(f"Approved revision {approved['revision']}")
    for block in approved["text"].splitlines():
        doc.add_paragraph(clean_text(block))
    doc.add_heading("Cited figures and SEC filings", 1)
    for item in approved["citations"]:
        doc.add_heading(f"{LABELS[item['measure']]} ({item['period']}, SEC CIK {item['trust_id']})", 2)
        doc.add_paragraph(
            f"Calculated {display(item['value'], item['unit'])}. "
            f"Reported {display(item['reported_value'], item['unit'])}. "
            f"Status {item['status'].replace('_', ' ')}."
        )
        if item.get("reason") and item["status"] != "reconciled":
            doc.add_paragraph(clean_text(item["reason"]))
        if denominator := item.get("denominator"):
            doc.add_paragraph(
                f"Denominator {display(denominator['value'], 'USD')}, "
                f"{denominator['basis'].replace('_', ' ')}."
            )
        sources = [s for s in item["sources"] if sec_url(s["url"])]
        for source in sources:
            label = "SEC servicer report" if source["kind"] == "servicer_report" else "SEC loan-level filing"
            if source.get("line"):
                label += ", " + source["line"]
            add_link(doc.add_paragraph(), label, source["url"])
        if not sources:
            doc.add_paragraph("SEC filing link unavailable in the cited evidence.")
    output = BytesIO()
    doc.save(output)
    return output.getvalue()
