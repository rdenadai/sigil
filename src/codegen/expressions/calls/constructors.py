"""The parts of a class instance that its constructor call builds."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol
from src.analyzer.types import OptionType, SemanticType
from src.parser.schema import ASTNode, ASTType


class ConstructorCallsCodegenMixin:
    """Lowers the construction of an object."""

    def _emit_implicit_class_constructor(
        self, class_name: str, symbol: ClassSymbol, substitutions: dict[str, SemanticType]
    ) -> None:
        class_type = self._class_types[class_name]
        constructor = ir.Function(self.module, ir.FunctionType(class_type.as_pointer(), ()), name=f"{class_name}.new")
        state_names = (
            "_builder",
            "_locals",
            "_local_semantic_types",
            "_list_locals",
            "_set_locals",
            "_map_locals",
            "_class_locals",
            "_option_locals",
            "_expression_temporaries",
            "_closure_locals",
            "_loop_targets",
            "_is_constructor",
            "_is_main",
            "_current_class",
            "_current_return_type",
            "_type_substitutions",
        )
        missing = object()
        state = {name: getattr(self, name, missing) for name in state_names}
        self._builder = ir.IRBuilder(constructor.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._list_locals = []
        self._set_locals = []
        self._map_locals = []
        self._class_locals = []
        self._option_locals = []
        self._expression_temporaries = []
        self._closure_locals = {}
        self._loop_targets = []
        self._is_constructor = False
        self._is_main = False
        self._current_class = symbol.name
        self._current_return_type = symbol.type
        self._type_substitutions = substitutions
        try:
            instance = self._emit_empty_class_instance(class_name, class_type.as_pointer())
            self._drain_expression_temporaries()  # type: ignore[attr-defined]
            self._builder.ret(instance)
        finally:
            for name, value in state.items():
                if value is missing:
                    delattr(self, name)
                else:
                    setattr(self, name, value)

    def _emit_super_constructor_call(self, node: ASTNode) -> ir.Value:
        if not self._current_class:
            raise self._error("Cannot lower super outside a class")
        current_symbol = self._analysis["symbols"][self._current_class]
        if len(current_symbol.mro) < 2:
            raise self._error("Cannot lower super without a parent class")
        receiver = self._builder.load(self._locals["self"], name="self")
        owner_index = self._constructor_owner_index
        if owner_index is None:
            owner_index = 0
        next_index = owner_index + 1
        if next_index >= len(current_symbol.mro):
            return receiver
        # An omitted argument is left to the constructor that declares its default. This class may have
        # a parameter of the same name, whose value must not take its place.
        names = node.metadata.get("bound_argument_names", ())
        omitted = node.metadata.get("bound_argument_defaults", [False] * len(names))
        supplied = [index for index, default in enumerate(omitted) if not default]
        left_out = {name for name, default in zip(names, omitted, strict=False) if default}
        inherited = {name: value for name, value in self._constructor_values.items() if name not in left_out}
        bound = node.metadata.get("bound_arguments", ())
        if not supplied or node.metadata.get("evaluated_arguments"):  # The steps of an effectful constructor did it.
            values = {names[index]: bound[index] for index in supplied}
            self._emit_super_chain(node, next_index, {**inherited, **values})
            return receiver
        # Every argument has its value before the first parent runs, as in any other call.
        kinds = [
            self._substitute_type(node.metadata["bound_argument_types"][index], self._type_substitutions)  # type: ignore[attr-defined]
            for index in supplied
        ]
        arguments, temporaries = self._emit_call_arguments(  # type: ignore[attr-defined]
            node.children,
            [bound[index] for index in supplied],
            tuple(names[index] for index in supplied),
            argument_types=tuple(kinds),
            source_indices=[supplied.index(index) for index in node.metadata["bound_argument_source_indices"]],
        )
        previous_defaults = self._default_values
        self._default_values: dict[str, ir.Value] = dict(previous_defaults)
        placeholders = {}
        for index, argument, kind in zip(supplied, arguments, kinds, strict=True):
            if not any(value is argument for value, _ in temporaries):
                # A parent can assign another value to the variable that a later parent gets.
                argument = self._acquire_value(argument, kind)  # type: ignore[attr-defined]
                temporaries.append((argument, kind))
            # A `super` that runs in the chain has values of its own.
            placeholder = ASTNode(type=ASTType.IDENTIFIER, value=f"$super_{owner_index}_{index}")
            self._analysis["node_types"][self._keep_synthetic_node(placeholder)] = kind  # type: ignore[attr-defined]
            self._default_values[str(placeholder.value)] = argument
            placeholders[names[index]] = placeholder
        # A statement of a parent releases every tracked temporary at its end, and the arguments live longer.
        tracked, self._expression_temporaries = self._expression_temporaries, []
        try:
            self._emit_super_chain(node, next_index, {**inherited, **placeholders})
        finally:
            self._default_values = previous_defaults
            self._expression_temporaries = tracked
        self._release_call_temporaries(temporaries)  # type: ignore[attr-defined]
        return receiver

    def _emit_super_chain(self, node: ASTNode, next_index: int, values: dict) -> None:
        if "contract_call" in node.metadata:
            self._emit_contract_call(node)  # type: ignore[attr-defined]
        self._emit_constructor_chain(self._current_class, next_index, values)

    def _emit_empty_class_instance(self, class_name: str, llvm_type: ir.Type) -> ir.Value:
        """Allocate and initialize an empty class instance."""
        class_size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(llvm_type, None), [ir.Constant(ir.IntType(32), 1)]), ir.IntType(64)
        )
        raw = self._emit_malloc(class_size, "class_alloc")  # type: ignore[attr-defined]
        instance = self._builder.bitcast(raw, llvm_type, name="class")
        refcount = self._builder.gep(
            instance, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True
        )
        self._builder.store(ir.Constant(ir.IntType(64), 1), refcount)
        vtable_pointer = self._builder.gep(
            instance, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)], inbounds=True
        )
        self._builder.store(self._vtable_globals[class_name], vtable_pointer)
        class_id = self.module.globals.get("sigil_class_new_id") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(64), ()), name="sigil_class_new_id"
        )
        self._builder.store(
            self._builder.call(class_id, ()),
            self._builder.gep(
                instance, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)], inbounds=True
            ),
        )
        self._emit_object_begins(self._builder, instance, class_name)  # type: ignore[attr-defined]
        for field_name, field_type in self._class_field_types[class_name].items():
            if field_name not in self._class_defaults.get(class_name, {}) and not isinstance(field_type, OptionType):
                raise self._error(f"Class '{class_name}' has required field '{field_name}' but no constructor")
            self._store_field_default(instance, class_name, field_name, field_type)  # type: ignore[attr-defined]
        return instance


__all__ = ["ConstructorCallsCodegenMixin"]
