"""Property tests (SEP-054): tests with parameters, whose values the runner makes up."""

from src.properties.options import add_property_arguments, property_settings
from src.properties.process import CASE_SECONDS
from src.properties.runner import (
    DEFAULT_CASES,
    DEFAULT_SHRINKS,
    PropertyReport,
    PropertySettings,
    run_property,
)

__all__ = [
    "CASE_SECONDS",
    "DEFAULT_CASES",
    "DEFAULT_SHRINKS",
    "PropertyReport",
    "PropertySettings",
    "add_property_arguments",
    "property_settings",
    "run_property",
]
