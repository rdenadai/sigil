"""Which proofs a command asks for: `--verify`, `@verify(strict)`, and `[verify]` in `sigil.toml` (SEP-055)."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import TYPE_CHECKING

from src.cli.project import Project
from src.module_graph import ModuleGraph
from src.packages.model import Resolution
from src.parser.decorators import VERIFY_STRICT
from src.parser.schema import ASTNode, ASTType

if TYPE_CHECKING:
    from src.verification import Request


# The value of `--verify=remove`.
REMOVE = "remove"


def add_removal_argument(parser: ArgumentParser) -> None:
    # An option with its value in its name: `--verify` alone must not take the file after it for a value.
    parser.add_argument(
        "--verify=remove",
        dest="verify",
        action="store_const",
        const=REMOVE,
        help="As --verify, and leave out the proven overflow, division and shift checks",
    )


def _is_strict(node: ASTNode) -> bool:
    while node.type in {ASTType.DECORATOR, ASTType.EXPORT_DECLARATION} and node.children:
        node = node.children[0]
    return VERIFY_STRICT in node.metadata


def chosen_solver(project: Project | None) -> str | None:
    """The solver that `sigil.toml` names, with its version if it has one."""
    settings = project.manifest.verify if project is not None and project.manifest is not None else None
    return settings.solver if settings is not None else None


def proof_request(
    args: Namespace, project: Project | None, graph: ModuleGraph, packages: Resolution | None, build_dir: Path
) -> Request | None:
    """Return what to verify, or None. A check verifies only with `--verify`, so an editor never waits for it."""
    settings = project.manifest.verify if project is not None and project.manifest is not None else None
    is_strict = settings is not None and settings.strict
    names = packages.packages if packages is not None else {}
    dependencies = frozenset(name for name in names if packages is not None and name != packages.program)
    if not getattr(args, "verify", False):
        own = (unit.ast["body"] for name, unit in graph.modules.items() if name.split(".")[0] not in dependencies)
        if args.check or not is_strict and not any(_is_strict(node) for body in own for node in body):
            return None
    from src.verification import BUILD_RESOURCES, CHECK_RESOURCES, Request

    removes = getattr(args, "verify", False) == REMOVE
    return Request(
        strict=is_strict,
        only_strict=not getattr(args, "verify", False),
        solver=chosen_solver(project),
        dependencies=dependencies,
        # Whoever could change the saved answers could take a check out of the program.
        answers=None if removes else build_dir / f".{args.file.stem}.proofs.json",
        saves_answers=not args.check,
        resources=CHECK_RESOURCES if args.check else BUILD_RESOURCES,
        removes=removes,
    )


__all__ = ["REMOVE", "add_removal_argument", "chosen_solver", "proof_request"]
