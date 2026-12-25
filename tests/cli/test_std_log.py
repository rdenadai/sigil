"""Types and linking of `std.system.log`. Coverage program: docs/examples/02-intermediate/37-logging.sl."""

from __future__ import annotations

from pathlib import Path

from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from src.runtime_sources import runtime_link_options
from tests.cli.std_modules import analyze, errors

IMPORTS = "import std.system.log as log\nfrom std.system.log import Format, Level, Logger\n\n"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    """Async code can use all of it."""
    source = IMPORTS + (
        "async fn main() -> None:\n"
        "    log.setup()\n"
        "    log.setup(level=Level.Warn, format=Format.Text, file='a')\n"
        "    log.debug('a')\n"
        "    log.info('a', {'b': 1, 'c': [1, 'x'], 'd': None})\n"
        "    log.warn('a', fields={'b': 1.5})\n"
        "    log.error('a')\n"
        "    let on: bool = log.enabled(Level.Debug)\n"
        "    let logger: Logger = log.with_fields({'a': true})\n"
        "    logger.debug('a')\n"
        "    logger.info('a')\n"
        "    logger.warn('a')\n"
        "    logger.error('a', {'b': 1})\n"
    )
    graph, analyses = analyze(tmp_path, source)
    options = runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))
    assert (options.environment, options.files) == (True, False)


def test_an_object_is_no_field(tmp_path: Path) -> None:
    source = f"{IMPORTS}from std.system.settings import Secret\n\nfn main() -> None:\n    log.info('a', {{'b': Secret('x')}})\n"
    assert "expects map[string, Json], got map[string, Secret]" in errors(tmp_path, source)
