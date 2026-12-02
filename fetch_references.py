"""Download, cache, and chapter-align the 3 Indonesian WCF reference translations."""

import html
import json
import os
import re
import ssl
import urllib.request
import pymupdf
import config

URLS = {
    "mississauga": ("https://mississauga.irect.org/dynamicdata/PengakuanImanWestminster.pdf", "mississauga.pdf"),
    "wikisource": ("https://id.wikisource.org/wiki/Pengakuan_Iman_Westminster", "wikisource.html"),
    "sarapanpagi": ("https://www.sarapanpagi.org/pengakuan-iman-westminster-1647-vt3630.html", "sarapanpagi.html"),
}

ROMAN_TO_INT = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8,
    "IX": 9, "X": 10, "XI": 11, "XII": 12, "XIII": 13, "XIV": 14, "XV": 15,
    "XVI": 16, "XVII": 17, "XVIII": 18, "XIX": 19, "XX": 20, "XXI": 21,
    "XXII": 22, "XXIII": 23, "XXIV": 24, "XXV": 25, "XXVI": 26, "XXVII": 27,
    "XXVIII": 28, "XXIX": 29, "XXX": 30, "XXXI": 31, "XXXII": 32, "XXXIII": 33,
}


def _fetch_bytes(url, out_path, insecure_ssl=False):
    if os.path.exists(out_path) and os.path.getsize(out_path) > 1000:
        with open(out_path, "rb") as f:
            return f.read()
    ctx = ssl._create_unverified_context() if insecure_ssl else ssl.create_default_context()
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
        data = resp.read()
    with open(out_path, "wb") as f:
        f.write(data)
    return data


def _strip_html(raw_html):
    text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", raw_html)
    text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</h[1-6]>|</li>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _split_chapters_roman_or_arabic(text):
    """Split Indonesian WCF text into {1: ..., 33: ...} using Bab/Pasal/Roman headings."""
    pat = re.compile(
        r"(?m)^(?:BAB|Bab|PASAL|Pasal)\.?\s+(?:([IVXLCDM]+)|(\d{1,2}))\b\.?\s*[:\-–—]?\s*(.*)$"
    )
    matches = list(pat.finditer(text))
    chapters = {}
    for idx, m in enumerate(matches):
        ch_num = ROMAN_TO_INT.get(m.group(1).upper()) if m.group(1) else int(m.group(2))
        if not ch_num or not (1 <= ch_num <= 33):
            continue
        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        # Prefer the longest/main body occurrence if TOC also matched
        if ch_num not in chapters or len(body) > len(chapters[ch_num]):
            chapters[ch_num] = body
    return chapters


def fetch_and_parse():
    config.ensure_dirs()
    parsed = {"mississauga": {}, "wikisource": {}, "sarapanpagi": {}}

    # 1. Mississauga PDF
    pdf_bytes = _fetch_bytes(URLS["mississauga"][0], os.path.join(config.REF_DIR, URLS["mississauga"][1]))
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    mis_txt = "\n".join(pg.get_text("text") for pg in doc)
    doc.close()
    parsed["mississauga"] = _split_chapters_roman_or_arabic(mis_txt)

    # 2. Wikisource HTML
    wiki_bytes = _fetch_bytes(URLS["wikisource"][0], os.path.join(config.REF_DIR, URLS["wikisource"][1]))
    wiki_txt = _strip_html(wiki_bytes.decode("utf-8", errors="replace"))
    parsed["wikisource"] = _split_chapters_roman_or_arabic(wiki_txt)

    # 3. SarapanPagi HTML (CA bundle fallback for forum cert)
    try:
        sp_bytes = _fetch_bytes(URLS["sarapanpagi"][0], os.path.join(config.REF_DIR, URLS["sarapanpagi"][1]), insecure_ssl=False)
    except Exception:
        sp_bytes = _fetch_bytes(URLS["sarapanpagi"][0], os.path.join(config.REF_DIR, URLS["sarapanpagi"][1]), insecure_ssl=True)
    sp_txt = _strip_html(sp_bytes.decode("utf-8", errors="replace"))
    # SarapanPagi uses "Pasal 1 - Alkitab" or "I. Tentang ..." or "BAB I"
    sp_ch = _split_chapters_roman_or_arabic(sp_txt)
    if len(sp_ch) < 20:
        # Fallback regex for SarapanPagi post headings like "Bab 1:" or "BAB I." or "Pasal I"
        pat2 = re.compile(r"(?im)^(?:bab|pasal)\s+([ivxlcdm]+|\d{1,2})\b.*$")
        ms = list(pat2.finditer(sp_txt))
        for idx, m in enumerate(ms):
            tok = m.group(1).upper()
            ch_num = ROMAN_TO_INT.get(tok) if tok in ROMAN_TO_INT else (int(tok) if tok.isdigit() else None)
            if ch_num and 1 <= ch_num <= 33:
                end = ms[idx + 1].start() if idx + 1 < len(ms) else len(sp_txt)
                chunk = sp_txt[m.start():end].strip()
                if ch_num not in sp_ch or len(chunk) > len(sp_ch[ch_num]):
                    sp_ch[ch_num] = chunk
    parsed["sarapanpagi"] = sp_ch

    # Save structured per-chapter reference JSON
    by_ch = {}
    for ch in range(1, 34):
        by_ch[str(ch)] = {
            "mississauga": parsed["mississauga"].get(ch, ""),
            "wikisource": parsed["wikisource"].get(ch, ""),
            "sarapanpagi": parsed["sarapanpagi"].get(ch, ""),
        }
    with open(config.ID_REFS_JSON, "w", encoding="utf-8") as f:
        json.dump(by_ch, f, ensure_ascii=False, indent=2)

    for name, d in parsed.items():
        ch1_len = len(d.get(1, ""))
        print(f"{name:12s}: {len(d):2d} chapters parsed, Ch1 len={ch1_len}")
    assert len(parsed["mississauga"].get(1, "")) > 500, "Mississauga Ch1 too short"
    assert len(parsed["wikisource"].get(1, "")) > 500, "Wikisource Ch1 too short"


if __name__ == "__main__":
    fetch_and_parse()
