"""The answers of the solver that a build saved, so that unchanged code is not proven again.

There is one file per program in the build folder. It has the answers that the last run used, so it does not grow. The
key of an answer is the digest of the whole question and the solver with its version. An answer that hit the clock is
not saved, because it says nothing about the next run.
"""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from src.verification.solver import Answer

_FORMAT = 1
# Larger than the answers of any program that a person wrote.
_MOST_BYTES = 64 * 1024 * 1024


def _digest(answers: dict[str, Any]) -> str:
    return sha256(json.dumps(answers, sort_keys=True).encode()).hexdigest()


class AnswerCache:
    """The saved answers of one program. Without a path nothing is read or written."""

    def __init__(self, path: Path | None, version: str, *, writes: bool) -> None:
        self._path = path
        self._version = version
        self._writes = writes
        self._saved = self._read()
        self._used: dict[str, Any] = {}

    def _read(self) -> dict[str, Any]:
        if self._path is None or self._path.is_symlink():
            return {}
        try:
            if self._path.stat().st_size > _MOST_BYTES:
                return {}
            saved = json.loads(self._path.read_text())
            answers = saved["answers"]
            is_whole = saved["format"] == _FORMAT and isinstance(answers, dict) and saved["digest"] == _digest(answers)
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            return {}
        return answers if is_whole else {}

    def key(self, question: str) -> str:
        return sha256(f"{self._version}\n{question}".encode()).hexdigest()

    def load(self, key: str, resources: int) -> Answer | None:
        """Return the answer to a question, from this run or an earlier one.

        One that ran out of resources counts only for those that are no larger.
        """
        entry: Any = self._used.get(key) or self._saved.get(key)
        try:
            state, values, used = entry["state"], entry["values"], entry["resources"]
            if state not in {"unsat", "sat"} and (state != "unknown" or used < resources):
                return None
            answer = Answer(state, {str(name): int(value) for name, value in values.items()})
        except (TypeError, KeyError, ValueError, AttributeError):
            return None
        self._used[key] = entry
        return answer

    def store(self, key: str, answer: Answer, resources: int) -> None:
        if not answer.timed_out:
            self._used[key] = {"state": answer.state, "values": answer.values, "resources": resources}

    def save(self) -> None:
        """Write the answers of this run. A failure only costs the next run its shortcut."""
        if not self._writes or self._path is None or self._path.is_symlink() or self._used == self._saved:
            return
        contents = {"format": _FORMAT, "digest": _digest(self._used), "answers": self._used}
        temporary = None
        try:
            with NamedTemporaryFile("w", dir=self._path.parent, prefix=".new-", delete=False) as file:
                temporary = Path(file.name)
                json.dump(contents, file)
            temporary.replace(self._path)
        except OSError:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


__all__ = ["AnswerCache"]
