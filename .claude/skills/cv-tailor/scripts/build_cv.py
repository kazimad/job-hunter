#!/usr/bin/env python3
"""Build a tailored CV and cover letter (.docx + .pdf each) from one JSON content file.

Standard library only. By default the .docx is generated from scratch (clean, single-column,
ATS-friendly, Calibri). With --template (or candidate.json "template_docx") the user's own .docx
supplies styles, theme, fonts and page setup; the body is always regenerated.

Usage:
  python3 build_cv.py content.json --out-dir "<folder>" [--candidate candidate.json]
                      [--suffix "JOHN SMITH"] [--template my.docx] [--no-pdf]

content.json schema: see ../references/base_cv_schema.md
(file_title, name, headline, contact_lines, summary, skills, experience, education,
 section_titles, keywords, page_size, font, cover_letter).
"""
import argparse, datetime, json, os, re, shutil, subprocess, sys, tempfile, zipfile
from xml.sax.saxutils import escape

W_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
BULLET_NUM_ID = "1"
PAGE_SIZES = {"A4": (11906, 16838), "LETTER": (12240, 15840)}  # twips
MARGIN_LR, MARGIN_TB = 720, 576  # 0.5" left/right, 0.4" top/bottom

# Set per document in write_docx(): run font (None = inherit from template styles), right tab stop.
CTX = {"font": "Calibri", "tab": 10466}


# ---------------------------------------------------------------- XML helpers
def clean(text):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(text))


def rpr(bold=False, underline=False, sz=20):
    s = ""
    if CTX["font"]:
        f = escape(CTX["font"], {'"': "&quot;"})
        s += f'<w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:cs="{f}" w:eastAsia="{f}"/>'
    if bold:
        s += "<w:b/><w:bCs/>"
    s += f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>'
    if underline:
        s += '<w:u w:val="single"/>'
    return f"<w:rPr>{s}</w:rPr>"


def run(text, bold=False, underline=False, sz=20, tab_before=False):
    tab = "<w:tab/>" if tab_before else ""
    t = f'<w:t xml:space="preserve">{escape(clean(text))}</w:t>' if text else ""
    return f"<w:r>{rpr(bold, underline, sz)}{tab}{t}</w:r>"


def rich_runs(text, sz=20, all_bold=False, tab_before=False):
    """Split '**bold** normal' into runs."""
    out, first = [], True
    for p in re.split(r"(\*\*.+?\*\*)", text or ""):
        if not p:
            continue
        b = p.startswith("**") and p.endswith("**") and len(p) > 4
        out.append(run(p[2:-2] if b else p, bold=b or all_bold, sz=sz, tab_before=tab_before and first))
        first = False
    if not out and tab_before:
        out.append(run("", sz=sz, tab_before=True))
    return "".join(out)


def para(runs_xml, jc=None, bullet=False, sz=20, bold=False, underline=False, keep_next=False, after=0):
    ppr = "<w:keepNext/>" if keep_next else ""
    if bullet:
        ppr += f'<w:numPr><w:ilvl w:val="0"/><w:numId w:val="{BULLET_NUM_ID}"/></w:numPr>'
    ppr += f'<w:tabs><w:tab w:val="right" w:leader="none" w:pos="{CTX["tab"]}"/></w:tabs>'
    ppr += f'<w:spacing w:before="0" w:after="{after}" w:line="276" w:lineRule="auto"/>'
    if bullet:
        ppr += '<w:ind w:left="360" w:hanging="270"/>'
    if jc:
        ppr += f'<w:jc w:val="{jc}"/>'
    ppr += rpr(bold, underline, sz)
    return f"<w:p><w:pPr>{ppr}</w:pPr>{runs_xml}</w:p>"


def empty(sz=20):
    return para("", sz=sz)


def section(title):
    return para(run(title, bold=True, underline=True, sz=21), bold=True, underline=True, sz=21, keep_next=True, after=40)


# ---------------------------------------------------------------- content
def build_header(c):
    b = [para(run(c["name"], bold=True, sz=30), jc="center", bold=True, sz=30)]
    if c.get("headline"):
        b.append(para(rich_runs(c["headline"], sz=22, all_bold=True), jc="center", bold=True, sz=22))
    b.append(empty())
    for line in c.get("contact_lines", []):
        xml = rich_runs(line.get("left", ""))
        if line.get("right"):
            xml += rich_runs(line["right"], tab_before=True)
        b.append(para(xml))
    b.append(empty())
    return b


def build_cover_body(c):
    cl = c["cover_letter"]
    sz = 22
    b = build_header(c)
    date = cl.get("date") or datetime.date.today().strftime("%-d %B %Y")
    b += [para(run(date, sz=sz), sz=sz), empty(sz)]
    # Job Hunter parses "Hiring Team, <company>" ... "Re: <position>" - keep these two lines literal.
    b.append(para(run(f'Hiring Team, {cl["company"]}', bold=True, sz=sz), bold=True, sz=sz))
    b.append(para(run(f'Re: {cl["position"]}', bold=True, sz=sz), bold=True, sz=sz))
    b.append(empty(sz))
    b.append(para(rich_runs(cl.get("greeting", "Dear Hiring Team,"), sz=sz), sz=sz))
    b.append(empty(sz))
    for p_ in cl["paragraphs"]:
        b += [para(rich_runs(p_, sz=sz), jc="both", sz=sz), empty(sz)]
    b.append(para(run(cl.get("closing", "Kind regards,"), sz=sz), sz=sz))
    b.append(para(run(c["name"], bold=True, sz=sz), bold=True, sz=sz))
    return "".join(b)


def build_body(c):
    st = {"summary": "SUMMARY", "skills": "SKILLS", "experience": "RELEVANT EXPERIENCE",
          "education": "EDUCATION & CERTIFICATIONS"}
    st.update(c.get("section_titles") or {})
    b = build_header(c)
    b += [section(st["summary"]), para(rich_runs(c["summary"]), jc="both"), empty()]
    b.append(section(st["skills"]))
    b += [para(rich_runs(s), bullet=True) for s in c["skills"]]
    b += [empty(), section(st["experience"])]
    for job in c["experience"]:
        where = ", ".join(x for x in [job.get("company", ""), job.get("location", "")] if x)
        hdr = run(f'{job["title"]}, {where}' if where else job["title"], bold=True)
        hdr += run(f' {job.get("dates", "")}', bold=True, tab_before=True)
        b.append(para(hdr, bold=True, keep_next=True))
        b += [para(rich_runs(x), bullet=True) for x in job.get("bullets", [])]
        b.append(empty())
    if c.get("education"):
        b.append(section(st["education"]))
        b += [para(rich_runs(e), bullet=True) for e in c["education"]]
    for extra in c.get("extra_sections") or []:
        b += [empty(), section(extra["title"])]
        b += [para(rich_runs(x), bullet=True) for x in extra.get("items", [])]
    return "".join(b)


def plain_text(c):
    chunks = [c["name"], c.get("headline", ""), c["summary"], *c["skills"], *c.get("education", [])]
    for line in c.get("contact_lines", []):
        chunks += [line.get("left", ""), line.get("right", "")]
    for j in c["experience"]:
        chunks += [j["title"], j.get("company", ""), *j.get("bullets", [])]
    for extra in c.get("extra_sections") or []:
        chunks += [extra.get("title", ""), *extra.get("items", [])]
    return re.sub(r"\*\*", "", "\n".join(chunks))


def ats_report(c):
    kws = c.get("keywords") or []
    if not kws:
        print("ATS: no keywords supplied, skipping coverage report")
        return
    text = plain_text(c).lower()
    hit, miss = [], []
    for k in kws:
        pat = r"(?<!\w)" + re.escape(k.lower()) + r"(?:s|es|ed|ing)?(?!\w)"
        (hit if re.search(pat, text) else miss).append(k)
    pct = round(100 * len(hit) / len(kws))
    print(f"ATS keyword coverage: {pct}% ({len(hit)}/{len(kws)})")
    if miss:
        print("MISSING: " + ", ".join(miss))


# ---------------------------------------------------------------- package parts
CT_DOC = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
CT_NUM = "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"
REL_NUM = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering"

NUMBERING = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {W_NS}>'
             '<w:abstractNum w:abstractNumId="90"><w:multiLevelType w:val="hybridMultilevel"/>'
             '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/>'
             '<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="360" w:hanging="270"/></w:pPr>'
             '<w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/></w:rPr></w:lvl></w:abstractNum>'
             f'<w:num w:numId="{BULLET_NUM_ID}"><w:abstractNumId w:val="90"/></w:num></w:numbering>')


def default_parts(font, page_size):
    w, h = PAGE_SIZES.get((page_size or "A4").upper(), PAGE_SIZES["A4"])
    f = escape(font, {'"': "&quot;"})
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          f'<Override PartName="/word/document.xml" ContentType="{CT_DOC}"/>'
          '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
          '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
          f'<Override PartName="/word/numbering.xml" ContentType="{CT_NUM}"/>'
          '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
          '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            '</Relationships>')
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>'
                f'<Relationship Id="rId3" Type="{REL_NUM}" Target="numbering.xml"/>'
                '</Relationships>')
    styles = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {W_NS}>'
              f'<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:cs="{f}" w:eastAsia="{f}"/>'
              '<w:sz w:val="20"/><w:szCs w:val="20"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault>'
              '<w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault>'
              '</w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
              '</w:styles>')
    settings = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:settings {W_NS}>'
                '<w:defaultTabStop w:val="720"/><w:characterSpacingControl w:val="doNotCompress"/>'
                '<w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat>'
                '</w:settings>')
    sect = (f'<w:sectPr><w:pgSz w:w="{w}" w:h="{h}"/><w:pgMar w:top="{MARGIN_TB}" w:right="{MARGIN_LR}" '
            f'w:bottom="{MARGIN_TB}" w:left="{MARGIN_LR}" w:header="360" w:footer="360" w:gutter="0"/></w:sectPr>')
    parts = {"[Content_Types].xml": ct, "_rels/.rels": rels, "word/_rels/document.xml.rels": doc_rels,
             "word/styles.xml": styles, "word/settings.xml": settings, "word/numbering.xml": NUMBERING}
    return parts, sect, w - 2 * MARGIN_LR


def core_xml(title, author):
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{escape(clean(title))}</dc:title><dc:creator>{escape(clean(author))}</dc:creator>'
            '</cp:coreProperties>')


def template_parts(template):
    """Reuse a user .docx: keep styles/theme/fonts/page setup/headers, replace body and numbering."""
    with zipfile.ZipFile(template) as z:
        parts = {i.filename: z.read(i.filename) for i in z.infolist() if not i.filename.endswith("/")}
    doc = parts["word/document.xml"].decode("utf-8")
    m = re.search(r"<w:sectPr\b.*?</w:sectPr>", doc, re.S)
    sect = m.group(0) if m else ""
    pg_w = re.search(r'<w:pgSz\b[^>]*w:w="(\d+)"', sect)
    left = re.search(r'<w:pgMar\b[^>]*w:left="(\d+)"', sect)
    right = re.search(r'<w:pgMar\b[^>]*w:right="(\d+)"', sect)
    width = (int(pg_w.group(1)) if pg_w else 11906) - (int(left.group(1)) if left else 1440) - (int(right.group(1)) if right else 1440)
    head = doc[: doc.index("<w:body>")]
    parts["word/numbering.xml"] = NUMBERING
    ct = parts["[Content_Types].xml"].decode("utf-8")
    if "/word/numbering.xml" not in ct:
        ct = ct.replace("</Types>", f'<Override PartName="/word/numbering.xml" ContentType="{CT_NUM}"/></Types>')
    parts["[Content_Types].xml"] = ct
    rels_name = "word/_rels/document.xml.rels"
    rels = parts.get(rels_name, b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>')
    rels = rels.decode("utf-8") if isinstance(rels, bytes) else rels
    if REL_NUM not in rels:
        rels = rels.replace("</Relationships>", f'<Relationship Id="rIdJhNum" Type="{REL_NUM}" Target="numbering.xml"/></Relationships>')
    parts[rels_name] = rels
    return parts, sect, width, head


def write_docx(body_xml, out_path, template=None, font="Calibri", page_size="A4", title="", author=""):
    if template:
        parts, sect, width, head = template_parts(template)
        CTX["font"] = None if font == "Calibri" else font  # inherit the template's fonts unless asked otherwise
        doc_head = head
    else:
        parts, sect, width = default_parts(font, page_size)
        parts["docProps/core.xml"] = core_xml(title, author)
        CTX["font"] = font
        doc_head = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W_NS}>'
    CTX["tab"] = width
    body = body_xml()  # built after CTX is set
    parts["word/document.xml"] = doc_head + "<w:body>" + body + sect + "</w:body></w:document>"
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", parts.pop("[Content_Types].xml"))
        for name, data in parts.items():
            z.writestr(name, data)


# ---------------------------------------------------------------- PDF
def to_pdf(docx_path, pdf_path, max_pages=2):
    tmp = tempfile.mkdtemp()
    src = os.path.join(tmp, "cv.docx")
    shutil.copy(docx_path, src)
    soffice = shutil.which("soffice") or next(
        (p for p in ["/Applications/LibreOffice.app/Contents/MacOS/soffice"] if os.path.exists(p)), None)
    if soffice:
        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", tmp, src],
                       check=True, capture_output=True, timeout=180)
        engine = "LibreOffice"
    elif os.path.exists("/Applications/Pages.app"):
        dst = os.path.join(tmp, "cv.pdf")
        script = f'''
tell application "Pages"
  set d to open (POSIX file "{src}")
  delay 1
  export d to (POSIX file "{dst}") as PDF
  close d saving no
end tell'''
        subprocess.run(["osascript", "-e", script], check=True, capture_output=True, timeout=180)
        engine = "Pages"
    else:
        sys.exit("No PDF converter found. Install LibreOffice (macOS: brew install --cask libreoffice)")
    shutil.move(os.path.join(tmp, "cv.pdf"), pdf_path)
    shutil.rmtree(tmp, ignore_errors=True)
    with open(pdf_path, "rb") as f:
        pages = len(re.findall(rb"/Type\s*/Page(?!s)", f.read()))
    print(f"PDF via {engine}: {pages} page(s)")
    if pages > max_pages:
        print(f"WARNING: {os.path.basename(pdf_path)} is longer than {max_pages} page(s) - shorten it")
    return pages


def safe_file_part(s):
    # '/' is not allowed in POSIX file names; ':' is displayed as '/' in macOS Finder.
    s = s.replace("/", ":") if sys.platform == "darwin" else s.replace("/", "-")
    return re.sub(r'[\\*?"<>|\x00-\x1f]', "", s).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("content")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--candidate", help="candidate.json (file_suffix, template_docx are read from it)")
    ap.add_argument("--suffix", help="file name suffix, e.g. 'JOHN SMITH'")
    ap.add_argument("--template", help="user .docx whose styles/page setup to reuse")
    ap.add_argument("--no-pdf", action="store_true")
    a = ap.parse_args()
    with open(a.content, encoding="utf-8") as f:
        c = json.load(f)
    cand = {}
    if a.candidate:
        with open(a.candidate, encoding="utf-8") as f:
            cand = json.load(f)
    suffix = a.suffix or cand.get("file_suffix") or c.get("file_suffix") or c["name"].upper()
    template = a.template or cand.get("template_docx") or None
    if template and not os.path.isfile(template):
        print(f"WARNING: template {template} not found - using the built-in layout")
        template = None
    font = c.get("font") or "Calibri"
    page_size = c.get("page_size") or "A4"

    os.makedirs(a.out_dir, exist_ok=True)
    base = safe_file_part(f'CV-{c["file_title"]}-{suffix}')
    docs = [(base, lambda: build_body(c), 2, f'CV - {c["file_title"]}')]
    if c.get("cover_letter"):
        docs.append((safe_file_part(f'Cover Letter-{c["file_title"]}-{suffix}'), lambda: build_cover_body(c), 1,
                     f'Cover Letter - {c["file_title"]}'))
    for name, body, max_pages, title in docs:
        docx_path = os.path.join(a.out_dir, name + ".docx")
        write_docx(body, docx_path, template, font, page_size, title, c["name"])
        print("DOCX:", docx_path)
        if not a.no_pdf:
            pdf_path = os.path.join(a.out_dir, name + ".pdf")
            to_pdf(docx_path, pdf_path, max_pages)
            print("PDF: ", pdf_path)
    if not c.get("cover_letter"):
        print("NOTE: no cover_letter in content.json - cover letter not generated")
    ats_report(c)


if __name__ == "__main__":
    main()
