"""Smoke tests. Needs reportlab + Pillow (dev deps); raster test needs poppler's pdftoppm."""
import io
import re
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

try:
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    from PIL import Image
    HAVE = True
except ImportError:  # pragma: no cover
    HAVE = False

from pdf2kindle.epub import Options, convert, validate_epub


def make_pdf(path, curve_page=True):
    W, H = 432, 648  # 6x9 in
    c = canvas.Canvas(str(path), pagesize=(W, H))
    c.setTitle("Sample Book"); c.setAuthor("Test Author")
    img = Image.new("RGB", (600, 900), (30, 60, 120))
    c.drawImage(ImageReader(img), 0, 0, W, H)                      # p1: full-page cover image
    c.showPage()
    c.setFont("Helvetica-Bold", 24); c.drawString(40, 590, "CHAPTER ONE")   # p2: heading + mixed fonts
    c.setFont("Helvetica", 11); c.drawString(40, 560, "Helvetica body text with an em dash — and a bullet.")
    c.setFont("Times-Roman", 11); c.drawString(40, 540, "Times body text")
    c.setFont("Courier", 10); c.drawString(40, 520, "Courier code line")
    c.setFillColorRGB(0.9, 0.95, 1); c.rect(40, 400, 300, 80, fill=1, stroke=0)
    c.setStrokeColorRGB(0.3, 0.3, 0.3); c.line(40, 380, 340, 380); c.rect(40, 300, 100, 50, fill=0, stroke=1)
    c.drawImage(ImageReader(Image.new("RGB", (300, 100), (200, 80, 40))), 40, 200, 300, 100)
    c.showPage()
    if curve_page:                                                   # p3: bezier curve => unsupported => raster
        c.setFont("Helvetica", 11); c.drawString(40, 590, "Page with a curve")
        p = c.beginPath(); p.moveTo(50, 300); p.curveTo(100, 400, 200, 400, 250, 300); c.drawPath(p, stroke=1, fill=0)
        c.showPage()
    c.setFont("Helvetica-Bold", 24); c.drawString(40, 590, "CHAPTER TWO")
    c.setFont("Helvetica", 11); c.drawString(40, 560, "More body text here.")
    c.showPage()
    c.save()


@unittest.skipUnless(HAVE, "reportlab/Pillow not installed")
class ConvertTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(str(self.d), ignore_errors=True)

    def test_text_pages(self):
        pdf, out = self.d / "a.pdf", self.d / "a.epub"
        make_pdf(pdf, curve_page=False)
        rep = convert(pdf, out, Options(language="en-GB", subjects=["Testing"]))
        self.assertEqual(rep.problems, [])
        self.assertEqual(rep.raster_pages, [])
        self.assertEqual(rep.viewport, (600, 900))
        self.assertEqual(rep.images, 2)
        z = zipfile.ZipFile(str(out))
        p2 = z.read("OEBPS/text/page002.xhtml").decode()
        self.assertIn("Helvetica body text with an em dash — and a bullet.", p2)
        self.assertIn("Courier code line", p2)
        self.assertNotIn("<svg", p2)
        self.assertIn('<img src="../images/', p2)
        opf = z.read("OEBPS/content.opf").decode()
        self.assertIn("pre-paginated", opf)
        self.assertIn('properties="cover-image"', opf)
        self.assertIn("<dc:title>Sample Book</dc:title>", opf)
        self.assertIn("<dc:creator>Test Author</dc:creator>", opf)
        nav = z.read("OEBPS/nav.xhtml").decode()
        self.assertIn("Chapter One", nav); self.assertIn("Chapter Two", nav)
        # Liberation Sans embedded, Times/Courier flagged as not embedded
        self.assertIn("fonts/LiberationSans-Regular.ttf", z.namelist().__str__())
        self.assertTrue(any("not embedded" in w for w in rep.warnings))

    @unittest.skipUnless(shutil.which("pdftoppm"), "pdftoppm not installed")
    def test_unsupported_page_is_rasterised(self):
        pdf, out = self.d / "b.pdf", self.d / "b.epub"
        make_pdf(pdf)
        rep = convert(pdf, out, Options())
        self.assertEqual([n for n, _ in rep.raster_pages], [3])
        self.assertEqual(rep.problems, [])
        z = zipfile.ZipFile(str(out))
        p3 = z.read("OEBPS/text/page003.xhtml").decode()
        self.assertIn('<img src="../images/page003.jpg"', p3)
        self.assertNotIn("<div class=\"t", p3)

    def test_text_mode_fails_on_unsupported(self):
        pdf = self.d / "c.pdf"
        make_pdf(pdf)
        with self.assertRaises(SystemExit):
            convert(pdf, self.d / "c.epub", Options(mode="text"))

    def test_validator_catches_svg(self):
        pdf, out = self.d / "d.pdf", self.d / "d.epub"
        make_pdf(pdf, curve_page=False)
        convert(pdf, out, Options())
        bad = self.d / "bad.epub"
        with zipfile.ZipFile(str(out)) as zin, zipfile.ZipFile(str(bad), "w") as zout:
            for it in zin.infolist():
                data = zin.read(it.filename)
                if it.filename.endswith("page002.xhtml"):
                    data = data.replace(b"</body>", b"<svg xmlns='http://www.w3.org/2000/svg'/></body>")
                zout.writestr(it, data)
        self.assertTrue(any("inline SVG" in p for p in validate_epub(bad)))


if __name__ == "__main__":
    unittest.main()
