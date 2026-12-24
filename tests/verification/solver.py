"""The real solver, for the tests that need it: they run in CI, and are skipped where z3 is not installed."""

from __future__ import annotations

import os
from shutil import which

import pytest

needs_z3 = pytest.mark.skipif(which("z3") is None and not os.environ.get("CI"), reason="z3 is not on PATH")
