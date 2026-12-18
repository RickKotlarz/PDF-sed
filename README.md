# PDF-sed

A stream editor for PDFs. PDF-sed searches for and replaces text inside a PDF
using the document's existing typeface, font size, color and position, so the
edited text blends in with the original. Nearby lines, borders, shading and
images are left untouched.

```zsh
python3 pdfsed.py report.pdf "ACME Corp" "Globex Inc"
```

## Why not just use sed?

Text inside a PDF is usually compressed, split into kerned fragments, and stored
as font-specific character codes rather than plain text. Running `sed` on the raw
file almost never matches, and when it does it often corrupts the file.
`pdfsed.py` uses [PyMuPDF](https://pymupdf.readthedocs.io/) to locate the text
on the page, remove only those characters, and draw the replacement in the same
spot with the same styling.

## Requirements

| Requirement | Version | Notes |
|---|---|---|
| Python | 3.9 or newer | From python.org (recommended), Apple's Command Line Tools, or Homebrew |
| PyMuPDF | 1.24.2 or newer | The only third-party library. Installs and imports as `pymupdf` |

Everything else the script uses (`re`, `sys`, `pathlib`) is part of the Python
standard library. PyMuPDF ships prebuilt wheels for macOS (Intel and Apple
Silicon), Linux and Windows, so no compiler or system packages are needed.

## Installation

### 1. Install Python

Check whether you already have a suitable version:

```zsh
python3 --version
```

If it prints 3.9 or newer, skip to step 2. Otherwise download the macOS
installer from [python.org/downloads](https://www.python.org/downloads/), run
it, then open a new terminal and confirm:

```zsh
python3 --version
```

For other ways to get Python, see
[Alternative Python installs](#alternative-python-installs) at the end.

### 2. Clone the repo

```zsh
git clone https://github.com/RickKotlarz/PDF-sed.git
cd PDF-sed
```

### 3. Install the required library

PyMuPDF is the only library to install. Using `python3 -m pip` makes sure it
goes to the same Python that will run the script. Keep the quotes around
`"pymupdf>=1.24.2"`, otherwise zsh treats `>` as a redirect.

**Simple install:**

```zsh
python3 -m pip install --upgrade pip
python3 -m pip install "pymupdf>=1.24.2"
```

**Virtual environment (optional):**

A virtual environment keeps this project's packages separate from everything
else on your Mac.

```zsh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install --upgrade pip
python3 -m pip install "pymupdf>=1.24.2"
```

Run `source .venv/bin/activate` again in each new terminal before using the
script, and `deactivate` when you're done.

### 4. Verify the install

```zsh
python3 -c "import pymupdf; print('PyMuPDF', pymupdf.VersionBind)"
python3 pdfsed.py
```

The first command prints the PyMuPDF version. The second prints the usage text.

### Linux / Windows

The same steps apply. On Windows, use `py` in place of `python3` and activate a
virtual environment with `.venv\Scripts\activate`.

## Usage

```text
pdfsed.py in.pdf "old" "new" [out.pdf]
```

- Output defaults to `<name>_edited.pdf` next to the input.
- The original file is never overwritten. If you pass the same path for input
  and output, the result is written to `<name>_edited.pdf` instead.
- Matching is literal and case-sensitive, like `sed 's/old/new/g'` without regex.
  Type the search text exactly as it appears in the PDF: `"Acme"` won't match
  `ACME`. The replacement is written exactly as you type it. If a run reports
  `0 replacement(s)`, a capitalization mismatch is the usual cause.
- Every occurrence on every page is replaced.
- Put quotes around any text that contains spaces.

### Whole-word matching

By default the search text matches anywhere, including inside longer words:
`"test"` also changes `testing`, `retest` and `contest`.

To match whole words only, put a space before and after the search text:

```zsh
python3 pdfsed.py report.pdf " test " "exam"
```

This changes `test` but leaves `testing`, `retest` and `contest` alone. It still
matches at the start or end of a line and next to punctuation, such as
`test.` or `(test)`. The surrounding spaces in the PDF are never changed, so you
don't need spaces around the replacement text.

A space on one side only sets a boundary on that side: `" test"` skips
`retest` but still changes the start of `testing`.

### Example output

```text
$ python3 pdfsed.py report.pdf "ACME Corp" "Globex Inc"
p1: Calibri-Bold 11pt, original embedded font  WARNING: new text is 3.2pt wider, may overlap what follows
p2: Calibri 10pt, installed font Calibri.ttf
p4: Garamond 10pt, FALLBACK Times-Roman (characters 'G' never appear in Garamond in this PDF, and it isn't installed)
3 replacement(s) -> report_edited.pdf
```

Each line shows the page, the original font and size, and which font was used
for the replacement. The output above is illustrative.

## How it picks a font

PDFs usually embed only the characters a document actually uses (a "subset").
For each match, `pdfsed.py` tries, in order:

1. **The PDF's own embedded font.** Works when every character in the new text
   already appears somewhere in the document in that font. The replacement is
   written with the document's own character codes, so it matches the
   surrounding text exactly.
2. **The same font installed on your computer.** Searched in
   `~/Library/Fonts`, `/Library/Fonts`, `/System/Library/Fonts` (macOS),
   `/usr/share/fonts` (Linux) and `C:\Windows\Fonts` (Windows).
3. **The closest built-in font** (Helvetica, Times or Courier, matching bold and
   italic). The output line says `FALLBACK` and lists the missing characters.

Size, color and baseline always come from the original text, whichever font is
used.

## Limitations

- **Text doesn't reflow.** PDFs position each piece of text absolutely. If the
  replacement is wider than the original, it can overlap whatever follows on
  that line; the script prints a `WARNING` when this may happen. Same-length or
  shorter replacements look clean.
- **Scanned PDFs** (images of pages) have no text to find. Run OCR first, for
  example with [`ocrmypdf`](https://github.com/ocrmypdf/OCRmyPDF).
- **Rotated text** is skipped and reported.
- **Matches that wrap across two lines** are not replaced.
- Character spacing (`Tc`) and horizontal scaling (`Tz`) from the original
  text are not carried over.
- Type3 fonts can't be reused and always fall back.

## Files

| File | Purpose |
|---|---|
| `pdfsed.py` | The script |
| `.gitignore` | Keeps PDFs, virtual environments and macOS files out of the repo |

## License

Add a license of your choice (for example MIT) before publishing.

## Alternative Python installs

The python.org installer is the recommended way to get Python. These options
also work.

### Apple's Command Line Tools

macOS includes a Python 3.9 with Xcode Command Line Tools. If `python3` isn't
found, macOS will offer to install them, or run:

```zsh
xcode-select --install
```

This works, but Apple updates that Python rarely, so the python.org version is
the better long-term choice. If installing the library gives a permissions
error, add `--user`:

```zsh
python3 -m pip install --user "pymupdf>=1.24.2"
```

### Homebrew

```zsh
brew install python
```

Homebrew's Python blocks system-wide package installs, so install the library
with the virtual environment steps in step 3.
