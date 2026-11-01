from importlib import import_module

import pytest


@pytest.mark.parametrize(
    "module_name",
    ("tests.e2e.test_native_junctions", "tests.e2e.test_native_junction_edge_cases"),
)
def test_junction_native_modules_have_e2e_marker(module_name: str) -> None:
    module = import_module(module_name)
    markers = getattr(module, "pytestmark", ())
    if not isinstance(markers, (list, tuple)):
        markers = (markers,)

    assert any(getattr(marker, "name", None) == "e2e" for marker in markers)
