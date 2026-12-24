"""Static verification: `--verify` proves contracts, refinements and the absence of traps with an external solver.

Nothing here runs without `--verify` or strict code, and a proof changes nothing in the program: every runtime check stays.
"""

from src.verification.report import Report, Request, solver_finding, verify
from src.verification.solver import BUILD_RESOURCES, CHECK_RESOURCES, SolverError
from src.verification.tests import refuted_tests

__all__ = [
    "BUILD_RESOURCES",
    "CHECK_RESOURCES",
    "Report",
    "Request",
    "SolverError",
    "refuted_tests",
    "solver_finding",
    "verify",
]
