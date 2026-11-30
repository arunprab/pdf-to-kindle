"""Generate examples/sample.pdf (a small 6x9 in activity-book sample) with ReportLab + Pillow.

    pip3 install -r requirements-dev.txt
    python3 examples/make_sample.py
    python3 -m pdf2kindle examples/sample.pdf examples/sample.epub
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

HERE = Path(__file__).resolve().parent
FONT = HERE.parent / "pdf2kindle" / "fonts" / "LiberationSans-Bold.ttf"
W, H = 432, 648  # 6 x 9 in, in points
NAVY, ORANGE, TEXT = (0.11, 0.23, 0.42), (0.90, 0.49, 0.13), (0.13, 0.13, 0.13)


def gradient(size, top, bottom):
    im = Image.new("RGB", size)
    d = ImageDraw.Draw(im)
    for y in range(size[1]):
        t = y / size[1]
        d.line([(0, y), (size[0], y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return im


def cover_image():
    im = gradient((1800, 2700), (12, 32, 84), (24, 120, 160))
    d = ImageDraw.Draw(im)
    for r, a in ((520, 40), (380, 70), (240, 110)):
        d.ellipse((900 - r, 1900 - r, 900 + r, 1900 + r), outline=(255, 255, 255), width=6)
    big, small = ImageFont.truetype(str(FONT), 190), ImageFont.truetype(str(FONT), 96)
    for text, font, y in (("Sample", big, 520), ("Activity Book", big, 740), ("A pdf-to-kindle demo", small, 1050)):
        w = d.textlength(text, font=font)
        d.text(((1800 - w) / 2, y), text, font=font, fill=(255, 255, 255))
    return im


def wave_image():
    im = gradient((1050, 350), (30, 90, 160), (10, 40, 100))
    d = ImageDraw.Draw(im)
    for k, y0 in enumerate((120, 190, 260)):
        pts = [(x, y0 + 22 * math.sin(x / 55.0 + k)) for x in range(0, 1051, 6)]
        d.line(pts, fill=(200 + 18 * k, 230, 255), width=7)
    return im


def para(c, x, y, lines, font="Helvetica", size=11, lead=14, color=TEXT):
    c.setFillColorRGB(*color); c.setFont(font, size)
    for ln in lines:
        c.drawString(x, y, ln); y -= lead
    return y


def box(c, y_top, h, fill, title, lines):
    c.setFillColorRGB(*fill); c.rect(36, y_top - h, 360, h, fill=1, stroke=0)
    c.setStrokeColorRGB(0.85, 0.85, 0.85); c.setLineWidth(0.5); c.rect(36, y_top - h, 360, h, fill=0, stroke=1)
    c.setFillColorRGB(*TEXT); c.setFont("Helvetica-Bold", 11); c.drawString(48, y_top - 20, title)
    para(c, 48, y_top - 36, lines)


def build(path):
    c = canvas.Canvas(str(path), pagesize=(W, H))
    c.setTitle("Sample Activity Book"); c.setAuthor("Sample Author")
    # page 1: full-page cover image
    c.drawImage(ImageReader(cover_image()), 0, 0, W, H); c.showPage()
    # page 2: heading, intro, illustration, tinted boxes, bullets
    c.setFillColorRGB(*ORANGE); c.setFont("Helvetica-Bold", 11); c.drawString(42, 586, "SAMPLE CHAPTER 1")
    c.setFillColorRGB(*NAVY); c.setFont("Helvetica-Bold", 20); c.drawString(42, 558, "Why is the sea blue?")
    para(c, 42, 530, ["Water looks clear in a glass. So why does a whole ocean", "turn blue? Let us look closely and find out."],
         font="Helvetica-Oblique", size=12, lead=16, color=(0.33, 0.33, 0.33))
    c.drawImage(ImageReader(wave_image()), 36, 374, 360, 120)
    box(c, 362, 76, (0.91, 0.94, 0.996), "Look closely", [
        "Fill a clear glass with water and hold it up to the light.",
        "Now look at a pool or the sea. Which one looks bluer?"])
    c.setFillColorRGB(*NAVY); c.setFont("Helvetica-Bold", 12); c.drawString(42, 262, "Make a guess — tick one")
    y = 244
    for t in ("The sea reflects the blue sky", "Blue light is scattered more than red", "Fish make the water blue"):
        c.setFillColorRGB(*TEXT); c.setFont("Helvetica", 11); c.drawString(56, y, "•   " + t); y -= 16
    box(c, 184, 120, (0.88, 0.95, 0.945), "TRY IT", [
        "You need: a clear bowl, water and a torch.",
        "1.  Fill the bowl with water and put it on a table.",
        "2.  Shine the torch through the side in a dark room.",
        "3.  Look at the beam from the front, then from the end.",
        "4.  Notice how the colour changes with distance!"])
    c.setStrokeColorRGB(0.8, 0.8, 0.8); c.line(36, 40, 396, 40)
    c.setFillColorRGB(0.33, 0.33, 0.33); c.setFont("Helvetica", 9); c.drawString(36, 30, "Sample Book"); c.drawString(390, 30, "2")
    c.showPage()
    # page 3: second chapter, bordered drawing box and writing lines
    c.setFillColorRGB(*ORANGE); c.setFont("Helvetica-Bold", 11); c.drawString(42, 586, "SAMPLE CHAPTER 2")
    c.setFillColorRGB(*NAVY); c.setFont("Helvetica-Bold", 20); c.drawString(42, 558, "Draw your own wave")
    c.setStrokeColorRGB(0.3, 0.3, 0.3); c.setLineWidth(1.5); c.rect(42, 300, 348, 220, fill=0, stroke=1)
    c.setFillColorRGB(0.5, 0.5, 0.5); c.setFont("Helvetica-Oblique", 10); c.drawString(52, 506, "Draw here")
    c.setFillColorRGB(*NAVY); c.setFont("Helvetica-Bold", 12); c.drawString(42, 270, "What I noticed:")
    c.setStrokeColorRGB(0.75, 0.75, 0.75); c.setLineWidth(0.7)
    for k in range(5):
        c.line(42, 240 - k * 30, 390, 240 - k * 30)
    c.setStrokeColorRGB(0.8, 0.8, 0.8); c.line(36, 40, 396, 40)
    c.setFillColorRGB(0.33, 0.33, 0.33); c.setFont("Helvetica", 9); c.drawString(36, 30, "Sample Book"); c.drawString(390, 30, "3")
    c.showPage()
    c.save()


if __name__ == "__main__":
    out = HERE / "sample.pdf"
    build(out)
    print("wrote", out)
