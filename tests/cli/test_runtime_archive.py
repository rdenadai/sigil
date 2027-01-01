"""The runtime archive of the bootstrap."""

import shutil
import subprocess
from pathlib import Path

import pytest

from src import runtime_build
from src.frontend import build

pytestmark = pytest.mark.skipif(shutil.which("ar") is None, reason="needs ar")


def test_a_second_build_keeps_no_member_of_the_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Parts:
        def __init__(self, **_: bool) -> None: ...

        def sources(self, compiler: str) -> tuple[list[str], list[str], None]:
            return [], [], None

    # Cached objects have the hash of their source in the name, so a changed source gets a new one.
    objects = [tmp_path / "old-lists.o", tmp_path / "new-lists.o"]
    for obj in objects:
        obj.write_bytes(b"object")
    builds = iter(objects)
    monkeypatch.setattr(build, "RuntimeParts", Parts)
    monkeypatch.setattr(build, "c_compiler", lambda: "cc")
    monkeypatch.setattr(build, "archive_command", lambda _, inputs, output: ["ar", "rcs", output, *inputs])
    monkeypatch.setattr(runtime_build, "cached_runtime_inputs", lambda *_, **__: [str(next(builds))])
    archive = tmp_path / "runtime.a"

    build.build_runtime_archive(archive, tmp_path)
    build.build_runtime_archive(archive, tmp_path)

    members = subprocess.run(["ar", "t", str(archive)], capture_output=True, text=True, check=True).stdout.split()
    assert members == ["new-lists.o"]
