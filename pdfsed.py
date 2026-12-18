#!/usr/bin/env python3
"""pdfsed.py - sed-style find/replace inside a PDF that keeps the original
font, size, color and baseline, and leaves nearby graphics, shading and
images alone.

usage:
  pdfsed.py in.pdf "old" "new" [out.pdf]

Matching is literal and case-sensitive. By default "old" matches anywhere,
including inside longer words ("test" also changes "testing").

Whole words: put a space before and/or after "old". A leading space means the
match must not follow a letter or digit; a trailing space means it must not
be followed by one. So " test " changes "test" (also at the start or end of
a line, or next to punctuation) but not "testing" or "retest". The spaces
themselves are never changed; matching leading/trailing spaces on "new" are
ignored.

Output defaults to <in>_edited.pdf. The original is never overwritten.

Font choice, in order:
  1. the PDF's own embedded font (works when every new character already
     appears somewhere in the document in that font)
  2. the same font installed on this computer
  3. the closest built-in font (Helvetica / Times / Courier), flagged FALLBACK
"""
import re
import sys
from pathlib import Path
import pymupdf

FONT_DIRS = ["~/Library/Fonts", "/Library/Fonts", "/System/Library/Fonts",
             "/System/Library/Fonts/Supplemental", "/usr/share/fonts", "~/.fonts",
             "C:/Windows/Fonts"]
_system_index = None


# ---------- helpers ----------

def strip_subset(name):
    return name[7:] if len(name) > 7 and name[6] == "+" else name


def norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower()).replace("regular", "").replace("roman", "")


def base14_for(flags):
    if flags & 8:
        fam = ("cour", "cobo", "coit", "cobi")
    elif flags & 4:
        fam = ("tiro", "tibo", "tiit", "tibi")
    else:
        fam = ("helv", "hebo", "heit", "hebi")
    return fam[bool(flags & 16) + 2 * bool(flags & 2)]


def system_font(name):
    global _system_index
    if _system_index is None:
        _system_index = {}
        for d in FONT_DIRS:
            p = Path(d).expanduser()
            if p.is_dir():
                for f in p.rglob("*"):
                    if f.suffix.lower() in (".ttf", ".otf", ".ttc"):
                        _system_index.setdefault(norm(f.stem), str(f))
    path = _system_index.get(norm(name))
    if not path:
        return None
    try:
        return pymupdf.Font(fontfile=path), path
    except Exception:
        return None


def raw_spans(page):
    for b in page.get_text("rawdict")["blocks"]:
        for line in b.get("lines", []):
            for span in line["spans"]:
                yield line, span


# ---------- reuse the PDF's own font ----------

def _utf16(h):
    try:
        return bytes.fromhex(h).decode("utf-16-be")
    except Exception:
        return None


def code_map(doc, fxref, encoding):
    """unicode char -> hex code string for an embedded font, from its ToUnicode CMap."""
    rev = {}
    kind, val = doc.xref_get_key(fxref, "ToUnicode")
    if kind == "xref":
        data = doc.xref_stream(int(val.split()[0])).decode("latin-1")
        for block in re.findall(r"beginbfchar(.*?)endbfchar", data, re.S):
            for src, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
                ch = _utf16(dst)
                if ch and len(ch) == 1:
                    rev.setdefault(ch, src.upper())
        for block in re.findall(r"beginbfrange(.*?)endbfrange", data, re.S):
            for lo, hi, dst in re.findall(
                    r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]+>|\[[^\]]*\])", block):
                n, a, b = len(lo), int(lo, 16), int(hi, 16)
                if dst.startswith("<"):
                    base = int(dst[1:-1], 16)
                    for i in range(b - a + 1):
                        rev.setdefault(chr(base + i), format(a + i, f"0{n}X"))
                else:
                    for i, d in enumerate(re.findall(r"<([0-9A-Fa-f]+)>", dst)):
                        ch = _utf16(d)
                        if ch and len(ch) == 1:
                            rev.setdefault(ch, format(a + i, f"0{n}X"))
    elif "WinAnsi" in (encoding or ""):
        for i in range(32, 256):
            try:
                rev[bytes([i]).decode("cp1252")] = format(i, "02X")
            except UnicodeDecodeError:
                pass
    return rev


class Fonts:
    """Per-document info: which characters each font actually draws, and their widths."""

    def __init__(self, doc):
        self.doc = doc
        self.seen = {}     # font name -> set of chars drawn in the document
        self.adv = {}      # (font name, char) -> advance width per 1pt of size
        self.maps = {}
        for page in doc:
            for _line, span in raw_spans(page):
                name = strip_subset(span["font"])
                chars = span["chars"]
                self.seen.setdefault(name, set()).update(c["c"] for c in chars)
                for c1, c2 in zip(chars, chars[1:]):
                    self.adv.setdefault((name, c1["c"]),
                                        (c2["origin"][0] - c1["origin"][0]) / span["size"])

    def width(self, name, text, size, fallback_font):
        w = 0
        for ch in text:
            a = self.adv.get((name, ch))
            w += a * size if a is not None else fallback_font.text_length(ch, fontsize=size)
        return w

    def original(self, page, name, text):
        """(font xref, hex string) to draw text in the PDF's own font, or None."""
        if not set(text) <= self.seen.get(name, set()):
            return None
        for xref, ext, ftype, basefont, ref, enc, *_ in page.get_fonts(full=True):
            if strip_subset(basefont) != name or ftype == "Type3":
                continue
            if xref not in self.maps:
                self.maps[xref] = code_map(self.doc, xref, enc)
            m = self.maps[xref]
            if all(ch in m for ch in text):
                return xref, "".join(m[ch] for ch in text)
        return None


# ---------- matching ----------

def is_word_char(c):
    return c.isalnum() or c == "_"


def find_matches(page, core, left_bound, right_bound):
    """Exact, case-sensitive matches of `core` within each text line.
    Returns (rect, line, span, first_char) per match."""
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_LIGATURES
    out = []
    for b in page.get_text("rawdict", flags=flags)["blocks"]:
        for line in b.get("lines", []):
            chars = [(span, c) for span in line["spans"] for c in span["chars"]]
            text = "".join(c["c"] for _s, c in chars)
            start = text.find(core)
            while start != -1:
                end = start + len(core)
                ok = True
                if left_bound and start > 0 and is_word_char(text[start - 1]):
                    ok = False
                if right_bound and end < len(text) and is_word_char(text[end]):
                    ok = False
                if ok:
                    rect = pymupdf.Rect()
                    for _s, c in chars[start:end]:
                        rect |= pymupdf.Rect(c["bbox"])
                    span, first = chars[start]
                    out.append((rect, line, span, first))
                start = text.find(core, end if ok else start + 1)
    return out


# ---------- main ----------

def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    src, old, new = sys.argv[1], sys.argv[2], sys.argv[3]
    default_dst = str(Path(src).with_name(Path(src).stem + "_edited.pdf"))
    dst = sys.argv[4] if len(sys.argv) > 4 else default_dst
    if Path(dst).resolve() == Path(src).resolve():
        print(f"Not overwriting the original; writing to {default_dst}")
        dst = default_dst

    # leading/trailing spaces on the search text = whole-word boundaries
    left_bound, right_bound = old[:1] == " ", old[-1:] == " "
    core = old.strip(" ")
    if not core:
        sys.exit("Search text can't be empty or only spaces.")
    if left_bound:
        new = new.lstrip(" ")
    if right_bound:
        new = new.rstrip(" ")

    doc = pymupdf.open(src)
    fonts = Fonts(doc)
    total = 0

    for page in doc:
        hits = find_matches(page, core, left_bound, right_bound)
        if not hits:
            continue

        plans = []
        for r, line, span, ch in hits:
            if abs(line["dir"][1]) > 1e-3:
                print(f"p{page.number + 1}: skipped rotated text at {r}")
                continue
            plans.append((r, span, ch["origin"]))
            h = r.height * 0.25   # shrink so lines above/below are untouched
            page.add_redact_annot(pymupdf.Rect(r.x0, r.y0 + h, r.x1, r.y1 - h), fill=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)

        ops, inserted = [], set()
        to_pdf = ~page.transformation_matrix
        for r, s, origin in plans:
            name, size = strip_subset(s["font"]), s["size"]
            rgb = pymupdf.sRGB_to_pdf(s["color"])
            orig = fonts.original(page, name, new)
            if orig:
                fxref, hexstr = orig
                alias = f"PSF{fxref}"
                if alias not in inserted:
                    doc.xref_set_key(page.xref, f"Resources/Font/{alias}", f"{fxref} 0 R")
                    inserted.add(alias)
                p = pymupdf.Point(origin) * to_pdf
                ops.append(f"q BT /{alias} {size:g} Tf {rgb[0]:g} {rgb[1]:g} {rgb[2]:g} rg "
                           f"1 0 0 1 {p.x:.3f} {p.y:.3f} Tm <{hexstr}> Tj ET Q")
                how, wfont = "original embedded font", pymupdf.Font("helv")
            else:
                sysf = system_font(name)
                if sysf and all(sysf[0].has_glyph(ord(c)) for c in new):
                    ref = "S" + "".join(c for c in name if c.isalnum())[:20]
                    if ref not in inserted:
                        page.insert_font(fontname=ref, fontfile=sysf[1])
                        inserted.add(ref)
                    how, wfont = f"installed font {Path(sysf[1]).name}", sysf[0]
                else:
                    ref = base14_for(s["flags"])
                    wfont = pymupdf.Font(ref)
                    if name.lower().startswith(("helvetica", "arial")) and ref.startswith("he"):
                        how = "built-in Helvetica"
                    else:
                        missing = "".join(sorted(set(new) - fonts.seen.get(name, set())))
                        how = (f"FALLBACK {wfont.name} (characters {missing!r} never appear "
                               f"in {name} in this PDF, and it isn't installed)")
                page.insert_text(origin, new, fontname=ref, fontsize=size, color=rgb)

            width = fonts.width(name, new, size, wfont)
            note = ""
            if width > r.width + 0.5:
                note = f"  WARNING: new text is {width - r.width:.1f}pt wider, may overlap what follows"
            print(f"p{page.number + 1}: {name} {size:g}pt, {how}{note}")
            total += 1

        if ops:
            page.wrap_contents()
            x = doc.get_new_xref()
            doc.update_object(x, "<<>>")
            doc.update_stream(x, ("\n".join(ops) + "\n").encode())
            conts = page.get_contents() + [x]
            doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{c} 0 R" for c in conts) + "]")

    doc.save(dst, garbage=3, deflate=True)
    print(f"{total} replacement(s) -> {dst}")


if __name__ == "__main__":
    main()
