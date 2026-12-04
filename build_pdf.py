"""Build elderly-friendly, borderless fine-press monochrome bilingual WCF PDF via Typst."""

import argparse
import json
import os
import re
import pymupdf
import typst
import config

from gate_a_core import measure_typst_leading
from typst_helpers import escape_typst_plain

TOKEN_RE = re.compile(r"(\*\*\*[^*]+?\*\*\*|\*\*[^*]+?\*\*|\*[^*]+?\*|\^[A-Za-z0-9]+\^)")
MINOR_EN_WORDS = {"of", "the", "and", "to", "unto", "in", "after", "with", "for", "on", "a", "an"}

BOOK_FONT = "Berthold Baskerville Book"
APPARATUS_FONT = "Myriad Web Pro"
BODY_SZ = 12.5
BODY_PITCH = 17.8
PROOF_SZ = 10.0
PROOF_PITCH = 15.8


def smart_title_en(s):
    if not s or not s.isupper():
        return s
    words = s.split(" ")
    out = []
    for idx, w in enumerate(words):
        low = w.lower()
        if idx > 0 and low in MINOR_EN_WORDS:
            out.append(low)
        else:
            out.append(re.sub(r"^([A-Za-z])(.*)$", lambda m: m.group(1).upper() + m.group(2).lower(), w))
    return " ".join(out)


MINOR_ID_WORDS = {"dan", "yang", "atau", "di", "ke", "dari", "pada", "kepada", "untuk", "atas", "sesudah", "setelah", "dengan", "tentang", "sebagai", "serta"}


def _cap(token):
    return re.sub(r"^([^A-Za-z]*)([A-Za-z])(.*)$", lambda m: m.group(1) + m.group(2).upper() + m.group(3).lower(), token)

def smart_title_id(s):
    if not s:
        return s
    words = s.split(" ")
    out = []
    for idx, w in enumerate(words):
        low = w.lower()
        if idx > 0 and low in MINOR_ID_WORDS:
            out.append(low)
        elif "-" in w:
            parts = w.split("-")
            stems = [re.sub(r"[^a-z]", "", p.lower()) for p in parts]
            if len(parts) == 2 and stems[0] and stems[0] == stems[1]:
                out.append("-".join(_cap(p) for p in parts))
            else:
                out.append(_cap(parts[0]) + "-" + "-".join(p.lower() for p in parts[1:]))
        else:
            out.append(_cap(w))
    return " ".join(out)


def inline_to_typst_wcf(text, proof_keys):
    """Convert inline *italic*, **bold**, and ^marker^ to Typst in fine-press monochrome."""
    if not text:
        return ""
    out = []
    for tok in TOKEN_RE.split(text):
        if not tok:
            continue
        if tok.startswith("***") and tok.endswith("***") and len(tok) > 6:
            out.append(f"#strong[#emph[{escape_typst_plain(tok[3:-3])}]]")
        elif tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            out.append(f"#strong[{escape_typst_plain(tok[2:-2])}]")
        elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
            out.append(f"#emph[{escape_typst_plain(tok[1:-1])}]")
        elif tok.startswith("^") and tok.endswith("^") and len(tok) > 2:
            sym = tok[1:-1]
            # Word-joiner (\u2060) keeps superscript glued to preceding word/superscript; thin gap when consecutive
            gap = "#h(0.12em)" if (out and out[-1].startswith("\u2060#super")) else ""
            wj = "\u2060"
            if sym in proof_keys:
                out.append(
                    f'{wj}{gap}#super(size: 0.72em)[#text(font: "{APPARATUS_FONT}", weight: "bold", fill: black)[{escape_typst_plain(sym)}]]'
                )
            else:
                out.append(
                    f'{wj}{gap}#super(size: 0.72em)[#text(font: "{BOOK_FONT}", style: "italic", weight: "bold", fill: black)[{escape_typst_plain(sym)}]]'
                )
        else:
            out.append(escape_typst_plain(tok))
    res = "".join(out)
    res = re.sub(r"^(\d+)\.(\s)", r"\1\\.\2", res)
    return res


def _book_list_grid(heading_en, heading_id, b_en, b_id, font_name, list_sz):
    """Borderless 2-column book list matching page columns (Left = English, Right = Indonesian) at 11.5pt."""
    cells = []
    for idx, (e_name, i_name) in enumerate(zip(b_en, b_id), start=1):
        e_cell = f'#text(fill: rgb("#555555"))[{idx}.] {escape_typst_plain(e_name)}'
        i_cell = f'#text(fill: rgb("#555555"))[{idx}.] {escape_typst_plain(i_name)}'
        cells.append(f"[{e_cell}], [{i_cell}],")
    cells_str = "\n      ".join(cells)
    return (
        f'#block(breakable: true, above: 14pt, below: 14pt)[\n'
        f'  #set text(font: "{font_name}", size: {list_sz:.2f}pt, fill: rgb("#1A1A1A"))\n'
        f'  #grid(\n'
        f'    columns: (1fr, 1fr),\n'
        f'    column-gutter: 9mm,\n'
        f'    row-gutter: 4.5pt,\n'
        f'    [#text(style: "italic", fill: rgb("#333333"))[{escape_typst_plain(heading_en)}]],\n'
        f'    [#text(style: "italic", fill: rgb("#333333"))[{escape_typst_plain(heading_id)}]],\n'
        f'    v(2pt), v(2pt),\n'
        f'    {cells_str}\n'
        f'  )\n'
        f']'
    )


def _section_typst(sec, body_font, body_sz, body_lead, proof_sz, proof_lead, is_last=False):
    """Render one bilingual section + borderless indented apparatus."""
    sid = sec["section_id"]
    proof_keys = {p["key"] for p in sec.get("scripture_proofs_id", [])}

    lines = []
    badge = f'#text(font: "{body_font}", weight: "bold", size: {body_sz:.1f}pt, fill: black)[{escape_typst_plain(sid)}]#h(0.55em)'

    if sid == "1.2" and "book_list_id" in sec:
        en_before = inline_to_typst_wcf(sec["english_modern_before_list"], proof_keys)
        id_before = inline_to_typst_wcf(sec["indonesian_before_list"], proof_keys)
        en_after = inline_to_typst_wcf(sec["english_modern_after_list"], proof_keys)
        id_after = inline_to_typst_wcf(sec["indonesian_after_list"], proof_keys)

        lines.append(
            f'#block(spacing: 0pt)[\n'
            f'  #set text(font: "{body_font}", size: {body_sz:.2f}pt, fill: black)\n'
            f'  #set par(leading: {body_lead:.2f}pt, spacing: {body_lead:.2f}pt, justify: true)\n'
            f'  #grid(\n'
            f'    columns: (1fr, 1fr),\n'
            f'    column-gutter: 9mm,\n'
            f'    [#set text(lang: "en", hyphenate: true)\n{badge}{en_before}],\n'
            f'    [#set text(lang: "id", hyphenate: true)\n{badge}{id_before}],\n'
            f'  )\n'
            f']'
        )
        lines.append(_book_list_grid(
            "Old Testament (39)", "Perjanjian Lama (39)",
            sec["book_list_en"]["old_testament"], sec["book_list_id"]["old_testament"],
            body_font, 11.5,
        ))
        lines.append(_book_list_grid(
            "New Testament (27)", "Perjanjian Baru (27)",
            sec["book_list_en"]["new_testament"], sec["book_list_id"]["new_testament"],
            body_font, 11.5,
        ))
        lines.append(
            f'#block(above: 6pt, below: 0pt)[\n'
            f'  #set text(font: "{body_font}", size: {body_sz:.2f}pt, fill: black)\n'
            f'  #set par(leading: {body_lead:.2f}pt, spacing: {body_lead:.2f}pt, justify: true)\n'
            f'  #grid(\n'
            f'    columns: (1fr, 1fr),\n'
            f'    column-gutter: 9mm,\n'
            f'    [#set text(lang: "en", hyphenate: true)\n{en_after}],\n'
            f'    [#set text(lang: "id", hyphenate: true)\n{id_after}],\n'
            f'  )\n'
            f']'
        )
    else:
        en_body = inline_to_typst_wcf(sec["english_modern_annotated"], proof_keys)
        id_body = inline_to_typst_wcf(sec["indonesian_annotated"], proof_keys)
        lines.append(
            f'#block(above: 0pt, below: 0pt)[\n'
            f'  #set text(font: "{body_font}", size: {body_sz:.2f}pt, fill: black)\n'
            f'  #set par(leading: {body_lead:.2f}pt, spacing: {body_lead:.2f}pt, justify: true)\n'
            f'  #grid(\n'
            f'    columns: (1fr, 1fr),\n'
            f'    column-gutter: 9mm,\n'
            f'    [#set text(lang: "en", hyphenate: true)\n{badge}{en_body}],\n'
            f'    [#set text(lang: "id", hyphenate: true)\n{badge}{id_body}],\n'
            f'  )\n'
            f']'
        )

    proofs_id = sec.get("scripture_proofs_id") or []
    footnotes = sec.get("footnotes") or []
    if proofs_id or footnotes:
        proof_parts = []
        for p in proofs_id:
            k = escape_typst_plain(p["key"])
            r = escape_typst_plain(p["ref_id"])
            proof_parts.append(f'#strong[{k}.] {r}')
        proofs_str = "#h(0.75em)".join(proof_parts)

        band_inner = []
        if proofs_id:
            band_inner.append(f'#strong[Ayat Alkitab]: {proofs_str}')
        if footnotes:
            fn_lines = [
                f'#strong[#super(size: 0.78em)[{fn["num"]}]] {inline_to_typst_wcf(fn["text"], set())}'
                for fn in footnotes
            ]
            if proofs_id:
                band_inner.append("#v(10pt)")
            band_inner.append('#strong[Catatan]: ' + "  ".join(fn_lines))
        if sec.get("is_rcf_revised"):
            yr = sec.get("rcf_year") or "OPC"
            band_inner.append(
                f'#v(6pt)#text(size: {proof_sz - 0.5:.1f}pt, fill: rgb("#444444"))'
                f'[#strong[Catatan edisi]: Bagian ini mengikuti teks revisi Amerika/OPC ({escape_typst_plain(str(yr))}) sesuai _Modern Version_ Chad Van Dixhoorn.]'
            )

        band_body = "\n    ".join(band_inner)
        lines.append(
            f'#v(18pt)\n'
            f'#block(width: 100%, breakable: true, above: 0pt, below: 0pt)[\n'
            f'  #set text(font: "{APPARATUS_FONT}", size: {proof_sz:.2f}pt, fill: rgb("#1A1A1A"), lang: "id")\n'
            f'  #set par(leading: {proof_lead:.2f}pt, spacing: {proof_lead:.2f}pt, justify: false)\n'
            f'  {band_body}\n'
            f']'
        )

    if not is_last:
        lines.append(
            '#v(16pt)\n'
            '#align(center)[#line(length: 18mm, stroke: 0.4pt + rgb("#BBBBBB"))]\n'
            '#v(16pt)'
        )

    return "\n".join(lines)


def _chapter_typst(ch):
    body_lead = measure_typst_leading(BOOK_FONT, BODY_SZ, BODY_PITCH, config.FONT_PATHS)
    proof_lead = measure_typst_leading(APPARATUS_FONT, PROOF_SZ, PROOF_PITCH, config.FONT_PATHS)

    cnum = ch["chapter_num"]
    t_en = escape_typst_plain(smart_title_en(ch["title_en"]))
    t_id = escape_typst_plain(smart_title_id(ch["title_id"]))

    out = [
        f'#state("cur-chapter").update("Chapter {cnum} · {t_en}")',
        f'#state("suppress-header").update(false)',
        f'#heading(level: 1, outlined: true)[Chapter {cnum}: {t_en} ({t_id})] <ch-{cnum}>',
        f'#block(above: 2pt, below: 22pt, width: 100%)[\n'
        f'  #align(center)[\n'
        f'    #text(font: "{BOOK_FONT}", size: 10.5pt, tracking: 1.2pt, fill: rgb("#333333"))[CHAPTER {cnum}  ·  BAB {cnum}]\n'
        f'    #v(7pt)\n'
        f'    #text(font: "{BOOK_FONT}", size: 22pt, fill: black)[{t_en}]\n'
        f'    #v(4pt)\n'
        f'    #text(font: "{BOOK_FONT}", size: 14pt, style: "italic", fill: rgb("#333333"))[({t_id})]\n'
        f'    #v(12pt)\n'
        f'    #line(length: 22mm, stroke: 0.5pt + rgb("#777777"))\n'
        f'  ]\n'
        f']',
    ]

    secs = ch["sections"]
    for idx, sec in enumerate(secs):
        out.append(_section_typst(sec, BOOK_FONT, BODY_SZ, body_lead, PROOF_SZ, proof_lead, is_last=(idx == len(secs) - 1)))

    return "\n".join(out)


def _preamble_typst():
    return f'''#set page(
  paper: "a4",
  binding: left,
  margin: (inside: 26mm, outside: 16mm, top: 24mm, bottom: 23mm),
  header-ascent: 28%,
  footer-descent: 28%,
  header: context {{
    let p = counter(page).get().first()
    let sup = state("suppress-header").get()
    if p > 1 and not sup {{
      let cur = state("cur-chapter").get()
      grid(
        columns: (1fr, 1fr),
        [#text(font: "{BOOK_FONT}", size: 9.5pt, style: "italic", fill: rgb("#444444"))[The Westminster Confession of Faith]],
        [#align(right)[#text(font: "{BOOK_FONT}", size: 9.5pt, style: "italic", fill: rgb("#444444"))[#cur]]],
      )
    }}
  }},
  footer: context {{
    let p = counter(page).get().first()
    if p > 1 {{
      align(center)[#text(font: "{BOOK_FONT}", size: 10.5pt, fill: rgb("#333333"))[#p]]
    }}
  }},
)
#state("cur-chapter").update("")
#state("suppress-header").update(false)
#show heading.where(level: 1): it => []
'''


def _cover_typst(is_mockup=True):
    subtitle_ed = (
        "Edisi Dwibahasa · Mockup Bab 1"
        if is_mockup
        else "Edisi Dwibahasa · Bab 1—33"
    )
    return f'''#page(header: none, footer: none)[
  #v(4.2cm)
  #align(center)[
    #text(font: "{BOOK_FONT}", size: 26pt, tracking: 0.2pt, fill: black)[The Westminster Confession of Faith]
    #v(0.5cm)
    #text(font: "{BOOK_FONT}", size: 15pt, style: "italic", fill: rgb("#333333"))[(Pengakuan Iman Westminster)]
    #v(1.1cm)
    #line(length: 24mm, stroke: 0.5pt + rgb("#666666"))
    #v(0.8cm)
    #text(font: "{BOOK_FONT}", size: 11pt, fill: rgb("#444444"))[{escape_typst_plain(subtitle_ed)}]
  ]
  #v(1fr)
  #line(length: 20mm, stroke: 0.4pt + rgb("#999999"))
  #v(8pt)
  #set text(font: "{BOOK_FONT}", size: 10pt, fill: rgb("#333333"))
  #set par(leading: 5.5pt, spacing: 5pt, justify: false)
  Teks bahasa Inggris (#emph[Modern Version]) beserta penomoran pasal dan ayat pembuktian Alkitab diadaptasi dari

  #pad(left: 14pt)[
    #par(first-line-indent: (amount: -14pt, all: true))[
      Van Dixhoorn, Chad. #emph[Confessing the Faith: A Reader’s Guide to the Westminster Confession of Faith]. Edinburgh: Banner of Truth Trust, 2014.
    ]
  ]
  #v(0.6cm)
]'''


def _toc_typst(raw_chapters, translated_map, first_chapter_label):
    lines = [
        '#state("cur-chapter").update("Table of Contents")',
        '#state("suppress-header").update(true)',
        '#pagebreak()',
        '#state("suppress-header").update(false)',
        '#align(center)[\n'
        f'  #text(font: "{BOOK_FONT}", size: 20pt, fill: black)[Table of Contents]\n'
        '  #v(3pt)\n'
        f'  #text(font: "{BOOK_FONT}", size: 12pt, style: "italic", fill: rgb("#444444"))[(Daftar Isi)]\n'
        ']',
        '#v(18pt)',
        f'#set text(font: "{BOOK_FONT}", size: 11pt, fill: black)',
    ]
    for ch in raw_chapters:
        cnum = ch["chapter_num"]
        t_en = escape_typst_plain(smart_title_en(ch["title_en"]))
        dots = '#h(4pt)#box(width: 1fr, repeat[#text(fill: rgb("#888888"))[#h(3pt).]])#h(4pt)'
        if cnum in translated_map:
            t_id = escape_typst_plain(smart_title_id(translated_map[cnum]["title_id"]))
            label_str = f'{t_en} #text(style: "italic", fill: rgb("#444444"))[({t_id})]'
            lines.append(
                f'#block(above: 6.5pt, below: 6.5pt)[#link(<ch-{cnum}>)[#grid(columns: (42pt, 1fr, 24pt), [#strong[Ch. {cnum}]], [{label_str}{dots}], [#align(right)[#context counter(page).at(<ch-{cnum}>).first()]])]]'
            )
        else:
            lines.append(
                f'#block(above: 6.5pt, below: 6.5pt)[#text(fill: rgb("#555555"))[#grid(columns: (42pt, 1fr, 24pt), [Ch. {cnum}], [{t_en}{dots}], [#align(right)[—]])]]'
            )
    lines.append(f'#state("cur-chapter").update("{escape_typst_plain(first_chapter_label)}")')
    lines.append('#state("suppress-header").update(true)')
    lines.append("#pagebreak()")
    return "\n".join(lines)


def build(mockup=True):
    config.ensure_dirs()
    with open(config.WCF_RAW_JSON, "r", encoding="utf-8") as f:
        raw_chapters = json.load(f)["chapters"]

    translated = {}
    for ch in range(1, 34):
        p = os.path.join(config.TRANS_DIR, f"ch_{ch:02d}.json")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                translated[ch] = json.load(f)

    if mockup:
        assert 1 in translated, "Chapter 1 must be translated before building mockup."
        target_nums = [1]
        typ_path = os.path.join(config.BUILD_DIR, "wcf_mockup.typ")
        pdf_path = os.path.join(config.OUT_DIR, "WCF_Mockup_Ch1.pdf")
    else:
        missing = [c for c in range(1, 34) if c not in translated]
        assert not missing, f"Missing translated chapters: {missing}"
        target_nums = list(range(1, 34))
        typ_path = os.path.join(config.BUILD_DIR, "wcf_bilingual.typ")
        pdf_path = os.path.join(config.OUT_DIR, "Pengakuan_Iman_Westminster_Dwibahasa.pdf")

    first_ch = translated[target_nums[0]]
    first_lbl = f'Chapter {first_ch["chapter_num"]} · {smart_title_en(first_ch["title_en"])}'
    parts = [
        _preamble_typst(),
        _cover_typst(is_mockup=mockup),
        _toc_typst(raw_chapters, {k: v for k, v in translated.items() if k in target_nums}, first_lbl),
    ]
    for idx, cnum in enumerate(target_nums):
        if idx > 0:
            ch_cur = translated[cnum]
            lbl = f'Chapter {ch_cur["chapter_num"]} · {smart_title_en(ch_cur["title_en"])}'
            parts.append(f'#state("cur-chapter").update("{escape_typst_plain(lbl)}")')
            parts.append('#state("suppress-header").update(true)')
            parts.append("#pagebreak()")
        parts.append(_chapter_typst(translated[cnum]))

    typ_src = "\n\n".join(parts)
    with open(typ_path, "w", encoding="utf-8") as f:
        f.write(typ_src)

    pdf_bytes = typst.compile(typ_path, font_paths=config.FONT_PATHS)
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    doc.subset_fonts()
    doc.set_metadata({
        "title": "Pengakuan Iman Westminster — Dwibahasa (English & Bahasa Indonesia)",
        "subject": "Westminster Confession of Faith (Modern Study Version & Indonesian)",
        "creator": "Typst",
    })
    try:
        doc.save(pdf_path, garbage=3, deflate=True)
    except Exception:
        base, ext = os.path.splitext(pdf_path)
        pdf_path = f"{base}_v2{ext}"
        doc.save(pdf_path, garbage=3, deflate=True)
    n_pages = len(doc)
    doc.close()
    print(f"Built {pdf_path} ({n_pages} pages).")
    return pdf_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mockup", action="store_true", help="Build Chapter 1 borderless fine-press mockup")
    ap.add_argument("--full", action="store_true", help="Build full 33-chapter bilingual WCF PDF")
    args = ap.parse_args()
    build(mockup=not args.full)
