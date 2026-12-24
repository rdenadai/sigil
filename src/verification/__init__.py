"""Static verification: `--verify` proves contracts, refinements and the absence of traps with an external solver.

Nothing here runs without `--verify`, and a proof changes nothing in the program: every runtime check stays.
"""

from src.verification.report import Report, verify

__all__ = ["Report", "verify"]
