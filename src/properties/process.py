"""Start one case, or a run of cases, of a property test binary, and read how it ended."""

from __future__ import annotations

import os
import re
import selectors
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

# A case can print without end, so only the end of its output is kept.
OUTPUT_LIMIT = 1 << 16
# What the status file has in the place of a case: every one passed, or a condition refused all values for one.
PASSED = (1 << 64) - 1
NO_VALUE = PASSED - 1
# The most time for one case. An endless one is found this soon, not when the time of the whole test is up.
CASE_SECONDS = 10
ASSERTION_PLACE = re.compile(r"^assertion failed: .*?\n  --> (.+:\d+:\d+)$", re.MULTILINE | re.DOTALL)
CONTRACT_PLACE = re.compile(
    r"^contract violated: .*?\n  --> (.+:\d+:\d+)$.*?^  blame: ([\w ]+)$", re.MULTILINE | re.DOTALL
)
VARYING = re.compile(r"'[^']*'|-?\d[\d.e+-]*")


@dataclass(slots=True)
class Ending:
    """How a process ended, and what the status file says about its last case."""

    exit: int | None  # negative for a signal, None when it ran out of time
    stdout: str
    stderr: str
    case: int | None = None  # None when no case started
    choices: list[int] | None = None
    shown: dict[str, str] | None = None
    seconds: float = 0.0
    has_value: bool = True  # False when the case ended because a generator found no valid value

    @property
    def passed(self) -> bool:
        return self.exit == 0 and self.case == PASSED

    @property
    def kind(self) -> tuple[object, ...]:
        """What two failures have in common when they are the same one: an assertion, or the kind of trap."""
        if self.exit is None:
            return ("timeout",)
        places = ASSERTION_PLACE.findall(self.stderr)
        if places and self.exit == -signal.SIGABRT:
            return ("assertion", places[-1])
        contracts = CONTRACT_PLACE.findall(self.stderr)
        if contracts and self.exit == -signal.SIGABRT:
            return ("contract", *contracts[-1])
        # The position of the failure follows its message.
        lines = [line for line in self.stderr.strip().splitlines() if not line.startswith("  --> ")]
        # The program can print anything before it crashes; only a runtime that stopped it says why.
        reason = VARYING.sub("#", lines[-1]) if lines and self.exit in {1, -signal.SIGABRT} else ""
        return ("exit", self.exit, reason)


def _read_until_exit(
    process: subprocess.Popen[bytes], seconds: float, is_stuck: Callable[[], bool]
) -> tuple[bool, dict[str, bytes]]:
    """Collect the end of each captured stream; the flag is False when the time was up, or one case took too long.

    A program that the process started can hold the streams open, so its exit ends the reading, not theirs.
    """
    output = {"stdout": b"", "stderr": b""}
    deadline = time.monotonic() + seconds
    with selectors.DefaultSelector() as selector:
        for label, stream in (("stdout", process.stdout), ("stderr", process.stderr)):
            if stream is not None:
                os.set_blocking(stream.fileno(), False)
                selector.register(stream, selectors.EVENT_READ, label)
        exited = False
        while True:
            ready = selector.select(0 if exited else 0.02) if selector.get_map() else []
            for key, _ in ready:
                chunk = os.read(key.fd, OUTPUT_LIMIT)
                if chunk:
                    output[key.data] = (output[key.data] + chunk)[-OUTPUT_LIMIT:]
                else:
                    selector.unregister(key.fileobj)
            if time.monotonic() > deadline or (not exited and is_stuck()):
                return exited, output
            if exited and not ready:
                return True, output
            if not exited:
                if selector.get_map():
                    exited = process.poll() is not None
                else:
                    try:
                        process.wait(0.02)
                        exited = True
                    except subprocess.TimeoutExpired:
                        pass


class PropertyProcess:
    """Runs one test of a binary, and keeps the files that carry its choices and its status."""

    def __init__(self, executable: Path, test: int, folder: str) -> None:
        self.command = [str(executable), str(test)]
        self.choices_file = Path(folder, "choices")
        self.status_file = Path(folder, "status")
        self.shown_file = Path(folder, "shown")

    def run_cases(
        self, seed: int, first: int, count: int, seconds: float, *, capture: bool = True, show: bool = False
    ) -> Ending:
        return self._start("run", [str(seed), str(first), str(count)], seconds, capture=capture, show=show)

    def replay(self, choices: list[int], seconds: float, *, show: bool = False) -> Ending:
        self.choices_file.write_bytes(b"".join(choice.to_bytes(8, "little") for choice in choices))
        return self._start("replay", [str(self.choices_file)], seconds, show=show)

    def try_arguments(self, arguments: list[int], seconds: float) -> Ending:
        """Run a case with these numbers as its arguments; it ends with the choices that draw them."""
        self.choices_file.write_bytes(b"".join((number % 2**64).to_bytes(8, "little") for number in arguments))
        return self._start("try", [str(self.choices_file)], seconds, show=False)

    def _start(self, mode: str, arguments: list[str], seconds: float, *, capture: bool = True, show: bool) -> Ending:
        files = [str(self.shown_file) if show else "", str(self.status_file)]
        command = [*self.command, mode, str(os.getpid()), *files, *arguments]
        self.shown_file.unlink(missing_ok=True)
        ending = self._wait(command, seconds, capture=capture)
        if not show:
            return ending
        texts = self.shown_file.read_bytes().decode(errors="replace").split("\0") if self.shown_file.exists() else []
        ending.shown = dict(zip(texts[0::2], texts[1::2]))
        return ending

    def _wait(self, command: list[str], seconds: float, *, capture: bool) -> Ending:
        self.status_file.unlink(missing_ok=True)
        pipe = subprocess.PIPE if capture else None
        started = time.monotonic()
        # Its own process group, so that a case that ran out of time takes its children with it.
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=pipe, stderr=pipe, start_new_session=True)
        try:
            in_time, output = _read_until_exit(process, seconds, self._watch_case())
        finally:
            # Also after its end: a process that the case left behind can hold the group.
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            for stream in (process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
        status = self.status_file.read_bytes() if self.status_file.exists() else b""
        words = [int.from_bytes(status[start : start + 8], "little") for start in range(0, len(status) // 8 * 8, 8)]
        has_value = words[:1] != [NO_VALUE]
        if not has_value:
            words = words[1:2]
        return Ending(
            process.returncode if in_time else None,
            output["stdout"].decode(errors="replace"),
            output["stderr"].decode(errors="replace"),
            words[0] if words else None,
            words[1:],
            seconds=time.monotonic() - started,
            has_value=has_value,
        )

    def _watch_case(self) -> Callable[[], bool]:
        """Return a check for one case that takes longer than CASE_SECONDS."""
        case, since, checked = b"", time.monotonic(), 0.0

        def is_stuck() -> bool:
            nonlocal case, since, checked
            now = time.monotonic()
            if now - checked < 0.25:
                return False
            checked = now
            try:
                with self.status_file.open("rb") as status:
                    current = status.read(8)
            except OSError:
                current = b""
            # Before the first case the modules of the program initialize, with the time of the whole test.
            if current != case or not current:
                case, since = current, now
            return now - since > CASE_SECONDS

        return is_stuck


@contextmanager
def ending_with_its_cases() -> Iterator[None]:
    """Turn a signal that ends the runner into an exception, so that it stops its case and removes its files."""

    def stop(number: int, _frame: object) -> None:
        raise SystemExit(128 + number)

    previous = {}
    if threading.current_thread() is threading.main_thread():
        for name in (signal.SIGTERM, signal.SIGHUP):
            if signal.getsignal(name) is signal.SIG_DFL:
                previous[name] = signal.signal(name, stop)
    try:
        yield
    finally:
        for name, action in previous.items():
            signal.signal(name, action)


def property_process(executable: Path, test: int) -> tuple[PropertyProcess, tempfile.TemporaryDirectory[str]]:
    folder = tempfile.TemporaryDirectory(prefix="sigil-property-")
    return PropertyProcess(executable, test, folder.name), folder


__all__ = ["PASSED", "Ending", "PropertyProcess", "ending_with_its_cases", "property_process"]
