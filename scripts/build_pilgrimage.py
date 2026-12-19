#!/usr/bin/env python3
"""Build Pilgrimage EPUB volumes and combined edition from Gutenberg #4657 and #4658."""
import html
import os
import re
import sys
import uuid
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
COVER_1 = REPO_ROOT / "cover-volume-1.jpg"
COVER_2 = REPO_ROOT / "cover-volume-2.jpg"
OUT_EPUB_1 = REPO_ROOT / "Personal-Narrative-of-a-Pilgrimage-to-Al-Madinah-and-Meccah-Vol-1.epub"
OUT_EPUB_2 = REPO_ROOT / "Personal-Narrative-of-a-Pilgrimage-to-Al-Madinah-and-Meccah-Vol-2.epub"
OUT_EPUB_COMBINED = REPO_ROOT / "Personal-Narrative-of-a-Pilgrimage-to-Al-Madinah-and-Meccah.epub"

CSS = """
body { font-family: serif; line-height: 1.45; margin: 0 5%; }
h1, h2, h3 { text-align: center; font-weight: normal; margin: 1.4em 0 0.8em; }
p { margin: 0.4em 0; text-indent: 1.2em; }
p.noindent, h1 + p, h2 + p, h3 + p { text-indent: 0; }
a.noteref { text-decoration: none; color: inherit; }
a.noteref sup { font-size: 0.72em; line-height: 0; vertical-align: super; font-weight: bold; }
section.footnotes { margin-top: 2em; padding-top: 0.8em; border-top: 1px solid #888; font-size: 0.9em; }
section.footnotes h3 { text-align: left; font-size: 0.95em; letter-spacing: 0.08em; text-transform: uppercase; }
aside.footnote { margin: 0 0 0.7em; }
aside.footnote p { text-indent: 0; }
span.fn-num { font-weight: bold; margin-right: 0.3em; }
a.fn-backref { text-decoration: none; margin-left: 0.35em; }
div.cover-page { text-align: center; margin: 0; padding: 0; }
img { max-width: 100%; }
"""

FN_REF = re.compile(r"\[FN#(\d+)\]")
PAGE_MARK = re.compile(r"\[p\.[0-9ivxlcdmIVXLCDM]+\]")


def local(tag):
    return tag.split("}")[-1] if tag else tag


def spine_html(epub_path):
    z = zipfile.ZipFile(epub_path)
    opf_name = [n for n in z.namelist() if n.endswith(".opf")][0]
    opf_dir = os.path.dirname(opf_name)
    root = ET.fromstring(z.read(opf_name))
    manifest = {}
    for item in root.iter():
        if local(item.tag) == "item":
            manifest[item.attrib["id"]] = item.attrib["href"]
    files = []
    for itemref in root.iter():
        if local(itemref.tag) == "itemref":
            href = manifest[itemref.attrib["idref"]]
            path = os.path.normpath(os.path.join(opf_dir, href)).replace("\\", "/")
            if path.endswith((".xhtml", ".html", ".htm")):
                files.append(path)
    return z, files


def body_inner(xhtml):
    m = re.search(r"<body[^>]*>(.*)</body>", xhtml, flags=re.S | re.I)
    return m.group(1) if m else xhtml


def strip_pg(fragment):
    fragment = re.sub(r"<header\b[^>]*>.*?</header>", "", fragment, flags=re.S | re.I)
    if "*** START OF THE PROJECT GUTENBERG" in fragment:
        fragment = fragment.split("*** START OF THE PROJECT GUTENBERG", 1)[1]
        fragment = re.sub(r"^.*?\*\*\*", "", fragment, count=1, flags=re.S)
    if "*** END OF THE PROJECT GUTENBERG" in fragment:
        fragment = fragment.split("*** END OF THE PROJECT GUTENBERG", 1)[0]
    if "FULL PROJECT GUTENBERG" in fragment.upper() and "START: FULL LICENSE" in fragment.upper():
        return ""
    fragment = re.sub(r"Project Gutenberg(?:™|&trade;|&#8482;)?", "", fragment, flags=re.I)
    fragment = re.sub(r"gutenberg\.org", "", fragment, flags=re.I)
    return fragment


def strip_ids(fragment):
    return re.sub(r'\s+id="[^"]*"', "", fragment)


def text_of(fragment):
    t = re.sub(r"<[^>]+>", " ", fragment)
    t = html.unescape(t)
    return re.sub(r"\s+", " ", t).strip()


def repair_fragment(fragment):
    from html.parser import HTMLParser

    void = {"br", "img", "hr", "meta", "link", "input", "col", "area", "base", "wbr"}

    class Bal(HTMLParser):
        def __init__(self):
            super().__init__()
            self.stack = []

        def handle_starttag(self, tag, attrs):
            if tag not in void:
                self.stack.append(tag)

        def handle_startendtag(self, tag, attrs):
            return

        def handle_endtag(self, tag):
            if tag in void:
                return
            if tag in self.stack:
                while self.stack and self.stack[-1] != tag:
                    self.stack.pop()
                if self.stack:
                    self.stack.pop()

    bal = Bal()
    bal.feed(fragment)
    bal.close()
    if bal.stack:
        fragment += "".join("</%s>" % tag for tag in reversed(bal.stack))
    return fragment


def wrap(title, body):
    body = repair_fragment(body)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="en" lang="en">\n'
        '<head><meta charset="utf-8"/><title>%s</title>'
        '<link href="../css/stylesheet.css" rel="stylesheet" type="text/css"/></head>\n'
        "<body>\n%s\n</body></html>\n"
    ) % (html.escape(title, quote=False), body)


def cover_xhtml(title):
    return wrap(title, '<div class="cover-page"><img src="../images/cover.jpg" alt="Cover"/></div>')


def write_epub(path, meta, cover_jpg, chapters):
    book_uuid = "urn:uuid:%s" % uuid.uuid4()
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    toc_chapters = [c for c in chapters if c.get("in_toc", True)]
    nav_items = "\n".join(
        '<li><a href="text/%s">%s</a></li>' % (c["filename"], html.escape(c["title"], quote=False))
        for c in toc_chapters
    )
    nav = (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="en" lang="en">\n'
        '<head><meta charset="utf-8"/><title>%s</title></head><body>\n'
        '<nav epub:type="toc" id="toc"><h1>Contents</h1><ol>\n%s\n</ol></nav>\n</body></html>\n'
    ) % (html.escape(meta["title"], quote=False), nav_items)
    ncx_points = []
    for i, c in enumerate(toc_chapters, 1):
        ncx_points.append(
            '<navPoint id="navPoint-%d" playOrder="%d"><navLabel><text>%s</text></navLabel><content src="text/%s"/></navPoint>'
            % (i, i, html.escape(c["title"], quote=False), c["filename"])
        )
    ncx = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        '<head><meta name="dtb:uid" content="%s"/><meta name="dtb:depth" content="1"/></head>\n'
        '<docTitle><text>%s</text></docTitle><navMap>\n%s\n</navMap></ncx>\n'
    ) % (book_uuid, html.escape(meta["title"], quote=False), "\n".join(ncx_points))
    manifest = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="css/stylesheet.css" media-type="text/css"/>',
        '<item id="cover-image" href="images/cover.jpg" media-type="image/jpeg" properties="cover-image"/>',
        '<item id="cover" href="text/cover.xhtml" media-type="application/xhtml+xml"/>',
    ]
    spine = ['<itemref idref="cover"/>']
    for i, c in enumerate(chapters, 1):
        manifest.append(
            '<item id="c%d" href="text/%s" media-type="application/xhtml+xml"/>' % (i, c["filename"])
        )
        spine.append('<itemref idref="c%d"/>' % i)
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id" xml:lang="en">\n'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        '<dc:identifier id="pub-id">%s</dc:identifier>\n'
        "<dc:title>%s</dc:title>\n"
        "<dc:creator>%s</dc:creator>\n"
        "<dc:language>en</dc:language>\n"
        "<dc:publisher>%s</dc:publisher>\n"
        "<dc:date>%s</dc:date>\n"
        "<dc:description>%s</dc:description>\n"
        "<dc:rights>Public domain. Burton text.</dc:rights>\n"
        '<meta property="dcterms:modified">%s</meta>\n'
        '<meta name="cover" content="cover-image"/>\n'
        "</metadata>\n<manifest>\n%s\n</manifest>\n<spine toc=\"ncx\">\n%s\n</spine>\n</package>\n"
    ) % (
        book_uuid,
        html.escape(meta["title"], quote=False),
        html.escape(meta["author"], quote=False),
        html.escape(meta["publisher"], quote=False),
        meta["date"],
        html.escape(meta["description"], quote=False),
        modified,
        "\n".join(manifest),
        "\n".join(spine),
    )
    container = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>
"""
    for blob in (container, opf, nav, ncx, cover_xhtml(meta["title"])):
        ET.fromstring(blob.encode("utf-8"))
    broken = []
    for c in chapters:
        root = ET.fromstring(c["xhtml"].encode("utf-8"))
        ids = set()
        for el in root.iter():
            eid = el.attrib.get("id")
            if eid:
                if eid in ids:
                    raise RuntimeError("duplicate id %s in %s" % (eid, c["filename"]))
                ids.add(eid)
        for el in root.iter():
            href = el.attrib.get("href", "")
            if href.startswith("#fn") and href[1:] not in ids:
                broken.append((c["filename"], href))
        if "Project Gutenberg" in c["xhtml"] or "gutenberg.org" in c["xhtml"].lower():
            raise RuntimeError("Gutenberg trademark remains in %s" % c["filename"])
    if broken:
        raise RuntimeError("broken links: %s" % broken[:8])
    cover_path = str(cover_jpg)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/content.opf", opf, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/nav.xhtml", nav, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/toc.ncx", ncx, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/css/stylesheet.css", CSS, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/text/cover.xhtml", cover_xhtml(meta["title"]), compress_type=zipfile.ZIP_DEFLATED)
        z.write(cover_path, "OEBPS/images/cover.jpg", compress_type=zipfile.ZIP_DEFLATED)
        for c in chapters:
            z.writestr("OEBPS/text/%s" % c["filename"], c["xhtml"], compress_type=zipfile.ZIP_DEFLATED)
    print("WROTE", path, os.path.getsize(path), "chapters", len(chapters))


def link_chapter(prefix, body, notes_by_num, ref_counter):
    used = []

    def repl(m):
        num = m.group(1)
        if num not in notes_by_num:
            return m.group(0)
        ref_counter[num] = ref_counter.get(num, 0) + 1
        n = ref_counter[num]
        rid = "fnref-%s-%s" % (prefix, num) if n == 1 else "fnref-%s-%s-%d" % (prefix, num, n)
        if num not in used:
            used.append(num)
        return (
            '<a class="noteref" epub:type="noteref" id="%s" href="#fn-%s-%s"><sup>%s</sup></a>'
            % (rid, prefix, num, num)
        )

    linked = FN_REF.sub(repl, body)
    if not used:
        return linked, 0
    blocks = []
    for num in used:
        paras = notes_by_num[num]
        rendered = []
        back = '<a class="fn-backref" href="#fnref-%s-%s">↩</a>' % (prefix, num)
        for i, p in enumerate(paras):
            if not p.strip().startswith("<"):
                p = "<p>%s</p>" % p
            if i == 0:
                p = re.sub(
                    r"(<p\b[^>]*>)", r'\1<span class="fn-num">%s.</span> ' % num, p, count=1
                )
            if i == len(paras) - 1:
                p = re.sub(r"</p>\s*$", back + "</p>", p)
            rendered.append(p)
        blocks.append(
            '<aside class="footnote" epub:type="footnote" id="fn-%s-%s">\n%s\n</aside>'
            % (prefix, num, "\n".join(rendered))
        )
    section = (
        '<section class="footnotes" epub:type="footnotes"><h3>Notes</h3>\n%s\n</section>'
        % "\n".join(blocks)
    )
    return linked + "\n" + section, len(used)


def is_skip_file(xhtml):
    plain = text_of(xhtml).upper()
    if "FULL PROJECT GUTENBERG" in plain and "START: FULL LICENSE" in plain:
        return True
    if plain.startswith("THE PROJECT GUTENBERG EBOOK") or "THIS EBOOK IS FOR THE USE OF ANYONE ANYWHERE" in plain[:500]:
        if len(plain) < 2500:
            return True
    return False


def strip_page_marks(fragment):
    fragment = PAGE_MARK.sub("", fragment)
    fragment = re.sub(r"\[p\.\d+\s+", "", fragment)
    return fragment


def split_pilgrimage_chapters(html_blob):
    pattern = re.compile(
        r"(<(?:p|h[1-6])\b[^>]*>\s*(?:\[p\.[0-9ivxlcdmIVXLCDM]+\])?\s*(?:CHAPTER [IVXLC]+\.|APPENDIX [IVXLC]+\.|APPENDICES\.)(?:\[FN#\d+\])?\s*</(?:p|h[1-6])>)",
        re.I,
    )
    parts = pattern.split(html_blob)
    chapters = []
    if parts[0].strip():
        chapters.append(("Front matter", parts[0]))
    for i in range(1, len(parts), 2):
        heading = text_of(parts[i])
        heading = PAGE_MARK.sub("", heading)
        heading = FN_REF.sub("", heading).strip()
        body = parts[i] + (parts[i + 1] if i + 1 < len(parts) else "")
        chapters.append((heading, body))
    return chapters


def pilgrimage_notes_and_link(prefix, chapter_html):
    chapter_html = strip_page_marks(chapter_html)
    chapter_html = re.sub(r"\[FN#\s*l\]", "[FN#1]", chapter_html, flags=re.I)
    chapter_html = re.sub(r"\[FN#\s+(\d+)\]", r"[FN#\1]", chapter_html)
    paras = list(re.finditer(r"<p\b[^>]*>.*?</p>", chapter_html, flags=re.S | re.I))
    def_idx = None
    for i, m in enumerate(paras):
        plain = text_of(m.group(0))
        if plain.startswith("[FN#1]") and i > len(paras) * 0.35:
            def_idx = i
            break
    if def_idx is None:
        return chapter_html, 0, 0
    body = chapter_html[: paras[def_idx].start()]
    notes_html = strip_ids(chapter_html[paras[def_idx].start() :])
    notes = []
    index = {}
    for para in re.findall(r"<p\b[^>]*>.*?</p>", notes_html, flags=re.S | re.I):
        inner = re.sub(r"^<p\b[^>]*>|</p>$", "", para, flags=re.S | re.I)
        bits = re.split(r"(\[FN#\d+\])", inner)
        if len(bits) == 1:
            if notes:
                notes[-1][1].append("<p>%s</p>" % inner)
            continue
        if bits[0].strip() and notes:
            notes[-1][1].append("<p>%s</p>" % bits[0])
        k = 1
        while k < len(bits):
            num = re.search(r"\d+", bits[k]).group(0)
            content = bits[k + 1] if k + 1 < len(bits) else ""
            piece = "<p>%s</p>" % content.strip()
            if num in index:
                notes[index[num]][1].append(piece)
            else:
                index[num] = len(notes)
                notes.append([num, [piece]])
            k += 2
    notes_by_num = {n: paras_ for n, paras_ in notes}
    linked, used = link_chapter(prefix, body, notes_by_num, {})
    return linked, used, len(notes)


def pilgrimage_blob_from_epub(gid, collect_transcriber=False):
    epub_path = SRC / ("pg%d.epub" % gid)
    z, files = spine_html(epub_path)
    blobs = []
    transcriber = []
    for path in files:
        raw = z.read(path).decode("utf-8", "replace")
        if is_skip_file(raw):
            continue
        inner = strip_pg(body_inner(raw))
        if collect_transcriber and "TRANSCRIBER" in inner.upper():

            def pull(m):
                transcriber.append(m.group(0))
                return ""

            inner = re.sub(r"<p\b[^>]*>[^<]*TRANSCRIBER.*?</p>", pull, inner, flags=re.S | re.I)
        if text_of(inner):
            blobs.append(inner)
    z.close()
    return "\n".join(blobs), transcriber


def chapters_from_blob(combined, *, include_transcriber, transcriber):
    raw_chapters = split_pilgrimage_chapters(combined)
    chapters = []
    total_used = 0
    total_defs = 0
    for i, (title, body) in enumerate(raw_chapters, 1):
        linked, used, defs = pilgrimage_notes_and_link("p%03d" % i, strip_ids(body))
        total_used += used
        total_defs += defs
        chapters.append(
            {
                "filename": "ch%03d.xhtml" % i,
                "title": title,
                "xhtml": wrap(title, linked),
                "in_toc": True,
            }
        )
    if include_transcriber and transcriber:
        chapters.append(
            {
                "filename": "transcriber.xhtml",
                "title": "Transcriber note",
                "xhtml": wrap(
                    "Transcriber note",
                    "<h2>Transcriber note</h2>\n" + "\n".join(strip_ids(p) for p in transcriber),
                ),
                "in_toc": True,
            }
        )
    return chapters, total_used, total_defs


META_BASE = {
    "author": "Richard Francis Burton",
    "publisher": "Burton annotated edition",
    "date": "1855-01-01",
}


def build_pilgrimage_volume(volume):
    gid = 4657 if volume == 1 else 4658
    cover = COVER_1 if volume == 1 else COVER_2
    out_path = OUT_EPUB_1 if volume == 1 else OUT_EPUB_2
    combined, transcriber = pilgrimage_blob_from_epub(gid, collect_transcriber=(volume == 2))
    chapters, total_used, total_defs = chapters_from_blob(
        combined,
        include_transcriber=(volume == 2),
        transcriber=transcriber,
    )
    desc = (
        "Richard Francis Burton's account of his pilgrimage to Medina and Mecca, Volume %d, "
        "with linked notes."
        % volume
    )
    meta = {
        **META_BASE,
        "title": "Personal Narrative of a Pilgrimage to Al-Madinah and Meccah, Volume %d" % volume,
        "description": desc,
    }
    print(
        "VOLUME", volume, "chapters", len(chapters), "linked note groups", total_used,
        "defs", total_defs, "transcriber paras", len(transcriber),
    )
    write_epub(out_path, meta, cover, chapters)


def build_pilgrimage_combined(cover, out_path):
    blobs = []
    transcriber = []
    for gid in (4657, 4658):
        blob, tr = pilgrimage_blob_from_epub(gid, collect_transcriber=True)
        if blob:
            blobs.append(blob)
        transcriber.extend(tr)
    combined = "\n".join(blobs)
    chapters, total_used, total_defs = chapters_from_blob(
        combined,
        include_transcriber=True,
        transcriber=transcriber,
    )
    print(
        "COMBINED chapters", len(chapters), "linked note groups", total_used,
        "defs", total_defs, "transcriber paras", len(transcriber),
    )
    write_epub(
        out_path,
        {
            **META_BASE,
            "title": "Personal Narrative of a Pilgrimage to Al-Madinah and Meccah",
            "description": "Richard Francis Burton's account of his pilgrimage to Medina and Mecca, with linked notes.",
        },
        cover,
        chapters,
    )


def main():
    for gid in (4657, 4658):
        p = SRC / ("pg%d.epub" % gid)
        if not p.is_file():
            print("Missing source:", p, file=sys.stderr)
            sys.exit(1)
    for cover in (COVER_1, COVER_2):
        if not cover.is_file():
            print("Missing cover:", cover, file=sys.stderr)
            sys.exit(1)
    build_pilgrimage_volume(1)
    build_pilgrimage_volume(2)
    build_pilgrimage_combined(COVER_1, OUT_EPUB_COMBINED)


if __name__ == "__main__":
    main()