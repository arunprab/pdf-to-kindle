# pdf-to-kindle

*By Arunkumar*

Convert a **PDF into a Kindle / KDP-friendly fixed-layout EPUB 3** – keeping the page design, with real
selectable text, real images, embedded fonts, a table of contents and a cover.

It ships three ways to use it, all backed by the same Python package:

| Form | What it is | Use when |
|------|------------|----------|
| **CLI** `pdf2kindle` | `python3 -m pdf2kindle in.pdf out.epub` | scripting, CI, no Claude involved |
| **Claude Code skill** `pdf-to-kindle` | `skills/pdf-to-kindle/SKILL.md` | you ask Claude "turn this PDF into a Kindle EPUB" |
| **Slash command** `/pdf-to-kindle` | `commands/pdf-to-kindle.md` | you want an explicit, argument-driven command |

The skill and command are bundled as one Claude Code **plugin** (`.claude-plugin/`).

> Built for programmatically generated page-designed books (children's books, workbooks, puzzle and activity
> books, cookbooks – e.g. ReportLab/FPDF output) and first proven on a 110-page 6×9 in children's book that
> opens correctly in Kindle Previewer. It is **not** a general "any PDF → reflowable ebook" converter – see
> [What it can and cannot do](#what-it-can-and-cannot-do).

---

## Quick start

```bash
cd pdf-to-kindle
pip3 install -r requirements.txt          # pypdf + Pillow
python3 -m pdf2kindle my-book.pdf         # -> my-book.epub next to the PDF
```

```bash
python3 -m pdf2kindle my-book.pdf out/my-book.epub \
    --language en-GB --title "My Book" --author "Jane Doe" --publisher "Acme Press" \
    --subject "Children's science" --cover-page 1
```

Typical output:

```
wrote my-book.epub
pages: 110  (text pages: 110, rasterised: 0)
viewport: 600x900 px   images: 54   text lines: 2624
table of contents: 57 entries (detected headings)
size: 6.3 MB
structural validation: ok
```

Optional: `pip3 install -e .` gives you a `pdf2kindle` command on your PATH.

**Then check the result in Kindle Previewer before uploading
to KDP** (and optionally run [`epubcheck`](https://www.w3.org/publishing/epubcheck/)). The built-in
validator only checks structure; it cannot tell you how Kindle will render the book.

### As a Claude Code plugin

```text
/plugin marketplace add /path/to/pdf-to-kindle
/plugin install pdf-to-kindle@pdf-to-kindle-local
```

or, for a one-off dev session: `claude --plugin-dir /path/to/pdf-to-kindle`.

Then either ask in plain language (*"convert ~/Downloads/book.pdf to a Kindle EPUB, language en-GB"*) or run:

```text
/pdf-to-kindle ~/Downloads/book.pdf ~/Downloads/book.epub --language en-GB --title "My Book"
```

---

## Options

| Option | Default | Meaning |
|--------|---------|---------|
| `pdf` / `output` | `<pdf>.epub` | input / output paths (refuses to overwrite the input) |
| `--title` `--author` `--publisher` `--description` `--subject` (repeatable) | from PDF info | OPF metadata |
| `--language` | `en` | BCP-47 code (`en-GB`, `es`, …) written to OPF + every page |
| `--identifier` | stable UUID from title+author | e.g. `urn:isbn:978…` |
| `--cover-page N` | `1` | PDF page used as the cover image. A full-page image is reused as-is, otherwise the page is rendered (needs poppler) |
| `--px-per-inch` | `100` | EPUB pixels per inch of PDF page. 6×9 in → 600×900, 8.5×11 in → 850×1100 |
| `--mode auto|text|raster` | `auto` | `auto`: text layout where possible, image fallback otherwise; `text`: fail on the first page that can't be rebuilt; `raster`: every page is an image |
| `--raster-dpi` | `200` | DPI of rasterised pages |
| `--toc auto|outline|headings|none` | `auto` | `auto` = PDF bookmarks, else detected headings |
| `--heading-ratio` | `1.5` | a line is a heading when its font size ≥ ratio × the body size |
| `--no-validate` | off | skip the structural check |

---

## How it works

1. **Read** each page's content stream with a small interpreter (`pdf2kindle/interpret.py`) and collect
   text lines, filled/stroked rectangles, horizontal/vertical rules and images, in page coordinates.
2. **Emit** one XHTML page per PDF page: a fixed-size `<div>` containing absolutely positioned elements –
   `<img>` for pictures, `<div>` for boxes/rules, one `<div>` per text line. Line baselines are placed
   exactly using the font's ascent, so text lands where it was in the PDF.
3. **Fonts**: the base-14 Helvetica/Arial family is rendered with the bundled, metric-compatible **Liberation
   Sans** (SIL OFL), embedded via `@font-face`, so line breaks survive on devices without Helvetica. Times and
   Courier map to Liberation Serif / Mono if you drop those TTFs into `pdf2kindle/fonts/`; otherwise a generic
   system font is used and the run prints a warning.
4. **Package** as EPUB 3 fixed layout (`rendition:layout = pre-paginated`, portrait, no spreads, Amazon
   `fixed-layout` / `original-resolution` metadata), with an EPUB 3 `nav.xhtml` *and* an NCX for older readers,
   cover-image property, language, identifier, alt text on images and basic accessibility metadata.
5. **Fall back** per page: when a page uses something the interpreter can't reproduce faithfully, that page is
   rendered to a JPEG with `pdftoppm` and used as a full-page image (its text is kept as a snippet in the
   image's `alt`). The run summary lists which pages were rasterised and why.
6. **Validate** structure (mimetype entry, XML well-formedness, manifest/spine/links/images, no inline SVG).

### Table of contents

`auto` uses the PDF's bookmarks (outline) if present. Otherwise headings are detected: the most common font size
is the body size, and any short line ≥ `--heading-ratio` × that size (one group per page, skipping the cover)
becomes an entry; the largest size is level 1, smaller heading sizes level 2. Use `--toc none` to skip, or
`--toc outline` / `--toc headings` to force a source. Review the TOC – it is a heuristic.

---

## What it can and cannot do

**Rebuilt as real text/images (the "text" path)** – Helvetica/Arial, Times, Courier and ZapfDingbats bullets in
WinAnsi/MacRoman encoding and **not embedded** in the PDF; solid-colour rectangles and borders; horizontal and
vertical rules; opaque images (JPEG, raw, Flate – converted to JPEG for Kindle); gray/RGB/CMYK fill colours;
uniformly scaled geometry; word spacing (justified text).

**Rasterised instead (per page, automatically)** – embedded or subset fonts (unknown glyph encoding), custom
`/Differences` encodings, curves and non-rectangular fills, diagonal lines, dashes, clipping, transparency /
soft masks, form XObjects, rotated or mirrored text, character spacing, invisible (OCR) text, and anything
else not listed above.

**Limits to be aware of**

- Output is **fixed layout**: great for children's/picture/activity books, wrong for novels. Readers can't resize
  the text. If you want reflowable output, use a different tool.
- Every page must share one size; pages with a different size are stretched and a warning is printed.
- Rasterised pages are images: no text selection, bigger files, and they need **poppler** (`pdftoppm`) installed
  (`brew install poppler` / `apt install poppler-utils`). Poppler needs fonts to render non-embedded PDF text.
- Text is positioned line by line, so it does not re-wrap if a device substitutes a wider font – embedded fonts
  matter (see Fonts above).
- Kindle devices differ; always preview on the device profiles you care about (Kindle Fire, Scribe, phone…).
- Not covered: hyperlinks, annotations, forms, audio/video, right-to-left or vertical text, multi-column
  reading order, page-spread (two-page) layouts.

---

## KDP checklist (verify against Amazon's current guidelines)

- Upload the EPUB through KDP and check the **Kindle Previewer** result (Amazon's own conversion engine).
- The **cover** is uploaded separately on KDP (JPEG/TIFF per KDP rules); `images/…` cover in the EPUB is only the
  in-book cover page.
- Keep the PDF page size equal to your intended Kindle layout (6×9 in is a common trim size); set `--px-per-inch`
  if you need a larger pixel canvas.
- Use `--language` for the book's real language and a real title/author/publisher.
- Fonts you do not own the right to embed should not be added to `pdf2kindle/fonts/`. Liberation fonts are OFL.

---

## Troubleshooting

| Symptom | Cause / fix |
|---------|-------------|
| **Images missing in Kindle Previewer** | The classic cause is images drawn as inline SVG `<image href=…>` – Kindle ignores them. This tool deliberately uses plain HTML `<img>`; the validator flags any `<svg>` it finds. If you still see it, re-run with the latest version and make sure Previewer isn't showing a cached copy of an old file. |
| Text looks wider/narrower than the PDF | A font was substituted. Check the run's "not embedded" warning; embed the matching TTF. |
| `pdftoppm (poppler) is required…` | A page needed rasterising (or the cover isn't a full-page image). Install poppler. |
| Many pages rasterised | The PDF uses embedded fonts / vector art. That is expected; check the list printed after the run. |
| TOC is wrong or noisy | Tune `--heading-ratio`, or `--toc none`; add PDF bookmarks to the source PDF for a perfect TOC. |
| `error: output would overwrite the input PDF` | Give an output path ending in `.epub`. |

---

## Project layout

```
pdf-to-kindle/
├── .claude-plugin/        plugin.json + marketplace.json (local install)
├── skills/pdf-to-kindle/  SKILL.md   – natural-language entry point
├── commands/              pdf-to-kindle.md – /pdf-to-kindle
├── pdf2kindle/
│   ├── interpret.py       PDF content stream -> drawing elements (raises Unsupported)
│   ├── epub.py            HTML pages, TOC, cover, packaging, rasterising, validation
│   ├── cli.py             argparse front-end
│   └── fonts/             Liberation Sans (OFL) + licence
├── tests/test_convert.py  generated-PDF smoke tests
├── requirements*.txt  pyproject.toml  LICENSE
```

### Tests

```bash
pip3 install -r requirements-dev.txt     # adds reportlab for generating test PDFs
python3 -m unittest discover -s tests -v
```

The raster-fallback test is skipped if `pdftoppm` is not installed.

### Extending

- Add a font family: put `Liberation<Family>-<Style>.ttf` in `pdf2kindle/fonts/` (names used in `FAMILIES`,
  `pdf2kindle/epub.py`).
- Support another PDF operator: handle it in `interpret_page`; anything unhandled raises `Unsupported` and is
  rasterised, so wrong output is never produced silently.

## License

MIT for the code, © 2026 Arunkumar. Bundled Liberation Sans fonts: SIL Open Font License 1.1
(`pdf2kindle/fonts/LICENSE_LIBERATION.txt`).
