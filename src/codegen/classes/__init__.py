"""Class layout, vtable, and method lowering mixin."""

from src.codegen.classes.layout import ClassLayoutMixin
from src.codegen.classes.methods import ClassMethodMixin
from src.codegen.classes.vtables import ClassVtableMixin


class ClassCodegenMixin(ClassLayoutMixin, ClassVtableMixin, ClassMethodMixin):
    """Lower class declarations: layouts, vtables, and methods."""


__all__ = ["ClassCodegenMixin"]
