import argparse
import sys
from pathlib import Path

from . import __version__
from .epub import Options, convert


def build_parser():
    p = argparse.ArgumentParser(
        prog="pdf2kindle",
        description="Convert a PDF into a fixed-layout EPUB 3 for Kindle Previewer / KDP. "
                    "Pages are rebuilt as positioned HTML (real text, real images); pages that "
                    "use features it cannot reproduce are rasterised instead.")
    p.add_argument("pdf", help="input PDF")
    p.add_argument("output", nargs="?", help="output .epub (default: next to the PDF)")
    g = p.add_argument_group("metadata (defaults come from the PDF)")
    g.add_argument("--title")
    g.add_argument("--author")
    g.add_argument("--publisher")
    g.add_argument("--language", default="en", help="BCP-47 code, e.g. en, en-GB, es (default: en)")
    g.add_argument("--description")
    g.add_argument("--subject", action="append", default=[], help="repeatable")
    g.add_argument("--identifier", help="e.g. urn:isbn:978... (default: stable UUID from title+author)")
    g = p.add_argument_group("layout")
    g.add_argument("--cover-page", type=int, default=1, help="PDF page used as the cover image (default 1)")
    g.add_argument("--px-per-inch", type=float, default=100.0,
                   help="EPUB pixels per inch of PDF page; 100 turns 6x9in into 600x900 (default 100)")
    g.add_argument("--mode", choices=["auto", "text", "raster"], default="auto",
                   help="auto: text where possible, raster otherwise (default); text: fail if a page cannot be "
                        "rebuilt; raster: every page becomes an image")
    g.add_argument("--raster-dpi", type=int, default=200, help="DPI for rasterised pages (default 200)")
    g = p.add_argument_group("table of contents")
    g.add_argument("--toc", choices=["auto", "outline", "headings", "none"], default="auto",
                   help="auto: PDF bookmarks, else detected headings (default)")
    g.add_argument("--heading-ratio", type=float, default=1.5,
                   help="a line is a heading if its font size >= ratio x body size (default 1.5)")
    p.add_argument("--no-validate", action="store_true", help="skip the built-in structural check")
    p.add_argument("--version", action="version", version="pdf2kindle " + __version__)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    pdf = Path(a.pdf).expanduser()
    if not pdf.is_file():
        sys.exit("error: %s not found" % pdf)
    out = Path(a.output).expanduser() if a.output else pdf.with_suffix(".epub")
    if out.resolve() == pdf.resolve():
        sys.exit("error: output would overwrite the input PDF")
    opts = Options(title=a.title, author=a.author, publisher=a.publisher, language=a.language,
                   description=a.description, subjects=a.subject, identifier=a.identifier,
                   cover_page=a.cover_page, px_per_inch=a.px_per_inch, raster_dpi=a.raster_dpi,
                   toc=a.toc, heading_ratio=a.heading_ratio, mode=a.mode, validate=not a.no_validate)
    rep = convert(pdf, out, opts)
    print("wrote %s" % out)
    print(rep.summary())
    if rep.problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
