"""PDF -> fixed-layout EPUB 3 (Kindle / KDP friendly).

Every PDF page becomes one XHTML page made of absolutely positioned HTML
elements (<img>, <div>). NO inline SVG is used on purpose: Kindle's KF8
converter ignores plain-`href` SVG <image> elements, which made every image
disappear in Kindle Previewer.
"""
import datetime
import hashlib
import io
import re
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from pathlib import Path
from xml.dom import minidom
from xml.sax.saxutils import escape

from pypdf import PdfReader

from .interpret import Unsupported, interpret_page

FONT_DIR = Path(__file__).resolve().parent / "fonts"

# family -> (CSS family name, CSS fallback stack, ascent+descent em, ascent em, {(bold, italic): file})
FAMILIES = {
    "sans": ("Liberation Sans", '"Liberation Sans",Helvetica,Arial,sans-serif', 1.117, 0.905, "LiberationSans"),
    "serif": ("Liberation Serif", '"Liberation Serif","Times New Roman",Times,serif', 1.107, 0.891, "LiberationSerif"),
    "mono": ("Liberation Mono", '"Liberation Mono","Courier New",Courier,monospace', 1.133, 0.833, "LiberationMono"),
}
STYLE_SUFFIX = {(False, False): "Regular", (True, False): "Bold", (False, True): "Italic", (True, True): "BoldItalic"}


class Options(object):
    def __init__(self, **kw):
        self.title = None
        self.author = None
        self.publisher = None
        self.language = "en"
        self.description = None
        self.subjects = []
        self.identifier = None
        self.cover_page = 1
        self.px_per_inch = 100.0
        self.raster_dpi = 200
        self.toc = "auto"            # auto | outline | headings | none
        self.heading_ratio = 1.5
        self.mode = "auto"           # auto | text | raster
        self.validate = True
        for k, v in kw.items():
            if not hasattr(self, k):
                raise TypeError("unknown option " + k)
            setattr(self, k, v)


class Report(object):
    def __init__(self):
        self.pages = 0
        self.raster_pages = []       # [(page_no, reason)]
        self.font_notes = set()
        self.toc_entries = 0
        self.toc_source = "none"
        self.warnings = []
        self.problems = []
        self.size_bytes = 0
        self.viewport = (0, 0)
        self.images = 0
        self.text_lines = 0

    def summary(self):
        lines = [
            "pages: %d  (text pages: %d, rasterised: %d)" % (self.pages, self.pages - len(self.raster_pages), len(self.raster_pages)),
            "viewport: %dx%d px   images: %d   text lines: %d" % (self.viewport[0], self.viewport[1], self.images, self.text_lines),
            "table of contents: %d entries (%s)" % (self.toc_entries, self.toc_source),
            "size: %.1f MB" % (self.size_bytes / 1e6),
        ]
        for n, why in self.raster_pages[:20]:
            lines.append("  rasterised page %d: %s" % (n, why))
        if len(self.raster_pages) > 20:
            lines.append("  ... and %d more rasterised pages" % (len(self.raster_pages) - 20))
        for w in self.warnings:
            lines.append("warning: " + w)
        for p in self.problems:
            lines.append("PROBLEM: " + p)
        if self.opts_validated:
            lines.append("structural validation: %s" % ("FAILED" if self.problems else "ok"))
        return "\n".join(lines)

    opts_validated = False


_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def esc(s):
    return escape(_BAD_XML.sub("", s), {'"': "&quot;"})


# --------------------------------------------------------------------------- helpers

def _find_font_file(family, bold, italic):
    stem = FAMILIES[family][4]
    p = FONT_DIR / ("%s-%s.ttf" % (stem, STYLE_SUFFIX[(bold, italic)]))
    return p if p.exists() else None


def _run_pdftoppm(pdf, page_no, dpi, out_dir):
    exe = shutil.which("pdftoppm")
    if not exe:
        raise RuntimeError("pdftoppm (poppler) is required to rasterise pages: brew install poppler / apt install poppler-utils")
    prefix = Path(out_dir) / ("r%d" % page_no)
    subprocess.run([exe, "-jpeg", "-jpegopt", "quality=90", "-r", str(dpi), "-f", str(page_no), "-l", str(page_no),
                    "-singlefile", str(pdf), str(prefix)], check=True, capture_output=True)
    return prefix.with_suffix(".jpg").read_bytes()


def _to_jpeg_bytes(data):
    """Return JPEG bytes Kindle can display (CMYK / alpha / PNG are converted)."""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if data[:3] == b"\xff\xd8\xff" and im.mode in ("RGB", "L"):
        return data
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92, optimize=True)
    return buf.getvalue()


def _page_images(page):
    out = {}
    try:
        for img in page.images:
            out[img.name.rsplit(".", 1)[0]] = img
    except Exception:
        pass
    return out


# --------------------------------------------------------------------------- toc

def _flatten_outline(reader, outline, level=1, acc=None):
    acc = [] if acc is None else acc
    for item in outline:
        if isinstance(item, list):
            _flatten_outline(reader, item, level + 1, acc)
        else:
            try:
                acc.append((reader.get_destination_page_number(item), str(item.title), level))
            except Exception:
                pass
    return acc


def _heading_toc(pages, ratio):
    sizes = {}
    for elems in pages:
        for e in elems or []:
            if e[0] == "text":
                n = sum(len(r[3]) for r in e[3])
                sizes[round(e[3][0][1], 1)] = sizes.get(round(e[3][0][1], 1), 0) + n
    if not sizes:
        return []
    body = max(sizes, key=sizes.get)
    found = []
    for pi, elems in enumerate(pages):
        if pi == 0 or not elems:
            continue
        group, gsize = [], None
        for e in elems:
            if e[0] != "text":
                continue
            sz = round(e[3][0][1], 1)
            txt = "".join(r[3] for r in e[3]).strip()
            if sz >= body * ratio and 0 < len(txt) <= 90:
                if gsize is None or abs(sz - gsize) < 0.05:
                    group.append(txt); gsize = sz
                    continue
            if group:
                break
        if group:
            found.append((pi, " ".join(group), gsize))
    if not found:
        return []
    top = max(s for _, _, s in found)
    out, last = [], None
    for pi, label, s in found:
        if label == last:
            continue
        last = label
        out.append((pi, label.title() if label.isupper() else label, 1 if s >= top - 0.05 else 2))
    # a single heading size => flat list
    return out


def build_toc(reader, pages, opts):
    toc, source = [], "none"
    if opts.toc in ("auto", "outline"):
        try:
            toc = _flatten_outline(reader, reader.outline)
            source = "PDF bookmarks"
        except Exception:
            toc = []
    if not toc and opts.toc in ("auto", "headings"):
        toc = _heading_toc(pages, opts.heading_ratio)
        source = "detected headings"
    toc = [(p, t.strip() or "Untitled", min(l, 2)) for p, t, l in toc if 0 <= p < len(pages)]
    seen, uniq = set(), []
    for e in toc:
        if (e[0], e[1]) not in seen:
            seen.add((e[0], e[1])); uniq.append(e)
    toc = uniq
    if not any(p == 0 for p, _, _ in toc):
        toc.insert(0, (0, "Cover", 1))
    if len(toc) == 1 and len(pages) > 1:
        toc.append((1 if len(pages) > 1 else 0, "Start of book", 1))
        source = "default"
    # a level-2 entry needs a level-1 parent before it
    if toc and toc[0][2] != 1:
        toc[0] = (toc[0][0], toc[0][1], 1)
    return toc, source


# --------------------------------------------------------------------------- html

def _html_text(e, K, used):
    _, x, y, runs = e
    f0, s0 = runs[0][0], max(r[1] for r in runs)
    asc = FAMILIES[f0.family][3]
    parts = []
    for font, size, col, txt, ws in runs:
        used.add((font.family, font.bold, font.italic))
        cls = font.family + (" b" if font.bold else "") + (" i" if font.italic else "")
        sty = "font-size:%.2fpx;color:%s" % (size * K, col)
        if abs(ws) > 0.15:
            sty += ";word-spacing:%.2fpx" % (ws * K)
        parts.append('<span class="%s" style="%s">%s</span>' % (cls, sty, esc(txt)))
    return '<div class="t %s" style="left:%.2fpx;top:%.2fpx;font-size:%.2fpx">%s</div>' % (
        f0.family, x * K, (y - asc * s0) * K, s0 * K, "".join(parts))


def _css(used):
    css = ["html,body{margin:0;padding:0;background:#ffffff;}",
           ".pg{position:relative;overflow:hidden;background:#fff;}",
           ".pg div,.pg img{position:absolute;margin:0;padding:0;}",
           ".t{white-space:pre;}", ".b{font-weight:bold;}", ".i{font-style:italic;}"]
    for fam, (name, stack, lh, asc, stem) in FAMILIES.items():
        css.append(".%s{font-family:%s;line-height:%s;}" % (fam, stack, lh))
    embedded, notes = [], set()
    for fam, b, i in sorted(used):
        f = _find_font_file(fam, b, i)
        if f is None:
            notes.add("%s (%s%s) is not embedded: a system font will be substituted. Add %s-%s.ttf to pdf2kindle/fonts/ to embed it."
                      % (FAMILIES[fam][0], "bold " if b else "", "italic" if i else "regular", FAMILIES[fam][4], STYLE_SUFFIX[(b, i)]))
            continue
        embedded.append(f)
        css.append('@font-face{font-family:"%s";font-weight:%s;font-style:%s;src:url(../fonts/%s);}'
                   % (FAMILIES[fam][0], "bold" if b else "normal", "italic" if i else "normal", f.name))
    return "\n".join(css) + "\n", embedded, notes


# --------------------------------------------------------------------------- build

def convert(pdf_path, out_path, opts=None, log=print):
    opts = opts or Options()
    pdf_path, out_path = Path(pdf_path), Path(out_path)
    reader = PdfReader(str(pdf_path))
    info = reader.metadata or {}
    title = opts.title or str(info.get("/Title") or pdf_path.stem)
    author = opts.author or str(info.get("/Author") or "") or "Unknown"
    rep = Report()
    n = len(reader.pages)
    rep.pages = n
    mb = reader.pages[0].mediabox
    PW, PH = float(mb.width), float(mb.height)
    K = opts.px_per_inch / 72.0
    W, H = int(round(PW * K)), int(round(PH * K))
    rep.viewport = (W, H)
    for i, p in enumerate(reader.pages):
        if abs(float(p.mediabox.width) - PW) > 1 or abs(float(p.mediabox.height) - PH) > 1:
            rep.warnings.append("page %d has a different size; fixed-layout EPUB uses one size, it will be stretched/cropped" % (i + 1))
            break

    tmp = Path(tempfile.mkdtemp(prefix="pdf2kindle_"))
    try:
        # 1. interpret pages (or mark for rasterising)
        elems = [None] * n
        for i, page in enumerate(reader.pages):
            if opts.mode == "raster":
                rep.raster_pages.append((i + 1, "forced by --mode raster")); continue
            try:
                elems[i] = interpret_page(reader, page, float(page.mediabox.height))
            except Unsupported as exc:
                if opts.mode == "text":
                    raise SystemExit("page %d is not reproducible as text: %s (use --mode auto to rasterise such pages)" % (i + 1, exc))
                rep.raster_pages.append((i + 1, str(exc)))

        toc, rep.toc_source = build_toc(reader, elems, opts)
        rep.toc_entries = len(toc)
        used = set()
        uid = "urn:uuid:" + (str(uuid.uuid5(uuid.NAMESPACE_URL, "pdf2kindle/" + title + author)) if not opts.identifier else opts.identifier)
        modified = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        files = {}       # zip path -> bytes
        manifest, spine = [], []
        img_by_hash = {}

        def add_image(data, name_hint):
            h = hashlib.sha1(data).hexdigest()
            if h not in img_by_hash:
                fname = "%s.jpg" % name_hint
                files["OEBPS/images/" + fname] = data
                img_by_hash[h] = fname
            return img_by_hash[h]

        page_xhtml = []
        for i, page in enumerate(reader.pages):
            body = []
            if elems[i] is None:
                data = _run_pdftoppm(pdf_path, i + 1, opts.raster_dpi, tmp)
                fname = add_image(data, "page%03d" % (i + 1))
                try:
                    snippet = re.sub(r"\s+", " ", page.extract_text() or "").strip()[:400]
                except Exception:
                    snippet = ""
                alt = ("Page %d. %s" % (i + 1, snippet)).strip()
                body.append('<img src="../images/%s" alt="%s" style="left:0px;top:0px;width:%dpx;height:%dpx"/>' % (fname, esc(alt), W, H))
            else:
                imgs = _page_images(page)
                label = next((t for p2, t, _ in reversed(toc) if p2 <= i), "Page %d" % (i + 1))
                for e in elems[i]:
                    if e[0] == "rect":
                        _, x, y, w, h, fl, st, sw = e
                        sty = "left:%.2fpx;top:%.2fpx;width:%.2fpx;height:%.2fpx" % (x * K, y * K, w * K, h * K)
                        if fl:
                            sty += ";background:" + fl
                        if st:
                            bw = max(sw * K, 1.0)
                            sty += ";border:%.2fpx solid %s;box-sizing:border-box" % (bw, st)
                        body.append('<div style="%s"></div>' % sty)
                    elif e[0] == "line":
                        _, x1, y1, x2, y2, col, lw_ = e
                        t = max(lw_ * K, 1.0)
                        if abs(y1 - y2) < 0.01:
                            body.append('<div style="left:%.2fpx;top:%.2fpx;width:%.2fpx;height:%.2fpx;background:%s"></div>'
                                        % (min(x1, x2) * K, y1 * K - t / 2, abs(x2 - x1) * K, t, col))
                        else:
                            body.append('<div style="left:%.2fpx;top:%.2fpx;width:%.2fpx;height:%.2fpx;background:%s"></div>'
                                        % (x1 * K - t / 2, min(y1, y2) * K, t, abs(y2 - y1) * K, col))
                    elif e[0] == "image":
                        im = imgs.get(e[5])
                        if im is None:
                            raise SystemExit("could not extract image %s on page %d" % (e[5], i + 1))
                        fname = add_image(_to_jpeg_bytes(im.data), "img%03d_%s" % (i + 1, re.sub(r"\W", "", e[5])[-8:]))
                        alt = ("Cover: " + title) if i == 0 else "Illustration, %s" % label
                        body.append('<img src="../images/%s" alt="%s" style="left:%.2fpx;top:%.2fpx;width:%.2fpx;height:%.2fpx"/>'
                                    % (fname, esc(alt), e[1] * K, e[2] * K, e[3] * K, e[4] * K))
                        rep.images += 1
                    elif e[0] == "text":
                        body.append(_html_text(e, K, used)); rep.text_lines += 1
            label = next((t for p2, t, _ in reversed(toc) if p2 <= i), "Page %d" % (i + 1))
            page_xhtml.append(
                '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n'
                '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="%s" xml:lang="%s">'
                '<head><meta charset="utf-8"/><title>%s</title><meta name="viewport" content="width=%d, height=%d"/>'
                '<link rel="stylesheet" type="text/css" href="../styles/book.css"/></head>'
                '<body style="width:%dpx;height:%dpx"><div class="pg" style="width:%dpx;height:%dpx">%s</div></body></html>'
                % (opts.language, opts.language, esc(label), W, H, W, H, W, H, "".join(body)))

        css, font_files, notes = _css(used)
        rep.font_notes = notes
        rep.warnings.extend(sorted(notes))
        files["OEBPS/styles/book.css"] = css.encode("utf-8")
        manifest.append('<item id="css" href="styles/book.css" media-type="text/css"/>')
        for f in font_files:
            files["OEBPS/fonts/" + f.name] = f.read_bytes()
            manifest.append('<item id="font-%s" href="fonts/%s" media-type="font/ttf"/>' % (f.stem.lower(), f.name))

        # 2. cover image
        cover_idx = max(0, min(n - 1, opts.cover_page - 1))
        cover_name = None
        full = [e for e in (elems[cover_idx] or []) if e[0] == "image" and e[3] * e[4] >= 0.9 * PW * PH]
        if full:
            im = _page_images(reader.pages[cover_idx]).get(full[0][5])
            if im is not None:
                cover_name = add_image(_to_jpeg_bytes(im.data), "cover")
        if cover_name is None:
            try:
                cover_name = add_image(_run_pdftoppm(pdf_path, cover_idx + 1, opts.raster_dpi, tmp), "cover")
            except Exception as exc:
                rep.warnings.append("no cover image (%s); KDP needs a separate cover upload anyway" % exc)
        for fname in sorted(set(img_by_hash.values())):
            props = ' properties="cover-image"' if fname == cover_name else ""
            manifest.append('<item id="im-%s" href="images/%s" media-type="image/jpeg"%s/>' % (fname[:-4], fname, props))
        cover_id = "im-" + cover_name[:-4] if cover_name else None

        for i, x in enumerate(page_xhtml):
            files["OEBPS/text/page%03d.xhtml" % (i + 1)] = x.encode("utf-8")
            manifest.append('<item id="p%03d" href="text/page%03d.xhtml" media-type="application/xhtml+xml"/>' % (i + 1, i + 1))
            spine.append('<itemref idref="p%03d"/>' % (i + 1))

        # 3. navigation
        li, open_ol = [], False
        for k, (pi, label, lvl) in enumerate(toc):
            a = '<a href="text/page%03d.xhtml">%s</a>' % (pi + 1, esc(label))
            if lvl == 1:
                if open_ol:
                    li.append("</ol></li>"); open_ol = False
                nxt = toc[k + 1] if k + 1 < len(toc) else None
                if nxt and nxt[2] == 2:
                    li.append("<li>" + a + "<ol>"); open_ol = True
                else:
                    li.append("<li>%s</li>" % a)
            else:
                li.append("<li>%s</li>" % a)
        if open_ol:
            li.append("</ol></li>")
        body_pg = min(n, 2)
        files["OEBPS/nav.xhtml"] = (
            '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:epub="http://www.idpf.org/2007/ops" lang="%s" xml:lang="%s"><head><meta charset="utf-8"/><title>Contents</title>'
            '<meta name="viewport" content="width=%d, height=%d"/></head><body><nav epub:type="toc" id="toc"><h1>Contents</h1><ol>%s</ol></nav>'
            '<nav epub:type="landmarks" hidden="hidden"><ol><li><a epub:type="cover" href="text/page%03d.xhtml">Cover</a></li>'
            '<li><a epub:type="bodymatter" href="text/page%03d.xhtml">Start of book</a></li></ol></nav></body></html>'
            % (opts.language, opts.language, W, H, "".join(li), cover_idx + 1, body_pg)).encode("utf-8")
        manifest.append('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>')
        pts = "".join('<navPoint id="n%d" playOrder="%d"><navLabel><text>%s</text></navLabel><content src="text/page%03d.xhtml"/></navPoint>'
                      % (k + 1, k + 1, esc(l), p + 1) for k, (p, l, _) in enumerate(toc))
        files["OEBPS/toc.ncx"] = (
            '<?xml version="1.0" encoding="UTF-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head>'
            '<meta name="dtb:uid" content="%s"/><meta name="dtb:depth" content="2"/><meta name="dtb:totalPageCount" content="0"/>'
            '<meta name="dtb:maxPageNumber" content="0"/></head><docTitle><text>%s</text></docTitle><navMap>%s</navMap></ncx>'
            % (esc(uid), esc(title), pts)).encode("utf-8")
        manifest.append('<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')

        # 4. package document
        meta = ['<dc:identifier id="bookid">%s</dc:identifier>' % esc(uid), "<dc:title>%s</dc:title>" % esc(title),
                "<dc:creator>%s</dc:creator>" % esc(author), "<dc:language>%s</dc:language>" % esc(opts.language)]
        if opts.publisher:
            meta.append("<dc:publisher>%s</dc:publisher>" % esc(opts.publisher))
        if opts.description:
            meta.append("<dc:description>%s</dc:description>" % esc(opts.description))
        meta += ["<dc:subject>%s</dc:subject>" % esc(s) for s in opts.subjects]
        meta += ['<meta property="dcterms:modified">%s</meta>' % modified,
                 '<meta property="rendition:layout">pre-paginated</meta>',
                 '<meta property="rendition:orientation">portrait</meta>',
                 '<meta property="rendition:spread">none</meta>',
                 '<meta property="schema:accessMode">textual</meta><meta property="schema:accessMode">visual</meta>',
                 '<meta property="schema:accessibilityFeature">tableOfContents</meta>',
                 '<meta property="schema:accessibilityHazard">none</meta>',
                 '<meta property="schema:accessibilitySummary">Fixed-layout book with real, selectable text and described images.</meta>',
                 '<meta name="fixed-layout" content="true"/><meta name="original-resolution" content="%dx%d"/>' % (W, H),
                 '<meta name="orientation-lock" content="portrait"/><meta name="primary-writing-mode" content="horizontal-lr"/>']
        if cover_id:
            meta.append('<meta name="cover" content="%s"/>' % cover_id)
        files["OEBPS/content.opf"] = (
            '<?xml version="1.0" encoding="UTF-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" '
            'prefix="rendition: http://www.idpf.org/vocab/rendition/# schema: http://schema.org/">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">%s</metadata><manifest>%s</manifest><spine toc="ncx">%s</spine>'
            '<guide><reference type="cover" title="Cover" href="text/page%03d.xhtml"/><reference type="toc" title="Contents" href="nav.xhtml"/></guide>'
            '</package>' % ("".join(meta), "".join(manifest), "".join(spine), cover_idx + 1)).encode("utf-8")
        files["META-INF/container.xml"] = (
            b'<?xml version="1.0" encoding="UTF-8"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            b'<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')

        out_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(str(out_path), "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
            order = ["META-INF/container.xml", "OEBPS/content.opf", "OEBPS/nav.xhtml", "OEBPS/toc.ncx", "OEBPS/styles/book.css"]
            for k in order + sorted(k for k in files if k not in order):
                z.writestr(k, files[k])
    finally:
        shutil.rmtree(str(tmp), ignore_errors=True)

    rep.size_bytes = out_path.stat().st_size
    if opts.validate:
        rep.problems = validate_epub(out_path)
        rep.opts_validated = True
    return rep


# --------------------------------------------------------------------------- validation

def validate_epub(path):
    """Cheap structural checks (NOT a replacement for epubcheck / Kindle Previewer)."""
    problems = []
    z = zipfile.ZipFile(str(path))
    names = set(z.namelist())
    if z.namelist()[0] != "mimetype" or z.getinfo("mimetype").compress_type != zipfile.ZIP_STORED:
        problems.append("mimetype must be the first, uncompressed entry")
    for nme in names:
        if nme.endswith((".xhtml", ".opf", ".ncx", ".xml")):
            try:
                minidom.parseString(z.read(nme))
            except Exception as exc:
                problems.append("%s is not well-formed XML: %s" % (nme, exc))
    try:
        opf = minidom.parseString(z.read("OEBPS/content.opf"))
    except Exception:
        return problems + ["content.opf missing or unreadable"]
    ids = [i.getAttribute("id") for i in opf.getElementsByTagName("item")]
    if len(ids) != len(set(ids)):
        problems.append("duplicate manifest ids")
    for i in opf.getElementsByTagName("item"):
        if "OEBPS/" + i.getAttribute("href") not in names:
            problems.append("manifest item missing: " + i.getAttribute("href"))
    for r in opf.getElementsByTagName("itemref"):
        if r.getAttribute("idref") not in ids:
            problems.append("spine references unknown id " + r.getAttribute("idref"))
    for nme in names:
        if nme.endswith(".xhtml"):
            t = z.read(nme).decode("utf-8")
            if "<svg" in t:
                problems.append(nme + ": contains inline SVG (images may not show in Kindle)")
            for ref in re.findall(r'src="\.\./(images/[^"]+)"', t):
                if "OEBPS/" + ref not in names:
                    problems.append("%s references missing %s" % (nme, ref))
            for ref in re.findall(r'href="(text/[^"#]+)"', t):
                if "OEBPS/" + ref not in names:
                    problems.append("%s links to missing %s" % (nme, ref))
    return problems
