"""Central configuration and static WCF structural contracts."""

import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "data")
REF_DIR = os.path.join(ROOT, "references")
TRANS_DIR = os.path.join(DATA_DIR, "translated")
BUILD_DIR = os.path.join(ROOT, "build")
OUT_DIR = os.path.join(ROOT, "output")
PREVIEW_DIR = os.path.join(ROOT, "preview")
LOCAL_FONTS = os.path.join(ROOT, "fonts")

DIXHOORN_OCR_JSON = r"C:\Users\hanst\agy\dixhoorn\dixhoorn_work\book_ocr_build.json"
DIXHOORN_PDF = r"G:\My Drive\Library\Ecclesiology\Creeds and Confessions\Westminster Standards\Confessing the Faith (2014) - Chad van Dixhoorn.pdf"
DIXHOORN_FONTS = r"C:\Users\hanst\agy\dixhoorn\fonts"

FONT_PATHS = [
    LOCAL_FONTS,
    DIXHOORN_FONTS,
    os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Fonts"),
    r"C:\Windows\Fonts",
]

SKILL_SCRIPTS = r"C:\Users\hanst\.gemini\config\skills\digitalize-pdf\scripts"
if SKILL_SCRIPTS not in sys.path:
    sys.path.insert(0, SKILL_SCRIPTS)

WCF_RAW_JSON = os.path.join(DATA_DIR, "wcf_english_raw.json")
ID_REFS_JSON = os.path.join(DATA_DIR, "id_references.json")
GLOSSARY_JSON = os.path.join(ROOT, "glossary.json")
PROMPT_MD = os.path.join(ROOT, "translation_prompt.md")
SCHEMA_JSON = os.path.join(ROOT, "translation_schema.json")

AI_STUDIO_MODEL = "gemini-4-neon"
AI_STUDIO_THINKING = "Medium"
AI_STUDIO_CHROME = "beta"
AI_STUDIO_PORT = 9222

def _load_accounts():
    env = os.environ.get("WCF_ACCOUNTS", "").strip()
    if env:
        return [a.strip() for a in env.split(",") if a.strip()]
    local_path = os.path.join(ROOT, "accounts.local.json")
    if os.path.exists(local_path):
        with open(local_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


ACCOUNTS = _load_accounts()

EXPECTED_SECTIONS_PER_CHAPTER = {
    1: 10, 2: 3, 3: 8, 4: 2, 5: 7, 6: 6, 7: 6, 8: 8, 9: 5, 10: 4, 11: 6,
    12: 1, 13: 3, 14: 3, 15: 6, 16: 7, 17: 3, 18: 4, 19: 7, 20: 4, 21: 8,
    22: 7, 23: 4, 24: 6, 25: 6, 26: 3, 27: 5, 28: 7, 29: 8, 30: 4, 31: 4,
    32: 3, 33: 3,
}

assert len(EXPECTED_SECTIONS_PER_CHAPTER) == 33
assert sum(EXPECTED_SECTIONS_PER_CHAPTER.values()) == 171

PART_DEFINITIONS = [
    ("I", range(1, 3), "Foundations", "Dasar Iman"),
    ("II", range(3, 6), "The Decrees of God", "Ketetapan Allah"),
    ("III", range(6, 9), "Sin and the Saviour", "Dosa dan Juruselamat"),
    ("IV", range(9, 19), "Salvation", "Keselamatan"),
    ("V", range(19, 21), "Law and Liberty", "Hukum Allah dan Kebebasan"),
    ("VI", range(21, 23), "Worship", "Ibadah"),
    ("VII", range(23, 25), "Civil Government and Family", "Pemerintah Sipil dan Keluarga"),
    ("VIII", range(25, 32), "The Church", "Gereja"),
    ("IX", range(32, 34), "The Last Things", "Akhir Zaman"),
]

PART_BY_CHAPTER = {
    ch: {"num": num, "en": en, "id": ind}
    for num, ch_range, en, ind in PART_DEFINITIONS
    for ch in ch_range
}


def ensure_dirs():
    for d in (DATA_DIR, REF_DIR, TRANS_DIR, BUILD_DIR, OUT_DIR, PREVIEW_DIR, LOCAL_FONTS):
        os.makedirs(d, exist_ok=True)
