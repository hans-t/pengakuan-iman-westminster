"""Download classical book serifs from rbanffy/fonts-1 and probe PUA/Typst glyph safety & x-height."""

import os
import urllib.parse
import urllib.request
import pymupdf
import typst
import config

BASE_RAW = "https://raw.githubusercontent.com/rbanffy/fonts-1/master/"

FONT_FILES = [
    "MinionWebPro.ttf",
    "MinionWebPro-Italic.ttf",
    "MinionWebPro-Bold.ttf",
    "MyriadWebPro.ttf",
    "MyriadWebPro-Italic.ttf",
    "MyriadWebPro-Bold.ttf",
    "Caslon Book BE Regular.ttf",
    "Caslon Book BE Italic.ttf",
    "Caslon Book BE Medium.ttf",
    "Caslon Book BE Bold.ttf",
    "Caslon Book BE Regular Small Caps & Oldstyle Figures.ttf",
    "Caslon Book BE Medium Small Caps & Oldstyle Figures.ttf",
    "Berthold Baskerville Book Regular.ttf",
    "Berthold Baskerville Book Italic.ttf",
    "Berthold Baskerville Book Medium.ttf",
    "Berthold Baskerville Book Medium Italic.ttf",
    "Berthold Baskerville Bold.ttf",
]


def download_fonts():
    config.ensure_dirs()
    for fname in FONT_FILES:
        dest = os.path.join(config.LOCAL_FONTS, fname)
        if os.path.exists(dest) and os.path.getsize(dest) > 10000:
            continue
        url = BASE_RAW + urllib.parse.quote(fname)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
        with open(dest, "wb") as f:
            f.write(data)
        print(f"Downloaded: {fname} ({len(data)} bytes)")


def probe_fonts():
    sample = (
        "1.1 #emph[Terang alam] #strong[dan] fi fl ffi “kutipan” ‘tunggal’ — 1234567890"
        "#super[a]#super[1] Rm. 2:14–15; Mzm. 19:1–3."
    )
    candidates = [
        "Caslon Book BE",
        "CaslonBookBE",
        "Berthold Baskerville Book",
        "Berthold Baskerville",
        "Adobe Garamond",
        "Georgia",
    ]
    for fam in candidates:
        code = (
            f'#set page(width: 450pt, height: 180pt, margin: 20pt)\n'
            f'#set text(font: "{fam}", size: 12pt)\n'
            f'{sample}\n'
        )
        try:
            pdf = typst.compile(code.encode("utf-8"), font_paths=config.FONT_PATHS)
            doc = pymupdf.open(stream=pdf, filetype="pdf")
            fonts_used = [f[3] for f in doc[0].get_fonts()]
            txt = doc[0].get_text("text")
            pua = [hex(ord(c)) for c in txt if 0xE000 <= ord(c) <= 0xF8FF or ord(c) == 0xFFFD]
            # Measure actual lowercase x-height at 12pt via bbox of 'x'
            code_x = f'#set page(width: 100pt, height: 50pt, margin: 10pt)\n#set text(font: "{fam}", size: 12pt)\nx'
            px = pymupdf.open(stream=typst.compile(code_x.encode("utf-8"), font_paths=config.FONT_PATHS), filetype="pdf")
            words = px[0].get_text("words")
            xh = round(words[0][3] - words[0][1], 2) if words else None
            px.close()
            doc.close()
            print(f"Probe {fam!r:28s}: embedded={fonts_used}, x_bbox_h={xh}pt, pua={pua}")
        except Exception as e:
            print(f"Probe {fam!r:28s}: ERR {e}")


if __name__ == "__main__":
    download_fonts()
    probe_fonts()
