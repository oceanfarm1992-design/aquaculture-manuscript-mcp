"""Assembles a real .docx manuscript file from structured content.

This is a rendering tool, not a writing tool: it lays out whatever title,
abstract, sections, tables, and references it's given into a real Word
document with standard academic manuscript formatting. It never invents
content — a missing section, empty references list, or placeholder text is
passed through as given, not filled in with something plausible-sounding.
"""

from __future__ import annotations

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt


def _set_academic_style(document: Document) -> None:
    style = document.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(12)


def _add_table(document: Document, caption: str, headers: list[str], rows: list[list]) -> None:
    caption_p = document.add_paragraph()
    caption_run = caption_p.add_run(caption)
    caption_run.bold = True
    caption_run.font.size = Pt(11)

    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Light Grid Accent 1"
    header_cells = table.rows[0].cells
    for i, header in enumerate(headers):
        header_cells[i].text = str(header)
        for p in header_cells[i].paragraphs:
            for r in p.runs:
                r.bold = True

    for row in rows:
        cells = table.add_row().cells
        for i, value in enumerate(row):
            cells[i].text = "" if value is None else str(value)

    document.add_paragraph()


def export_manuscript_docx(
    output_path: str,
    title: str,
    abstract: str,
    keywords: list[str],
    sections: list[dict],
    authors: list[str] | None = None,
    tables: list[dict] | None = None,
    references: list[str] | None = None,
    ai_disclosure: str | None = None,
) -> dict:
    """Write a real .docx manuscript file to output_path.

    sections: ordered list of {"heading": str, "body": str}, e.g.
        [{"heading": "Introduction", "body": "..."},
         {"heading": "Materials and Methods", "body": "..."}, ...]
    tables: optional list of {"caption": str, "headers": [str, ...],
        "rows": [[...], ...]}, inserted in order after the sections.
    references: optional list of pre-formatted citation strings (this tool
        does not format or verify citations — see resolve_doi_metadata /
        validate_bibtex for that).
    ai_disclosure: optional exact declaration text (see draft_ai_disclosure)
        to place in its own section before the references list.

    Returns file path, word counts per section, and table/reference counts —
    not a judgment on whether the content is publication-ready.
    """
    document = Document()
    _set_academic_style(document)

    title_p = document.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title_p.add_run(title)
    title_run.bold = True
    title_run.font.size = Pt(14)

    if authors:
        authors_p = document.add_paragraph()
        authors_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        authors_p.add_run(", ".join(authors)).italic = True

    document.add_paragraph()

    abstract_heading = document.add_paragraph()
    abstract_heading.add_run("Abstract").bold = True
    document.add_paragraph(abstract)

    if keywords:
        keywords_p = document.add_paragraph()
        keywords_p.add_run("Keywords: ").bold = True
        keywords_p.add_run(", ".join(keywords))

    document.add_page_break()

    word_counts = {"Abstract": len(abstract.split())}

    for section in sections:
        heading = section.get("heading", "")
        body = section.get("body", "")
        document.add_heading(heading, level=1)
        for paragraph_text in body.split("\n\n"):
            if paragraph_text.strip():
                document.add_paragraph(paragraph_text.strip())
        word_counts[heading] = len(body.split())

    for table_spec in tables or []:
        _add_table(
            document,
            table_spec.get("caption", ""),
            table_spec.get("headers", []),
            table_spec.get("rows", []),
        )

    if ai_disclosure:
        document.add_heading(
            "Declaration of generative AI and AI-assisted technologies in the manuscript preparation process",
            level=1,
        )
        document.add_paragraph(ai_disclosure)

    if references:
        document.add_heading("References", level=1)
        for ref in references:
            p = document.add_paragraph(ref)
            p.paragraph_format.left_indent = Pt(18)
            p.paragraph_format.first_line_indent = Pt(-18)

    document.save(output_path)

    return {
        "file_path": output_path,
        "word_counts": word_counts,
        "table_count": len(tables or []),
        "reference_count": len(references or []),
        "has_ai_disclosure": bool(ai_disclosure),
    }


# ---------------------------------------------------------------------------
# Annotated bibliography — for literature-review work, where a full manuscript
# layout (abstract, keywords, IMRaD sections) doesn't fit.
# ---------------------------------------------------------------------------

_AUTO_MARK = "\u26a0"


def _add_hyperlink(paragraph, url: str, text: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    r_id = paragraph.part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    for tag, val in (("w:color", "0B5C8A"), ("w:u", "single")):
        el = OxmlElement(tag)
        el.set(qn("w:val"), val)
        rpr.append(el)
    run.append(rpr)
    t = OxmlElement("w:t")
    t.text = text
    t.set(qn("xml:space"), "preserve")
    run.append(t)
    link.append(run)
    paragraph._p.append(link)


def _add_marked_text(paragraph, text: str, bold: bool = False) -> None:
    """Render *italic* spans (journal and species names) inside citation text."""
    import re

    for part in re.split(r"(\*[^*]+\*)", text):
        if not part:
            continue
        if len(part) > 2 and part.startswith("*") and part.endswith("*"):
            run = paragraph.add_run(part[1:-1])
            run.italic = True
        else:
            run = paragraph.add_run(part)
        if bold:
            run.bold = True


def _add_page_number_footer(section, label: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    p = section.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    lead = p.add_run(f"{label}  ·  page ")
    lead.font.size = Pt(9)
    field = p.add_run()
    field.font.size = Pt(9)
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    for el in (begin, instr, end):
        field._r.append(el)


def export_annotated_bibliography_docx(
    output_path: str,
    title: str,
    entries: list[dict],
    intro: list[str] | None = None,
    gaps: list[str] | None = None,
    unannotated: list[str] | None = None,
) -> dict:
    """Write an annotated bibliography to a real .docx file.

    entries: list of {"citation": str, "doi": str | None, "finding": str,
        "relevance": str, "section": str | None, "auto_summary": bool}.
        Citation text may mark italics with *asterisks*. Entries are grouped
        under their "section" heading in first-appearance order.
        auto_summary=True marks a finding taken from a machine-generated
        summary (see fetch_abstract) with a warning sign and a note to check
        the paper. A missing finding or relevance is left out, never filled.
    intro: optional paragraphs before the list (scope, how it was checked).
    gaps: optional numbered list of research gaps.
    unannotated: optional citation strings found but not annotated.
    """
    import re

    from docx.shared import Cm, RGBColor

    if not entries:
        raise ValueError("entries is empty — nothing to export")
    for i, entry in enumerate(entries):
        if not str(entry.get("citation", "")).strip():
            raise ValueError(f"entry {i} has no citation")

    document = Document()
    normal = document.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(6)
    accent = RGBColor(0x1F, 0x4E, 0x5F)
    for style_name, size in (("Title", 20), ("Heading 1", 14)):
        st = document.styles[style_name]
        st.font.name = "Calibri"
        st.font.size = Pt(size)
        st.font.color.rgb = accent
        st.paragraph_format.keep_with_next = True
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21.0), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2.3)

    title_p = document.add_paragraph(style="Title")
    _add_marked_text(title_p, title)
    for paragraph_text in intro or []:
        if paragraph_text.strip():
            _add_marked_text(document.add_paragraph(), paragraph_text.strip())

    if any(e.get("auto_summary") for e in entries):
        note = document.add_paragraph()
        warn = note.add_run(f"{_AUTO_MARK} ")
        warn.font.name = "Segoe UI Symbol"
        note.add_run(
            "marks a finding taken from a machine-generated summary because the "
            "authors' abstract was not openly available. Check it against the full paper before citing."
        ).italic = True

    order: list[str] = []
    grouped: dict[str, list[dict]] = {}
    for entry in entries:
        key = (entry.get("section") or "").strip()
        if key not in grouped:
            order.append(key)
            grouped[key] = []
        grouped[key].append(entry)

    for key in order:
        if key:
            document.add_heading(key, level=1)
        for entry in grouped[key]:
            p = document.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.9)
            p.paragraph_format.first_line_indent = Cm(-0.9)
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            _add_marked_text(p, entry["citation"].strip())
            doi = (entry.get("doi") or "").strip()
            if doi:
                doi = re.sub(r"^(https?://doi\.org/|doi:)", "", doi)
                p.add_run(" ")
                _add_hyperlink(p, f"https://doi.org/{doi}", f"https://doi.org/{doi}")
            if entry.get("auto_summary"):
                warn = p.add_run(f" {_AUTO_MARK}")
                warn.font.name = "Segoe UI Symbol"
            for label, field in (("Finding", "finding"), ("Relevance", "relevance")):
                text = (entry.get(field) or "").strip()
                if not text:
                    continue
                if field == "finding" and entry.get("auto_summary"):
                    label = "Finding (auto-summary)"
                b = document.add_paragraph(style="List Bullet")
                b.paragraph_format.left_indent = Cm(1.5)
                b.paragraph_format.space_after = Pt(2)
                b.add_run(f"{label}: ").italic = True
                _add_marked_text(b, text)

    if gaps:
        document.add_heading("Research gaps", level=1)
        for gap in gaps:
            _add_marked_text(document.add_paragraph(style="List Number"), gap)

    if unannotated:
        document.add_heading("Found but not annotated", level=1)
        for item in unannotated:
            _add_marked_text(document.add_paragraph(style="List Bullet"), item)

    _add_page_number_footer(section, re.sub(r"\*", "", title))
    document.core_properties.title = re.sub(r"\*", "", title)
    document.save(output_path)

    return {
        "file_path": output_path,
        "entry_count": len(entries),
        "sections": [k for k in order if k],
        "auto_summary_count": sum(1 for e in entries if e.get("auto_summary")),
        "entries_without_doi": sum(1 for e in entries if not (e.get("doi") or "").strip()),
        "gap_count": len(gaps or []),
    }
