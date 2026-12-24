"""Managed-value ownership statement lowering mixins."""

from src.codegen.statements.ownership.managed import ManagedValuesCodegenMixin
from src.codegen.statements.ownership.scopes import DISCARDED_EXPRESSIONS, OwnedScopesCodegenMixin
from src.codegen.statements.ownership.shared import SharedOwnershipCodegenMixin


class OwnershipCodegenMixin(OwnedScopesCodegenMixin, ManagedValuesCodegenMixin, SharedOwnershipCodegenMixin):
    """Compose the ownership of managed values."""


__all__ = ["DISCARDED_EXPRESSIONS", "OwnershipCodegenMixin"]
