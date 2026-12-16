"""Distributed call and member access lowering."""

from src.codegen.junctions.calls.closures import JunctionClosureCallsCodegenMixin
from src.codegen.junctions.calls.fields import JunctionFieldCallsCodegenMixin
from src.codegen.junctions.calls.functions import JunctionFunctionCallsCodegenMixin
from src.codegen.junctions.calls.methods import JunctionMethodCallsCodegenMixin
from src.codegen.junctions.calls.shared import JunctionCallSupportCodegenMixin


class JunctionCallsCodegenMixin(
    JunctionCallSupportCodegenMixin,
    JunctionMethodCallsCodegenMixin,
    JunctionFieldCallsCodegenMixin,
    JunctionClosureCallsCodegenMixin,
    JunctionFunctionCallsCodegenMixin,
):
    """Compose the lowering paths for calls and member access on junctions."""


__all__ = ["JunctionCallsCodegenMixin"]
