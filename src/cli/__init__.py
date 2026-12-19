"""The `sigil` command. `sigilc` (src/main.py) keeps its own flags for the VS Code extension."""

from src.cli.command import main
from src.cli.project import Project, find_project, source_files

__all__ = ["Project", "find_project", "main", "source_files"]
