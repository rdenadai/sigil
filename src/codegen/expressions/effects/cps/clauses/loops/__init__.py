"""Carry a handler clause's loop cursor across forwarded resumes."""

from .conditions import ClauseConditionLoopCPSCodegenMixin
from .iterables import ClauseIterableLoopCPSCodegenMixin

__all__ = ["ClauseLoopCPSCodegenMixin"]


class ClauseLoopCPSCodegenMixin(ClauseConditionLoopCPSCodegenMixin, ClauseIterableLoopCPSCodegenMixin):
    """Expose both clause loop forms at the handler flow's existing mixin slot."""
