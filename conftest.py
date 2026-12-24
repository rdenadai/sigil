import os
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.comptime.runner import Runner
from src.lexer import Lexer
from src.parser import ASTNode, ASTType, Parser


NATIVE_TESTS = Path(__file__).parent / "tests/e2e"
# The folder where the native tests of one session keep the compiled C runtime. All xdist workers share it.
SESSION_RUNTIME_ENV = "SIGIL_TEST_RUNTIME"


def pytest_configure(config: pytest.Config) -> None:
    """Create the folder in the process that starts the workers; they inherit its environment."""
    if not hasattr(config, "workerinput"):
        folder = os.environ[SESSION_RUNTIME_ENV] = tempfile.mkdtemp(prefix="sigil-runtime-")
        # The compiler keeps its C runtime here, so no test reads or writes the cache of the user.
        os.environ["XDG_CACHE_HOME"] = str(Path(folder, "cache"))
        config.add_cleanup(lambda: shutil.rmtree(folder, ignore_errors=True))


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark every native test as ``e2e``, so that none of them runs with the fast tests."""
    for item in items:
        if item.path.is_relative_to(NATIVE_TESTS):
            item.add_marker(pytest.mark.e2e)


@pytest.fixture
def lex() -> Callable[[str], list[Any]]:
    def _lex(source: str) -> list[Any]:
        return Lexer(filename="test.sl", lines=source.splitlines()).tokenize()

    return _lex


@pytest.fixture
def parse(lex: Callable[[str], list[Any]]) -> Callable[[str], dict[str, Any]]:
    def _parse(source: str) -> dict[str, Any]:
        return Parser(lex(source)).parse()

    return _parse


def token_types(tokens: list[Any]) -> list[Any]:
    return [token.type for token in tokens]


def find_first(node: Any, target: ASTType) -> ASTNode | None:
    if node is None:
        return None
    if hasattr(node, "type"):
        if node.type == target:
            return node
        children = getattr(node, "children", None) or []
        for child in children:
            found = find_first(child, target)
            if found is not None:
                return found
        body = getattr(node, "body", None)
        if isinstance(body, list):
            for child in body:
                found = find_first(child, target)
                if found is not None:
                    return found
        return None
    if isinstance(node, dict):
        if node.get("type") == target:
            return node
        for child in node.get("children", []) or []:
            found = find_first(child, target)
            if found is not None:
                return found
        body = node.get("body")
        if isinstance(body, list):
            for child in body:
                found = find_first(child, target)
                if found is not None:
                    return found
    return None


def find_all(node: Any, target: ASTType) -> list[ASTNode]:
    results: list[ASTNode] = []

    def walk(n: Any) -> None:
        if n is None:
            return
        if hasattr(n, "type"):
            if n.type == target:
                results.append(n)
            for child in getattr(n, "children", None) or []:
                walk(child)
            body = getattr(n, "body", None)
            if isinstance(body, list):
                for child in body:
                    walk(child)
            return
        if isinstance(n, dict):
            if n.get("type") == target:
                results.append(n)
            for child in n.get("children", []) or []:
                walk(child)
            body = n.get("body")
            if isinstance(body, list):
                for child in body:
                    walk(child)

    walk(node)
    return results


@pytest.fixture(scope="session")
def comptime_folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A build folder with the C runtime library. The processes of a test run share it, so it is built once."""
    base = tmp_path_factory.getbasetemp()
    folder = (base.parent if "PYTEST_XDIST_WORKER" in os.environ else base) / "comptime"
    folder.mkdir(exist_ok=True)
    assert Runner(folder, check=False).runtime(matrices=True) is not None
    return folder


@pytest.fixture
def runner(comptime_folder: Path) -> Runner:
    return Runner(comptime_folder, check=False)
