---
description: Convert a PDF to a Kindle/KDP fixed-layout EPUB 3
argument-hint: <input.pdf> [output.epub] [--language en] [--title "..."] [--author "..."]
allowed-tools: Bash(python3:*), Bash(pip3:*), Bash(ls:*), Read
---

Convert a PDF to a Kindle-ready fixed-layout EPUB using the `pdf-to-kindle` skill's workflow.

Arguments: $ARGUMENTS

1. If no PDF path was given, ask for it. If an output EPUB already exists, do not overwrite it without confirming.
2. Check deps (`python3 -c "import pypdf, PIL"`; install from `${CLAUDE_PLUGIN_ROOT}/requirements.txt` if missing).
3. Run `PYTHONPATH="${CLAUDE_PLUGIN_ROOT}" python3 -m pdf2kindle $ARGUMENTS`.
4. Summarise the output in a few lines (pages, rasterised pages and why, images, TOC, size, validation, warnings) and remind the user to check it in Kindle Previewer before uploading to KDP.
