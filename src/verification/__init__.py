"""Static verification: `--verify` proves contracts, refinements and the absence of traps with an external solver.

Nothing here runs without `--verify` or strict code, and a proof changes nothing in the program: every runtime check stays.
"""

from src.verification.report import Report, Request, verify
from src.verification.solver import BUILD_RESOURCES, CHECK_RESOURCES

__all__ = ["BUILD_RESOURCES", "CHECK_RESOURCES", "Report", "Request", "verify"]
