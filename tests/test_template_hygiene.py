"""Template hygiene: Django's {# #} comments are single-line only. A multi-line one
prints its text into the page. And blocks a child defines must exist in its parent,
or Django silently drops them (that is how several HQ pages lost all their CSS)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIRS = [ROOT / "templates"] + [p for p in ROOT.glob("*/templates") if ".venv" not in str(p)]


def _templates():
    for d in TEMPLATE_DIRS:
        yield from d.rglob("*.html")


def test_no_multiline_hash_comments():
    bad = []
    for f in _templates():
        text = f.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r"\{#(?![^\n]*#\})", text):
            # Allow "{#" inside CSS/JS like "{#id" selectors: only flag a real comment opener.
            if text[m.end():m.end() + 1] in (" ", "\n", "=", "-"):
                bad.append(f"{f.relative_to(ROOT)}:{text[:m.start()].count(chr(10)) + 1}")
    assert not bad, "Multi-line {# #} comments render as text; use {% comment %}: " + ", ".join(bad)


def test_hq_child_blocks_exist_in_base():
    base = (ROOT / "templates/hq/base_hq.html").read_text(encoding="utf-8")
    base_blocks = set(re.findall(r"{% block (\w+)", base))
    missing = []
    for f in (ROOT / "templates/hq").rglob("*.html"):
        text = f.read_text(encoding="utf-8", errors="ignore")
        if '{% extends "hq/base_hq.html" %}' not in text:
            continue
        top = set(re.findall(r"{% block (\w+)", text))
        nested = {b for b in top if b not in base_blocks and re.search(r"{% block (\w+)[^%]*%}.*{% block " + b, text, re.S)}
        for b in top - base_blocks - nested:
            missing.append(f"{f.name}: {b}")
    assert not missing, "Blocks not defined in hq/base_hq.html are dropped: " + ", ".join(missing)
