"""Keep guide chapter status labels consistent with their index entries."""

import re
from pathlib import Path


def test_guide_chapter_status_matches_index():
    root = Path(__file__).resolve().parents[1] / "docs" / "lang"
    valid = {"implemented", "partial", "reserved", "proposed"}
    for index in root.glob("[0-9][0-9]-*/README.md"):
        entries = re.findall(r"\]\(([^)]+\.md)\) - (\w+)", index.read_text())
        assert entries, f"No chapter entries found in {index}"
        for filename, expected in entries:
            page = index.parent / filename
            match = re.search(r"^\*\*Status: (\w+)\.\*\*", page.read_text(), re.MULTILINE)
            assert match, f"Missing status in {page}"
            assert expected in valid and match.group(1) == expected, page
