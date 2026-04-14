"""
DOCX 简历/Cover Letter 写入器
Resume 模式: bullet points, 蓝色主题
CL 模式: 叙事段落，专业信件格式
"""
from __future__ import annotations
from datetime import date
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

COLOR_PRIMARY = RGBColor(0x1e, 0x40, 0xaf)
COLOR_GRAY    = RGBColor(0x6b, 0x72, 0x80)
COLOR_CV_ACC  = RGBColor(0x0f, 0x6e, 0x56)


def _hr(doc):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after  = Pt(2)
    pBdr = OxmlElement("w:pBdr")
    bot  = OxmlElement("w:bottom")
    bot.set(qn("w:val"), "single"); bot.set(qn("w:sz"), "4")
    bot.set(qn("w:space"), "1");    bot.set(qn("w:color"), "E5E7EB")
    pBdr.append(bot)
    p._p.get_or_add_pPr().append(pBdr)


def _section(doc, text, accent):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after  = Pt(4)
    run = p.add_run(text.upper())
    run.bold = True; run.font.size = Pt(10); run.font.color.rgb = accent
    _hr(doc)


def _write_resume(doc, data, accent):
    basic = data.get("basic", {})

    # Name
    name_p = doc.add_paragraph()
    name_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    nr = name_p.add_run(basic.get("name", ""))
    nr.bold = True; nr.font.size = Pt(22); nr.font.color.rgb = accent

    # Contact
    contacts = [v for k in ("email","phone","location","linkedin") if (v := basic.get(k,""))]
    cp = doc.add_paragraph("  |  ".join(contacts))
    cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for r in cp.runs: r.font.size = Pt(9); r.font.color.rgb = COLOR_GRAY

    # Summary
    if summary := data.get("summary",""):
        _section(doc, "Summary", accent)
        p = doc.add_paragraph(summary)
        p.paragraph_format.space_after = Pt(4)
        for r in p.runs: r.font.size = Pt(10)

    # Experience
    if work_exp := data.get("work_experience", []):
        _section(doc, "Professional Experience", accent)
        for job in work_exp:
            ep = doc.add_paragraph()
            ep.paragraph_format.space_before = Pt(6); ep.paragraph_format.space_after = Pt(1)
            tr = ep.add_run(job.get("title",""))
            tr.bold = True; tr.font.size = Pt(11)
            pr = ep.add_run(f"  {job.get('start','')} - {job.get('end','')}")
            pr.font.size = Pt(9); pr.font.color.rgb = COLOR_GRAY
            sp = doc.add_paragraph()
            sp.paragraph_format.space_after = Pt(2)
            cr = sp.add_run(f"{job.get('company','')}  .  {job.get('location','')}")
            cr.italic = True; cr.font.size = Pt(10); cr.font.color.rgb = COLOR_GRAY
            for bullet in job.get("bullets", []):
                bp = doc.add_paragraph(style="List Bullet")
                bp.paragraph_format.left_indent = Cm(0.4); bp.paragraph_format.space_after = Pt(1)
                br = bp.add_run(bullet); br.font.size = Pt(10)

    # Education
    if education := data.get("education", []):
        _section(doc, "Education", accent)
        for edu in education:
            ep = doc.add_paragraph()
            ep.paragraph_format.space_before = Pt(4)
            er = ep.add_run(f"{edu.get('school','')}  -  {edu.get('degree','')}, {edu.get('major','')}")
            er.bold = True; er.font.size = Pt(10)
            gr = ep.add_run(f"  ({edu.get('graduation','')})")
            gr.font.size = Pt(9); gr.font.color.rgb = COLOR_GRAY

    # Credentials
    if credentials := data.get("credentials", []):
        _section(doc, "Credentials & Certifications", accent)
        for c in credentials:
            cp2 = doc.add_paragraph(style="List Bullet")
            cp2.paragraph_format.space_after = Pt(1)
            cp2.add_run(c).font.size = Pt(10)

    # Skills
    if skills_hl := data.get("skills", {}).get("highlight", []):
        _section(doc, "Core Skills", accent)
        sp = doc.add_paragraph("  .  ".join(skills_hl))
        sp.paragraph_format.space_after = Pt(4)
        for r in sp.runs: r.font.size = Pt(10)

    # AI section
    if ai_text := data.get("ai_section", ""):
        _section(doc, "AI Projects & Tech", accent)
        if "GitHub:" in ai_text:
            parts = ai_text.split("GitHub:", 1)
            body = parts[0].strip()
            github = "GitHub: " + parts[1].strip()
        else:
            body = ai_text; github = ""
        if body:
            pp = doc.add_paragraph(body)
            pp.paragraph_format.space_after = Pt(2)
            for r in pp.runs: r.font.size = Pt(10)
        if github:
            gp = doc.add_paragraph()
            gp.paragraph_format.space_after = Pt(4)
            gr2 = gp.add_run(github)
            gr2.font.size = Pt(10); gr2.font.color.rgb = accent


def _write_cover_letter(doc, data, accent):
    basic = data.get("basic", {})

    # Name header
    name_p = doc.add_paragraph()
    name_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    nr = name_p.add_run(basic.get("name", ""))
    nr.bold = True; nr.font.size = Pt(18); nr.font.color.rgb = accent

    # Contact line
    contacts = [v for k in ("email","phone","location","linkedin") if (v := basic.get(k,""))]
    cp = doc.add_paragraph("  |  ".join(contacts))
    cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for r in cp.runs: r.font.size = Pt(9); r.font.color.rgb = COLOR_GRAY

    # Divider
    _hr(doc)

    # Date
    date_p = doc.add_paragraph(date.today().strftime("%B %d, %Y"))
    date_p.paragraph_format.space_before = Pt(12)
    date_p.paragraph_format.space_after  = Pt(4)
    for r in date_p.runs: r.font.size = Pt(10); r.font.color.rgb = COLOR_GRAY

    # Salutation
    sal = doc.add_paragraph("Dear Hiring Team,")
    sal.paragraph_format.space_before = Pt(8)
    sal.paragraph_format.space_after  = Pt(8)
    for r in sal.runs: r.font.size = Pt(10); r.bold = True

    # Body paragraphs
    for para_text in data.get("paragraphs", []):
        p = doc.add_paragraph(para_text)
        p.paragraph_format.space_after = Pt(10)
        p.paragraph_format.first_line_indent = Cm(0)
        for r in p.runs: r.font.size = Pt(10)

    # Sign-off
    doc.add_paragraph("Sincerely,").runs[0].font.size = Pt(10)
    sig = doc.add_paragraph()
    sig.paragraph_format.space_before = Pt(16)
    sr = sig.add_run(basic.get("name", ""))
    sr.bold = True; sr.font.size = Pt(10); sr.font.color.rgb = accent


def write(data: dict, output_path: str) -> None:
    doc  = Document()
    mode = data.get("mode", "resume")
    accent = COLOR_CV_ACC if mode == "cl" else COLOR_PRIMARY

    for section in doc.sections:
        section.top_margin    = Cm(1.8)
        section.bottom_margin = Cm(1.8)
        section.left_margin   = Cm(2.0)
        section.right_margin  = Cm(2.0)

    if mode == "cl":
        _write_cover_letter(doc, data, accent)
    else:
        _write_resume(doc, data, accent)

    doc.save(output_path)
