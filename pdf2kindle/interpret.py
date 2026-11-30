"""Tiny PDF content-stream interpreter.

Turns one PDF page into a list of simple drawing elements (text lines, filled /
stroked rectangles, horizontal & vertical rules, images) that can be re-emitted
as absolutely positioned HTML.

It deliberately supports only the *simple* subset that programmatic generators
(ReportLab, FPDF, wkhtmltopdf-free Word/LibreOffice exports of plain pages, ...)
emit. Anything else raises :class:`Unsupported`; the caller then rasterises
that page instead of producing a wrong layout.

Coordinates returned are in PDF points with the origin at the TOP-left.
"""
import math
import re
from collections import namedtuple

from pypdf.generic import ContentStream


class Unsupported(Exception):
    """The page uses a feature we cannot reproduce faithfully."""


FontInfo = namedtuple("FontInfo", "family bold italic encoding dingbats")

# element tuples
#   ("rect",  x, y, w, h, fill_hex|None, stroke_hex|None, stroke_w)
#   ("line",  x1, y1, x2, y2, hex, width)
#   ("image", x, y, w, h, xobject_name)
#   ("text",  x, y, runs)   runs = [(FontInfo, size_pt, hex, text, word_spacing_pt)]

ZAPF = {"l": "●", "n": "■", "m": "❍", "u": "◆", "4": "✔", "8": "✘",
        "H": "★", "s": "▲", "t": "▼", "q": "❑", "'": "✁"}
# PDF spec: unused WinAnsi codes draw a bullet (ReportLab uses 0x7F for list bullets)
BULLET_CODES = {0x7F, 0x81, 0x8D, 0x8F, 0x90, 0x9D}

_NOOP = {"J", "j", "n", "BT", "ET", "M", "ri", "i"}


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v * 255)))) for v in rgb)


def _mul(m, n):
    """Row-vector convention: apply m first, then n."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D,
            e * A + f * C + E, e * B + f * D + F)


def _raw(s):
    ob = getattr(s, "original_bytes", None)
    return bytes(ob) if ob is not None else str(s).encode("latin1", "replace")


def classify_font(fdict):
    """Map a PDF font dictionary to a FontInfo or raise Unsupported."""
    sub = str(fdict.get("/Subtype", ""))
    base = str(fdict.get("/BaseFont", "")).lstrip("/")
    base = re.sub(r"^[A-Z]{6}\+", "", base)  # subset prefix
    desc = fdict.get("/FontDescriptor")
    if desc is not None:
        d = desc.get_object()
        if any(k in d for k in ("/FontFile", "/FontFile2", "/FontFile3")):
            raise Unsupported("embedded font %s (unknown encoding/glyph widths)" % base)
    if sub not in ("/Type1", "/TrueType"):
        raise Unsupported("font type %s (%s)" % (sub, base))
    enc = fdict.get("/Encoding")
    encname = "cp1252"
    if enc is not None:
        e = enc.get_object()
        if hasattr(e, "get"):
            if "/Differences" in e:
                raise Unsupported("custom /Differences encoding in %s" % base)
            e = e.get("/BaseEncoding", "/WinAnsiEncoding")
        e = str(e)
        if e == "/MacRomanEncoding":
            encname = "mac_roman"
        elif e not in ("/WinAnsiEncoding", "/StandardEncoding"):
            raise Unsupported("encoding %s in %s" % (e, base))
    low = base.lower()
    bold = "bold" in low
    italic = "oblique" in low or "italic" in low
    if "zapfdingbats" in low:
        return FontInfo("sans", False, False, "dingbats", True)
    if low.startswith(("helvetica", "arial")):
        fam = "sans"
    elif low.startswith(("times", "timesnewroman")):
        fam = "serif"
    elif low.startswith(("courier",)):
        fam = "mono"
    else:
        raise Unsupported("font %s is not a standard Helvetica/Times/Courier face" % base)
    return FontInfo(fam, bold, italic, encname, False)


def _decode(raw, font):
    if font.dingbats:
        return "".join(ZAPF.get(chr(b), "•") for b in raw)
    if font.encoding == "mac_roman":
        return raw.decode("mac_roman", "replace")
    return "".join("•" if b in BULLET_CODES else bytes([b]).decode("cp1252") for b in raw)


def interpret_page(reader, page, page_h):
    res = page["/Resources"] if "/Resources" in page else {}
    fonts, bad_fonts = {}, {}
    for k, v in (res.get("/Font") or {}).items():
        try:
            fonts[str(k)] = classify_font(v.get_object())
        except Unsupported as exc:
            bad_fonts[str(k)] = str(exc)
    xobjs = res.get("/XObject") or {}

    out = []
    ctm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    stack = []
    fill = stroke = (0.0, 0.0, 0.0)
    lw = 1.0
    path = []
    tm = tlm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    lead = tw = 0.0
    font = None
    fsize = 12.0
    cur = None

    def flush():
        nonlocal cur
        if cur and cur["runs"]:
            out.append(("text", cur["x"], cur["y"], cur["runs"]))
        cur = None

    def start_line():
        nonlocal cur
        flush()
        m = _mul(tm, ctm)
        if abs(m[1]) > 1e-6 or abs(m[2]) > 1e-6 or m[0] <= 0 or m[3] <= 0:
            raise Unsupported("rotated / mirrored text")
        cur = {"x": m[4], "y": page_h - m[5], "runs": [], "scale": m[0]}

    def pt(x, y):
        return (ctm[0] * x + ctm[2] * y + ctm[4], page_h - (ctm[1] * x + ctm[3] * y + ctm[5]))

    def uniform():
        if abs(ctm[1]) > 1e-6 or abs(ctm[2]) > 1e-6 or ctm[0] <= 0 or ctm[3] <= 0:
            raise Unsupported("rotated / mirrored graphics")

    def show(raw):
        nonlocal cur
        if font is None:
            raise Unsupported("text drawn before a font was selected")
        if cur is None:
            start_line()
        size = fsize * cur["scale"]
        cur["runs"].append((font, size, _hex(fill), _decode(raw, font), tw * cur["scale"]))

    def paint(do_fill, do_stroke):
        nonlocal path
        for seg in path:
            if seg[0] != "re":
                if do_fill:
                    raise Unsupported("filled non-rectangular path")
        if path and path[0][0] == "re":
            uniform()
            _, x, y, w, h = path[0]
            (x1, y1), (x2, y2) = pt(x, y), pt(x + w, y + h)
            out.append(("rect", min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1),
                        _hex(fill) if do_fill else None, _hex(stroke) if do_stroke else None, lw * ctm[0]))
        elif do_stroke:
            uniform()
            for a, b in zip(path, path[1:]):
                if a[0] in ("m", "l") and b[0] == "l":
                    (x1, y1), (x2, y2) = pt(a[1], a[2]), pt(b[1], b[2])
                    if abs(x1 - x2) > 0.01 and abs(y1 - y2) > 0.01:
                        raise Unsupported("diagonal line")
                    out.append(("line", x1, y1, x2, y2, _hex(stroke), lw * ctm[0]))
        path = []

    cs = ContentStream(page.get_contents(), reader)
    for ops, op in cs.operations:
        op = op.decode() if isinstance(op, bytes) else op
        if op == "q":
            stack.append((ctm, fill, stroke, lw))
        elif op == "Q":
            if not stack:
                raise Unsupported("unbalanced Q")
            ctm, fill, stroke, lw = stack.pop()
        elif op == "cm":
            ctm = _mul(tuple(float(v) for v in ops), ctm)
        elif op == "rg":
            fill = tuple(float(v) for v in ops)
        elif op == "RG":
            stroke = tuple(float(v) for v in ops)
        elif op == "g":
            fill = (float(ops[0]),) * 3
        elif op == "G":
            stroke = (float(ops[0]),) * 3
        elif op in ("k", "K"):
            c, m_, y, k = (float(v) for v in ops)
            rgb = ((1 - c) * (1 - k), (1 - m_) * (1 - k), (1 - y) * (1 - k))
            if op == "k":
                fill = rgb
            else:
                stroke = rgb
        elif op == "w":
            lw = float(ops[0])
        elif op in ("BT",):
            flush(); tm = tlm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        elif op == "ET":
            flush()
        elif op == "n":
            path = []
        elif op in _NOOP:
            pass
        elif op == "m":
            path = [("m", float(ops[0]), float(ops[1]))]
        elif op == "l":
            path.append(("l", float(ops[0]), float(ops[1])))
        elif op == "re":
            path = [("re",) + tuple(float(v) for v in ops)]
        elif op == "S":
            paint(False, True)
        elif op in ("f", "F", "f*"):
            paint(True, False)
        elif op in ("B", "B*"):
            paint(True, True)
        elif op == "Do":
            name = str(ops[0])
            xo = xobjs.get(name)
            if xo is None or str(xo.get_object().get("/Subtype")) != "/Image":
                raise Unsupported("form XObject %s" % name)
            o = xo.get_object()
            if "/SMask" in o or "/Mask" in o or o.get("/ImageMask"):
                raise Unsupported("image %s uses transparency masks" % name)
            uniform()
            (x1, y1), (x2, y2) = pt(0, 0), pt(1, 1)
            out.append(("image", min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1), name.lstrip("/")))
        elif op == "Tf":
            key = str(ops[0])
            if key in bad_fonts:
                raise Unsupported(bad_fonts[key])
            if key not in fonts:
                raise Unsupported("unknown font resource " + key)
            font, fsize = fonts[key], float(ops[1])
        elif op == "TL":
            lead = float(ops[0])
        elif op == "Tw":
            tw = float(ops[0])
        elif op == "Tc":
            if abs(float(ops[0])) > 1e-6:
                raise Unsupported("character spacing (Tc)")
        elif op == "Tz":
            if abs(float(ops[0]) - 100) > 1e-6:
                raise Unsupported("horizontal scaling (Tz)")
        elif op in ("Ts", "Tr"):
            if abs(float(ops[0])) > 1e-6:
                raise Unsupported("text rise / render mode (%s) - often invisible OCR text" % op)
        elif op == "Tm":
            tm = tlm = tuple(float(v) for v in ops)
            start_line()
        elif op == "Td":
            tlm = _mul((1, 0, 0, 1, float(ops[0]), float(ops[1])), tlm); tm = tlm
            start_line()
        elif op == "T*":
            tlm = _mul((1, 0, 0, 1, 0, -lead), tlm); tm = tlm
            start_line()
        elif op == "Tj":
            show(_raw(ops[0]))
        elif op == "TJ":
            show(b"".join(_raw(x) for x in ops[0] if not isinstance(x, (int, float)) and not hasattr(x, "as_numeric")
                          and type(x).__name__ in ("TextStringObject", "ByteStringObject")))
        else:
            raise Unsupported("operator %s" % op)
    flush()
    return out
