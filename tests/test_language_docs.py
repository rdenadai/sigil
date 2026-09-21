"""Run every Sigil code block published in the user-facing language guide."""

from pathlib import Path
import re
import subprocess
import sys
import tempfile


LANG_DOCS = Path("docs/lang")
SIGIL_BLOCK = re.compile(r"```sigil\n(.*?)```", re.DOTALL)


def test_language_guide_examples_run() -> None:
    examples = [
        (path, source)
        for path in sorted(LANG_DOCS.rglob("*.md"))
        for source in SIGIL_BLOCK.findall(path.read_text(encoding="utf-8"))
    ]

    for index, (path, source) in enumerate(examples):
        assert re.search(r"^fn\s+main\s*\(", source, re.MULTILINE), f"{path}: example needs fn main"
        with tempfile.TemporaryDirectory() as directory:
            example = Path(directory) / f"language-doc-{index}.sl"
            example.write_text(source, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-m", "src.main", str(example), "--run"],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
        assert result.returncode == 0, f"{path}:\n{result.stdout}\n{result.stderr}"
