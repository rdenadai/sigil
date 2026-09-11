"""LLVM IR code generator for the Sigil AST.

Currently a stub: creates an empty module with the native target triple.
Full AST-to-IR lowering is not yet implemented.
"""

from __future__ import annotations

from typing import Any

from llvmlite import binding, ir


class CodegenError(Exception):
    """Raised when LLVM IR generation fails."""


class CodeGenerator:
    """Generates an LLVM module from a Sigil AST.

    Attributes:
        module: The ``llvmlite.ir.Module`` being built.
    """

    def __init__(self, ast: dict[str, Any]):
        self._ast = ast
        self.module = ir.Module(name="sigil")

        binding.initialize()
        binding.initialize_native_target()
        binding.initialize_native_asmprinter()

        # Set the target triple for the module
        self.module.triple = binding.get_default_triple()

    def generate(self) -> str:
        """Returns the LLVM IR text for the module.

        The AST is not yet lowered; the result is an empty module with the
        correct target triple.
        """
        return str(self.module)
