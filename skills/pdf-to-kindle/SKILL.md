---
name: pdf-to-kindle
description: Convert a PDF into a Kindle/KDP-ready fixed-layout EPUB 3. Use when the user wants a PDF (children's book, workbook, puzzle book, cookbook, any page-designed book) turned into an EPUB or Kindle file, mentions KDP/Kindle Previewer EPUB, "fixed layout", or reports images/text missing from a Kindle preview of a converted PDF.
---

# PDF -> Kindle fixed-layout EPUB

Converts each PDF page into one positioned-HTML page (real selectable text, real `<img>` images,
embedded Liberation Sans, table of contents, cover image, accessibility metadata). Pages using
features the converter can't reproduce faithfully are rasterised to an image instead of being
laid out wrongly. Page size is taken from the PDF (100 px per inch, so 6x9 in -> 600x900).

## Steps

1. Get the PDF path from the user (ask only if it is missing). Default output is `<pdf name>.epub`
   next to the PDF - **do not overwrite an existing EPUB without telling the user**; if one exists,
   pick a new name (e.g. `-v2`) or ask.
2. Make sure deps exist: `python3 -c "import pypdf, PIL"`; if that fails run
   `pip3 install -r "${CLAUDE_PLUGIN_ROOT}/requirements.txt"`.
3. Run (add metadata flags when the user supplied them; ask about language only if the text is not English):

   ```bash
   PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m pdf2kindle "<in.pdf>" "<out.epub>" \
       --language en --title "..." --author "..." --publisher "..."
   ```
   Useful flags: `--mode auto|text|raster`, `--toc auto|outline|headings|none`,
   `--cover-page N`, `--px-per-inch`, `--raster-dpi`, `--subject`, `--identifier`. See `--help`.
4. Report the printed summary tersely: pages, text vs rasterised pages (and why), image count, TOC
   entries, size, validation result, any warnings (e.g. fonts not embedded).
5. Tell the user to open the EPUB in **Kindle Previewer** (and optionally run `epubcheck`) before
   uploading to KDP; this tool cannot run Kindle Previewer itself. Mention that the cover is a
   separate upload on KDP.

## Notes / pitfalls

- Never emit inline SVG `<image href=...>` pages - Kindle's converter drops those images. The tool
  uses plain HTML `<img>` on purpose; do not "improve" it back to SVG.
- Rasterised pages need `pdftoppm` (poppler). If it is missing, the run fails for those pages:
  install poppler or use PDFs that are text-reproducible.
- Embedded/subset/non-standard fonts, curves, clipping, transparency, rotated text or form XObjects
  trigger rasterisation of that page (text becomes an image; alt text keeps a snippet).
- For scanned/OCR PDFs, expect most pages to be rasterised; that is intended.
- If a user asks for reflowable (not fixed-layout) output, this tool is the wrong one - say so.
