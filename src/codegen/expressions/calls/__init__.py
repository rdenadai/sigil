"""Lowering of calls: their arguments, constructors, and member access."""

from src.codegen.expressions.calls.arguments import CallArgumentsCodegenMixin
from src.codegen.expressions.calls.constructors import ConstructorCallsCodegenMixin
from src.codegen.expressions.calls.members import MemberAccessCodegenMixin


class CallsCodegenMixin(MemberAccessCodegenMixin, ConstructorCallsCodegenMixin, CallArgumentsCodegenMixin):
    """Compose the lowering of calls."""


__all__ = ["CallsCodegenMixin"]
