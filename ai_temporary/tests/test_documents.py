"""文書のリンク、表、JSON の例。"""

import json
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = sorted([ROOT / "README.md", ROOT / "AGENTS.md", ROOT / "CLAUDE.md", *(ROOT / "documents").rglob("*.md")])


def heading(text):
    return re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", "-")


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_document(path):
    text = path.read_bytes().decode()
    assert "\r" not in text and text.endswith("\n")
    for block in re.findall(r"```json\n(.*?)```", text, re.S):
        json.loads(block)
    body = re.sub(r"```.*?```", "", text, flags=re.S)
    for link in re.findall(r"\]\((?!https://)([^)]+)\)", body):
        name, _, part = link.partition("#")
        target = path.parent / name if name else path
        assert target.exists(), link
        if part:
            assert part in map(heading, re.findall(r"^#+ (.+)$", target.read_text("utf-8"), re.M)), link
    for table in re.findall(r"(?:^\|.*\n)+", body, re.M):
        assert len({len(re.findall(r"(?<!\\)\|", row)) for row in table.splitlines()}) == 1, table


PAGES = sorted([*(ROOT / "Manual").glob("*.html"), ROOT / "ReleaseNote/index.html"])


@pytest.mark.parametrize("path", PAGES, ids=lambda p: p.stem)
def test_page(path):
    """マニュアルの、リンク、目次、要素の対応。"""
    text = path.read_bytes().decode()
    assert "\r" not in text and text.endswith("\n") and "  " not in text.replace("\t", "")
    for link in re.findall(r'(?:href|src)="([^"]+)"', text):
        if link.startswith("https://"):
            continue
        name, _, part = link.partition("#")
        target = path.parent / name if name else path
        assert target.is_file(), link
        if part:
            assert f'id="{part}"' in target.read_text("utf-8"), link
    opened = []
    for close, tag in re.findall(r"<(/?)([a-z][a-z0-9]*)", re.sub(r"<!--.*?-->", "", text, flags=re.S)):
        if tag in ("meta", "link", "img", "br"):
            continue
        assert not close or opened.pop() == tag, tag
        if not close:
            opened.append(tag)
    assert not opened
    if path.parent.name == "Manual":
        assert text.count("aria-current") == 1 and f'<a href="{path.name}" aria-current="page">' in text
        assert all(f'href="{page.name}"' in text for page in PAGES if page.parent == path.parent)


def test_names_on_the_pages_exist_on_the_screen():
    """マニュアルに「…」で書いたメニューの項目が、画面にある。"""
    source = "".join(p.read_text("utf-8") for p in (ROOT / "table_master/gui").glob("*.py"))
    used = {name for page in PAGES for name in re.findall(r"「([^」]*…)」", page.read_text("utf-8"))}
    assert len(used) > 6 and [name for name in used if f'"{name}"' not in source] == []
