"""Lowering of `extern 'C'` imports, variadic C calls, and C exports.

An import gets a wrapper with the Sigil calling convention under its codegen
name, so direct calls, calls through other modules and function values all
reach it. Each module defines the wrappers it uses, once its code is emitted:
an unused import must not make the linker look for its C function. A variadic
import has no single signature: each call lowers the C call in place. An export keeps its Sigil function and adds a C entry point
under its own name, which first runs the module initializers once.
"""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.c_symbols import COMPILER_C_FUNCTIONS
from src.analyzer.symbols import FunctionSymbol, module_initializer_name
from src.analyzer.types import BOOL, BYTE, INT8, INT64, NONE, STRING, FunctionType, PointerType, SemanticType
from src.parser.schema import ASTNode, ASTType

_POINTER = ir.IntType(8).as_pointer()
_SMALL = (ir.IntType(1), ir.IntType(8))
FFI_INIT = "sigil.ffi.init"
_LLVM_TYPES = {"void": ir.VoidType(), "pointer": _POINTER, "i32": ir.IntType(32), "i64": ir.IntType(64)}


def compiler_c_function(module: ir.Module, name: str) -> ir.Function:
    """Declare a C library function that generated code calls, with the one signature in COMPILER_C_FUNCTIONS."""
    function = module.globals.get(name)
    if isinstance(function, ir.Function):
        return function
    parameters, returns = COMPILER_C_FUNCTIONS[name]
    function_type = ir.FunctionType(_LLVM_TYPES[returns], [_LLVM_TYPES[parameter] for parameter in parameters])
    return ir.Function(module, function_type, name=name)


def _extension(semantic_type: SemanticType) -> str | None:
    """C widens these small integers to int in the caller; LLVM needs to know how."""
    if semantic_type in {BOOL, BYTE}:
        return "zeroext"
    if semantic_type == INT8:
        return "signext"
    return None


class ForeignFunctionCodegenMixin:
    def _c_function_type(self: Any, signature: FunctionType, variadic: bool = False) -> ir.FunctionType:
        # A string argument reaches C as a `char *`; every other boundary type keeps its Sigil representation.
        return ir.FunctionType(
            self._llvm_type(signature.returns),
            [_POINTER if parameter == STRING else self._llvm_type(parameter) for parameter in signature.parameters],
            var_arg=variadic,
        )

    def _c_function(self: Any, name: str, signature: FunctionType, variadic: bool = False) -> ir.Function:
        """Declare a C function once per module; the analyzer keeps every declaration of one symbol identical."""
        function = self.module.globals.get(name)
        if isinstance(function, ir.Function):
            return function
        function = ir.Function(self.module, self._c_function_type(signature, variadic), name=name)
        for argument, parameter in zip(function.args, signature.parameters, strict=True):
            if attribute := _extension(parameter):
                argument.add_attribute(attribute)
        if attribute := _extension(signature.returns):
            function.return_value.add_attribute(attribute)
        return function

    def _emit_pointer_member(
        self: Any, member: ASTNode, receiver: ir.Value, pointer: PointerType, arguments: list[ASTNode]
    ) -> ir.Value:
        """Read, write or move a C pointer inside `unsafe:`; the compiler trusts it, as C does."""
        address = self._builder.bitcast(receiver, self._llvm_type(pointer.target).as_pointer(), name="c_address")
        if member.value == "read":
            return self._builder.load(address, name="c_read")
        if member.value == "write":
            self._builder.store(self._emit_expression(arguments[0], pointer.target), address)
            return ir.Constant(ir.IntType(1), 0)
        count = self._emit_expression(arguments[0], INT64)
        moved = self._builder.gep(address, [count], name="c_offset")
        return self._builder.bitcast(moved, _POINTER, name="c_pointer")

    def _emit_c_pointer_constructor(self: Any, node: ASTNode) -> ir.Value:
        """`ptr[T]()` is null; `ptr[T](pointer)` is the same address, seen as another type."""
        if not node.children:
            return ir.Constant(_POINTER, None)
        return self._emit_expression(node.children[0])

    def _emit_c_callback(self: Any, node: ASTNode) -> ir.Value:
        """Pass a Sigil function to C: a C entry point that calls it without a closure environment."""
        callback, symbol = node.metadata["c_callback"]
        if symbol is None:
            self._emit_lambda(node)
            if node.metadata["effect_captures"]:
                # C passes no environment: a capture would read through a null pointer.
                raise self._error("A C callback lambda cannot capture values")
            target = node.metadata["effect_dispatch_function"]
        else:
            target = self.module.globals.get(symbol.codegen_name)
            if not isinstance(target, ir.Function):
                target = ir.Function(self.module, self._callable_function_type(symbol.type), name=symbol.codegen_name)
        name = f"{target.name}.c_callback"
        function = self.module.globals.get(name)
        if not isinstance(function, ir.Function):
            function = self._c_function(name, callback.signature)
            function.linkage = "internal"
            builder = ir.IRBuilder(function.append_basic_block("entry"))
            result = builder.call(target, [self._null_environment(), *function.args])
            if callback.signature.returns == NONE:
                builder.ret_void()
            else:
                builder.ret(result)
        return self._builder.bitcast(function, _POINTER, name="c_callback")

    def _emit_c_call(
        self: Any, symbol: FunctionSymbol, arguments: list[ir.Value], argument_types: tuple[SemanticType, ...]
    ) -> ir.Value:
        """Call a C import: each string argument becomes a temporary C string freed after the call."""
        signature = symbol.type
        assert symbol.c_function is not None and isinstance(signature, FunctionType)
        function = self._c_function(symbol.c_function.symbol, signature, symbol.c_function.variadic)
        to_cstring = self._runtime_function("sigil_ffi_cstring", _POINTER, _POINTER)
        temporaries = []
        values = []
        for value, argument_type in zip(arguments, argument_types, strict=True):
            if argument_type == STRING:
                value = self._builder.call(to_cstring, (value,), name="c_string_argument")
                temporaries.append(value)
            values.append(value)
        result = self._builder.call(function, values, name="" if signature.returns == NONE else "c_call")
        free = compiler_c_function(self.module, "free")
        for temporary in temporaries:
            self._builder.call(free, (temporary,))
        return result

    def _extend_native_arguments(self: Any) -> None:
        """Clear the upper bits of each `bool` and flag that goes to the C runtime.

        C reads a whole byte, and LLVM defines only the lowest bit of an `i1`: without the attribute, llc hands over the
        register as it is. No function of the runtime takes a signed `i8`.
        """
        for function in self.module.functions:
            if function.blocks or not function.name.startswith("sigil_") or function.name.startswith("sigil_module_"):
                continue
            for argument in function.args:
                if argument.type in _SMALL and "signext" not in argument.attributes:
                    argument.add_attribute("zeroext")

    def _runtime_function(self: Any, name: str, returns: ir.Type, *parameters: ir.Type) -> ir.Function:
        function = self.module.globals.get(name)
        if isinstance(function, ir.Function):
            return function
        return ir.Function(self.module, ir.FunctionType(returns, parameters), name=name)

    def _emit_c_import_wrappers(self: Any) -> None:
        """Define the wrapper of each fixed-arity import that this module's code calls or uses as a value.

        Modules that share an import each define its wrapper, so it is ``linkonce_odr``.
        """
        imports = self._c_imports
        if imports is None:
            imports = {
                symbol.codegen_name: symbol
                for node in self._ast.get("body", [])
                if node.type == ASTType.EXTERN_DECLARATION
                for symbol in [self._analysis["symbols"][node.value.name]]
            }
        for name, symbol in imports.items():
            function = self.module.globals.get(name)
            if symbol.c_function.variadic or not isinstance(function, ir.Function) or function.blocks:
                continue
            function.linkage = "linkonce_odr"
            builder = ir.IRBuilder(function.append_basic_block("entry"))
            previous = getattr(self, "_builder", None)
            self._builder = builder
            try:
                result = self._emit_c_call(symbol, list(function.args[1:]), symbol.type.parameters)
            finally:
                self._builder = previous
            if symbol.type.returns == NONE:
                builder.ret_void()
            else:
                builder.ret(result)

    def _emit_c_exports(self: Any) -> None:
        """Add the C entry point of each export, and the run-once initializer they share."""
        if self._ffi_init:
            self._emit_ffi_init()
        for node in self._ast.get("body", []):
            if node.type != ASTType.FUNCTION_DECLARATION:
                continue
            symbol = self._analysis["symbols"].get(node.value.name)
            if not isinstance(symbol, FunctionSymbol) or symbol.c_function is None or not symbol.c_function.export:
                continue
            signature = symbol.type
            assert isinstance(signature, FunctionType)
            function = self._c_function(symbol.c_function.symbol, signature)
            builder = ir.IRBuilder(function.append_basic_block("entry"))
            builder.call(self._runtime_function(FFI_INIT, ir.VoidType()), ())
            target = self.module.globals[symbol.codegen_name]
            result = builder.call(target, [self._null_environment(), *function.args])
            if signature.returns == NONE:
                builder.ret_void()
            else:
                builder.ret(result)

    def _emit_ffi_init(self: Any) -> None:
        """Run the module initializers once, from main or from the first call of an export."""
        done = ir.GlobalVariable(self.module, ir.IntType(1), name=f"{FFI_INIT}.done")
        done.initializer = ir.Constant(ir.IntType(1), 0)
        done.linkage = "internal"
        function = self._runtime_function(FFI_INIT, ir.VoidType())
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        run = function.append_basic_block("run")
        finished = function.append_basic_block("finished")
        builder.cbranch(builder.load(done), finished, run)
        builder.position_at_end(run)
        builder.store(ir.Constant(ir.IntType(1), 1), done)
        for module_name in self._module_initializers:
            builder.call(self._runtime_function(module_initializer_name(module_name), ir.VoidType()), ())
        builder.branch(finished)
        builder.position_at_end(finished)
        builder.ret_void()


__all__ = ["FFI_INIT", "ForeignFunctionCodegenMixin", "compiler_c_function"]
