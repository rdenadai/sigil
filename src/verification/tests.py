"""Counterexamples of property tests: the solver looks for arguments that make a test fail (SEP-054)."""

from __future__ import annotations

from typing import Any

from src.module_graph import ModuleGraph
from src.verification.conditions import conditions
from src.verification.program import NotModelled, Program
from src.verification.report import Questions, Request, Verifier
from src.verification.solver import CHECK_RESOURCES


def refuted_tests(
    graph: ModuleGraph, analyses: dict[str, Any], solver: str | None = None
) -> dict[int, list[list[int]]]:
    """Return arguments with which each test may fail, by the index of the test in the root module.

    They are only candidates: of a function with a contract the solver knows no more than that contract.
    Raises `SolverError` when there is no solver that works.
    """
    program = Program(graph, analyses)
    # The generated cases look for the same failures, so this gives up as soon as a check does.
    questions = Questions(Request(solver=solver, resources=CHECK_RESOURCES))
    found = {}
    for index, test in program.tests(graph.root_name):
        try:
            verifier = Verifier(questions, conditions(program, graph.root_name, test))
        except NotModelled:
            continue
        if examples := verifier.refuting_arguments():
            found[index] = examples
    return found


__all__ = ["refuted_tests"]
