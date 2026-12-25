"""Protocol fat values and dynamic witness-table lowering."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, EffectSymbol, ProtocolSymbol, RecordSymbol, protocol_implementation
from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    INT32,
    NONE,
    ClassType,
    GenericType,
    OptionType,
    ProtocolType,
    RecordType,
    SemanticType,
    TypeParameterType,
)
from src.codegen.record_cells import RecordCellType
from src.parser.schema import ASTNode, ASTType
from src.codegen.protocol_parents import ProtocolParentCodegenMixin, uses_self_argument

# A protocol, the layout of a class or record, and the arguments of the protocol.
type _WitnessKey = tuple[str, str, str]


class Witnesses:
    """The witness of each class and record that a module can see, for each of its protocols.

    A module converts few of them, so a witness gets its functions only when some code refers to it.
    """

    def __init__(self) -> None:
        self._known: dict[_WitnessKey, ir.GlobalVariable] = {}
        self._contents: dict[_WitnessKey, Callable[[], list[ir.Value]]] = {}
        self._wanted: list[_WitnessKey] = []

    def declare(self, key: _WitnessKey, witness: ir.GlobalVariable, contents: Callable[[], list[ir.Value]]) -> None:
        self._known[key] = witness
        self._contents[key] = contents

    def __contains__(self, key: object) -> bool:
        return key in self._known

    def get(self, key: _WitnessKey, *, any_arguments: bool = False) -> ir.GlobalVariable | None:
        """Return a witness for code that refers to it. `any_arguments` also takes the only one with other arguments."""
        if key not in self._known and any_arguments:
            matches = [known for known in self._known if known[:2] == key[:2]]
            key = matches[0] if len(matches) == 1 else key
        if key not in self._known:
            return None
        self._wanted.append(key)
        return self._known[key]

    def finish(self, module: ir.Module) -> None:
        """Fill the witnesses that something refers to, also those that others need, and drop the rest."""
        while self._wanted:
            key = self._wanted.pop()
            if (contents := self._contents.pop(key, None)) is not None:
                witness = self._known[key]
                witness.initializer = ir.Constant(witness.value_type, contents())
        for key in self._contents:
            del module.globals[self._known[key].name]


class ProtocolCodegenMixin(ProtocolParentCodegenMixin):
    def _declare_protocol_types(self) -> None:
        self._protocol_types: dict[str, ir.IdentifiedStructType] = {}
        self._protocol_witness_types: dict[str, ir.IdentifiedStructType] = {}
        self._protocol_slots: dict[str, dict[str, int]] = {}
        self._witnesses = Witnesses()
        byte_pointer = ir.IntType(8).as_pointer()
        # A value may have a protocol type that this module never names, such as the result of `shapes.make()`.
        self._protocols: dict[str, ProtocolSymbol] = {
            **self._analysis.get("module_protocol_symbols", {}),
            **{
                symbol.type.name: symbol
                for symbol in self._analysis["symbols"].values()
                if isinstance(symbol, ProtocolSymbol)
            },
        }
        for protocol_name, symbol in self._protocols.items():
            if symbol.is_bound_only:
                continue
            witness_type = self.module.context.get_identified_type(f"sigil.witness.{protocol_name}")
            protocol_type = self.module.context.get_identified_type(f"sigil.protocol.{protocol_name}")
            members = list(symbol.methods) + [name for name in symbol.attributes for _ in (0, 1)]
            if witness_type.is_opaque:
                # Members, the parents, the text writer if the program shows the values, then freeze, type tag,
                # equal, snapshot and hash; see _emit_protocol_type_ops.
                parents = len(self._protocol_ancestors(symbol.type)) if symbol.parents else 0
                witness_type.set_body(*([byte_pointer] * (len(members) + parents + self._shows_text(symbol) + 5)))  # type: ignore[attr-defined]
            if protocol_type.is_opaque:
                protocol_type.set_body(byte_pointer, witness_type.as_pointer())
            self._protocol_types[protocol_name] = protocol_type
            self._protocol_witness_types[protocol_name] = witness_type
            self._protocol_slots[protocol_name] = {
                **{name: index for index, name in enumerate(symbol.methods)},
                **{
                    f"{name}.{operation}": len(symbol.methods) + index * 2 + offset
                    for index, name in enumerate(symbol.attributes)
                    for operation, offset in (("read", 0), ("write", 1))
                },
            }
        for layout_name, record_type in self._record_types.items():
            vtable_type = self.module.context.get_identified_type(f"sigil.record.vtable.{layout_name}")
            if vtable_type.is_opaque:
                vtable_type.set_body(ir.IntType(8).as_pointer())
            box_type = self.module.context.get_identified_type(f"sigil.record.box.{layout_name}")
            if box_type.is_opaque:
                box_type.set_body(ir.IntType(64), vtable_type.as_pointer(), record_type)
            vtable = ir.GlobalVariable(self.module, vtable_type, name=f"sigil.record.vtable.{layout_name}")
            vtable.global_constant = True
            vtable.linkage = "internal"
            self._record_box_types[layout_name] = box_type
            self._record_box_vtables[layout_name] = vtable

    def _protocol_llvm_type(self, semantic_type: object) -> ir.Type:
        protocol = semantic_type if isinstance(semantic_type, ProtocolType) else semantic_type.base
        protocol_type = self._protocol_types.get(protocol.name)
        if protocol_type is None:
            raise self._error(f"Unknown protocol '{protocol.name}' in codegen")
        return protocol_type

    @staticmethod
    def _protocol_codegen_name(protocol: ProtocolSymbol) -> str:
        return protocol.codegen_name or protocol.name

    def _protocol_value_type(self, semantic_type: object) -> bool:
        return isinstance(semantic_type, ProtocolType) or (
            isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ProtocolType)
        )

    def _protocol_global_name(self, semantic_type: object) -> str:
        protocol = semantic_type if isinstance(semantic_type, ProtocolType) else semantic_type.base
        return protocol.name

    @staticmethod
    def _protocol_instance_key(semantic_type: object) -> str:
        if not isinstance(semantic_type, GenericType) or not (
            semantic_type.arguments or semantic_type.associated_bindings
        ):
            return ""
        bindings = ",".join(f"{name}={value}" for name, value in semantic_type.associated_bindings)
        return f"{semantic_type}|{bindings}" if bindings else str(semantic_type)

    def _emit_class_protocol_snapshot(self, class_name: str) -> ir.Function:
        name = f"sigil.protocol.snapshot.{class_name}"
        existing = self.module.globals.get(name)
        if isinstance(existing, ir.Function):
            return existing
        pointer = ir.IntType(8).as_pointer()
        function = ir.Function(self.module, ir.FunctionType(pointer, (pointer,)), name=name)
        if self._module_name is not None:
            function.linkage = "internal"
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        class_type = self._llvm_type(ClassType(class_name))
        source = builder.alloca(class_type)
        destination = builder.alloca(class_type)
        builder.store(builder.bitcast(function.args[0], class_type), source)
        callbacks = self._emit_type_ops_callbacks(ClassType(class_name))
        builder.call(callbacks[0], (builder.bitcast(destination, pointer), builder.bitcast(source, pointer)))
        builder.ret(builder.bitcast(builder.load(destination), pointer))
        return function

    def _emit_protocol_identity(self, layout_name: str) -> ir.Function:
        """Return a class object's identity; it is also the hash of a class behind a protocol."""
        name = f"sigil.protocol.identity.{layout_name}"
        existing = self.module.globals.get(name)
        if isinstance(existing, ir.Function):
            return existing
        pointer = ir.IntType(8).as_pointer()
        function = ir.Function(self.module, ir.FunctionType(ir.IntType(64), (pointer,)), name=name)
        if self._module_name is not None:
            function.linkage = "internal"
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        object_pointer = builder.bitcast(function.args[0], self._class_types[layout_name].as_pointer())
        identity = builder.gep(object_pointer, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)])
        builder.ret(builder.load(identity))
        return function

    def _emit_record_protocol_snapshot(self, layout_name: str) -> ir.Function:
        name = f"sigil.protocol.snapshot.{layout_name}"
        existing = self.module.globals.get(name)
        if isinstance(existing, ir.Function):
            return existing
        pointer = ir.IntType(8).as_pointer()
        function = ir.Function(self.module, ir.FunctionType(pointer, (pointer,)), name=name)
        if self._module_name is not None:
            function.linkage = "internal"
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        retain = self.module.globals.get("sigil_class_retain") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_class_retain"
        )
        builder.call(retain, (function.args[0],))
        builder.ret(function.args[0])
        return function

    def _declare_protocol_witnesses(self) -> None:
        """Declare every class witness before class bodies, which may convert a class to a protocol."""
        declared_symbols = {
            id(symbol)
            for node in self._ast.get("body", [])
            if node.type == ASTType.CLASS_DECLARATION
            if isinstance((symbol := self._analysis["symbols"].get(node.value)), ClassSymbol)
        }
        classes = [
            (
                symbol.name,
                symbol,
                symbol.codegen_name or symbol.name,
                self._class_specializations(alias) if symbol.type_parameters else [()],
            )
            for alias, symbol in self._analysis_class_symbols()
            if id(symbol) not in declared_symbols and not symbol.is_abstract
        ]
        for node in self._ast.get("body", []):
            if node.type != ASTType.CLASS_DECLARATION:
                continue
            source_class_name = str(node.value)
            class_symbol = self._analysis["symbols"].get(source_class_name)
            if not isinstance(class_symbol, ClassSymbol):
                continue
            class_name = class_symbol.codegen_name or source_class_name
            class_specializations = (
                self._class_specializations(source_class_name) if class_symbol.type_parameters else [()]  # type: ignore[attr-defined]
            )
            classes.append((source_class_name, class_symbol, class_name, class_specializations))
        for source_class_name, class_symbol, class_name, class_specializations in classes:
            for type_arguments in class_specializations:
                class_bindings: dict[str, SemanticType] = dict(
                    zip(class_symbol.type_parameters, type_arguments, strict=True)
                )
                specialized_class_name = (
                    self._specialized_class_name(class_name, type_arguments) if type_arguments else class_name
                )
                for protocol_name in class_symbol.protocol_implementations:
                    protocol = self._protocols[protocol_name]
                    implementation_type = protocol_implementation(class_symbol, protocol_name, type_arguments)
                    if implementation_type is None:
                        continue
                    implementation_type = self._substitute_type(implementation_type, class_bindings)
                    instance_key = self._protocol_instance_key(implementation_type)
                    witness_type = self._protocol_witness_types[protocol_name]
                    global_name = f"sigil.witness.{protocol_name}.{specialized_class_name}.{instance_key}"
                    global_value = self.module.globals.get(global_name)
                    if not isinstance(global_value, ir.GlobalVariable):
                        global_value = ir.GlobalVariable(self.module, witness_type, name=global_name)
                    global_value.global_constant = True
                    # The address tells whether two values have one class, so every module must see the same one.
                    global_value.linkage = "linkonce_odr" if uses_self_argument(protocol) else "internal"
                    contents = partial(
                        self._class_witness_values, specialized_class_name, class_symbol, protocol, implementation_type
                    )
                    self._witnesses.declare(
                        (protocol_name, specialized_class_name, instance_key), global_value, contents
                    )

    def _class_witness_values(
        self, class_name: str, class_symbol: ClassSymbol, protocol: ProtocolSymbol, implementation_type: SemanticType
    ) -> list[ir.Value]:
        values: list[ir.Value] = []
        for method_name, method in protocol.methods.items():
            values.append(
                self._protocol_method_adapter(
                    class_name, class_symbol, protocol, method_name, method, implementation_type
                )
            )
        for field_name, field in protocol.attributes.items():
            for write in (False, True):
                values.append(
                    self._emit_protocol_field_adapter(
                        class_name, class_symbol, protocol, field_name, field.type, write, implementation_type
                    )
                )
        values.extend(self._parent_witnesses(protocol, implementation_type, class_name))
        if self._shows_text(protocol):  # type: ignore[attr-defined]
            writer = self._object_text_writer(class_name, class_symbol.type)  # type: ignore[attr-defined]
            values.append(writer.bitcast(ir.IntType(8).as_pointer()))
        class_freeze = self._emit_type_ops_callbacks(ClassType(class_name))[3]  # type: ignore[attr-defined]
        values.append(class_freeze.bitcast(ir.IntType(8).as_pointer()))
        root = self._equality_layout(class_name)  # type: ignore[attr-defined]
        if root is None:
            tag = ir.Constant(ir.IntType(8).as_pointer(), None)
            equal = self._emit_class_protocol_equal(class_name)  # type: ignore[attr-defined]
            hash_function = self._emit_protocol_identity(class_name)
        else:
            tag, equal, hash_function = self._emit_object_equality(root)  # type: ignore[attr-defined]
        values.append(tag)
        values.append(equal.bitcast(ir.IntType(8).as_pointer()))
        values.append(self._emit_class_protocol_snapshot(class_name).bitcast(ir.IntType(8).as_pointer()))
        values.append(hash_function.bitcast(ir.IntType(8).as_pointer()))
        return values

    def _record_names_in_types(self) -> set[str]:
        """Return the records in the types of this module, also those that it does not name."""
        kinds = {id(kind): kind for kind in self._analysis["node_types"].values()}
        parts = (part for kind in kinds.values() for part in component_types(kind))
        return {part.name for part in parts if isinstance(part, RecordType)}

    def _declare_record_protocol_witnesses(self) -> None:
        named = {
            symbol.codegen_name or name: symbol
            for name, symbol in self._analysis["symbols"].items()
            if isinstance(symbol, RecordSymbol)
        }
        # A module can convert a record that it does not name, such as the error of a function of std.
        others = {
            name: symbol
            for name, symbol in self._analysis.get("module_record_symbols", {}).items()
            if symbol.protocol_implementations and name not in named
        }
        used = self._record_names_in_types() if others else set()
        own = {getattr(symbol.type, "name", None) for symbol in self._analysis["symbols"].values()} if others else set()
        for record_name, symbol in (named | others).items():
            layouts = [name for name in self._record_types if name == record_name or name.startswith(f"{record_name}.")]
            for layout_name in layouts:
                arguments = self._record_arguments[layout_name]  # type: ignore[attr-defined]
                bindings: dict[str, SemanticType] = dict(zip(symbol.type_parameters, arguments, strict=True))
                for protocol_name in symbol.protocol_implementations:
                    protocol = self._protocols[protocol_name]
                    if record_name in others and record_name not in used and protocol_name not in own:
                        continue  # Another module makes that conversion.
                    implementation = protocol_implementation(symbol, protocol_name, arguments)
                    if implementation is None:
                        continue
                    implementation = self._substitute_type(implementation, bindings)
                    instance_key = self._protocol_instance_key(implementation)
                    witness_type = self._protocol_witness_types[protocol_name]
                    global_value = ir.GlobalVariable(
                        self.module,
                        witness_type,
                        name=f"sigil.witness.{protocol_name}.{layout_name}.{instance_key}",
                    )
                    global_value.global_constant = True
                    global_value.linkage = "internal"
                    record_type = GenericType(symbol.type, arguments) if arguments else symbol.type
                    contents = partial(
                        self._record_witness_values, layout_name, record_type, protocol, implementation, global_value
                    )
                    self._witnesses.declare((protocol_name, layout_name, instance_key), global_value, contents)

    def _record_witness_values(
        self,
        layout_name: str,
        record_type: SemanticType,
        protocol: ProtocolSymbol,
        implementation: SemanticType,
        witness: ir.GlobalVariable,
    ) -> list[ir.Value]:
        pointer = ir.IntType(8).as_pointer()
        # The analyzer lets a record conform to a method only when the compiler provides it.
        values = [
            self._emit_text_adapter(protocol, layout_name, record_type)  # type: ignore[attr-defined]
            if method == "to_string"
            else self._emit_record_clone_adapter(protocol, layout_name, record_type, witness)  # type: ignore[attr-defined]
            if method == "clone"
            else self._emit_record_equality_adapter(protocol, layout_name, record_type, method)  # type: ignore[attr-defined]
            for method in protocol.methods
        ]
        for field_name, field in protocol.attributes.items():
            for write in (False, True):
                values.append(
                    self._emit_record_protocol_field_adapter(
                        layout_name, protocol, field_name, field.type, write, implementation
                    )
                )
        values.extend(self._parent_witnesses(protocol, implementation, layout_name))
        if self._shows_text(protocol):  # type: ignore[attr-defined]
            values.append(self._object_text_writer(layout_name, record_type).bitcast(pointer))  # type: ignore[attr-defined]
        # A boxed record never changes, and other owners can share it.
        unchanged = self._emit_type_ops_callbacks(INT32)[3]  # type: ignore[attr-defined]
        tag, equal, hash_function = self._emit_record_protocol_equality(layout_name, record_type)  # type: ignore[attr-defined]
        values.extend((unchanged.bitcast(pointer), tag, equal))
        values.append(self._emit_record_protocol_snapshot(layout_name).bitcast(pointer))
        values.append(hash_function)
        return values

    def _emit_record_protocol_field_adapter(
        self, layout_name, protocol, field_name, field_type, write, implementation_type
    ):
        bindings = {}
        if isinstance(implementation_type, GenericType):
            bindings.update(dict(zip(protocol.type_parameters, implementation_type.arguments, strict=True)))
            bindings.update(dict(implementation_type.associated_bindings))
        field_type = self._substitute_type(field_type, bindings)
        llvm_field_type = self._result_payload_llvm_type(field_type)
        parameters = [ir.IntType(8).as_pointer()]
        return_type = ir.VoidType() if write else llvm_field_type
        if write:
            parameters.append(llvm_field_type)
        suffix = "write" if write else "read"
        adapter = ir.Function(
            self.module,
            ir.FunctionType(return_type, parameters),
            name=f"sigil.protocol.{self._protocol_codegen_name(protocol)}.{layout_name}.{field_name}.{suffix}",
        )
        if self._module_name is not None:
            adapter.linkage = "internal"
        builder = ir.IRBuilder(adapter.append_basic_block("entry"))
        box = self._record_box_types[layout_name]
        receiver = builder.bitcast(adapter.args[0], box.as_pointer())
        index = self._record_fields[layout_name].get(field_name)
        if index is None:
            raise self._error(f"Missing protocol field '{layout_name}.{field_name}'")
        pointer = builder.gep(
            receiver,
            [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2), ir.Constant(ir.IntType(32), index)],
        )
        stored = self._stored_field_type(self._record_field_types[layout_name][field_name])
        if isinstance(stored, RecordCellType):
            pointer = self._cell_content_at(builder, pointer, stored)
        if write:
            builder.branch(self._trap_target("protocol_field_write", builder))
        else:
            builder.ret(builder.load(pointer, name="record_protocol_field"))
        return adapter.bitcast(ir.IntType(8).as_pointer())

    def _ensure_record_box_vtable(self, layout_name: str) -> None:
        vtable = self._record_box_vtables[layout_name]
        if vtable.initializer is not None:
            return
        function = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
            name=f"sigil.record.{layout_name}.destroy",
        )
        if self._module_name is not None:  # type: ignore[attr-defined]
            function.linkage = "internal"
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        box = builder.bitcast(function.args[0], self._record_box_types[layout_name].as_pointer())
        payload = builder.load(builder.gep(box, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)]))
        previous = self._builder
        self._builder = builder
        try:
            for _, index, field_type in self._stored_fields(layout_name):  # type: ignore[attr-defined]
                self._release_managed(builder.extract_value(payload, index), field_type)
        finally:
            self._builder = previous
        builder.ret_void()
        vtable.initializer = ir.Constant(vtable.type.pointee, [function.bitcast(ir.IntType(8).as_pointer())])

    def _box_record_value(self, value, layout_name: str, node: ASTNode):
        self._ensure_record_box_vtable(layout_name)
        box_type = self._record_box_types[layout_name]
        size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(box_type.as_pointer(), None), [ir.Constant(ir.IntType(32), 1)]),
            ir.IntType(64),
        )
        allocation = self._emit_malloc(size, "record_box")  # type: ignore[attr-defined]
        box = self._builder.bitcast(allocation, box_type.as_pointer())
        self._builder.store(
            ir.Constant(ir.IntType(64), 1),
            self._builder.gep(box, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)]),
        )
        self._builder.store(
            self._record_box_vtables[layout_name],
            self._builder.gep(box, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)]),
        )
        if self._operand_is_borrowed(node):
            for _, index, field_type in self._stored_fields(layout_name):  # type: ignore[attr-defined]
                self._retain_managed(self._builder.extract_value(value, index), field_type)
        payload_pointer = self._builder.gep(box, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 2)])
        self._builder.store(value, payload_pointer)
        return self._builder.bitcast(box, ir.IntType(8).as_pointer())

    def _protocol_dispatch_target(self, builder, receiver, class_name, method_name, effectful, function):
        """Return the receiver's vtable entry for an overridable method, so a subclass value runs its override."""
        slot_key = f"{method_name}$effect" if effectful else method_name
        slot = self._vtable_slots.get(class_name, {}).get(slot_key)
        if slot is None:
            return function
        return self._virtual_method(builder, receiver, slot_key, slot, function.function_type)

    def _virtual_method(self, builder, receiver, slot_key: str, slot: int, signature: ir.FunctionType) -> ir.Value:
        """Load the method that the class of the receiver has for a slot of its static class."""
        pointer = ir.IntType(8).as_pointer()
        vtable = builder.load(
            builder.gep(receiver, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)], inbounds=True),
            name="vtable",
        )
        lookup = self.module.globals.get("sigil_vtable_lookup") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer.as_pointer(), pointer, ir.IntType(64))),
            name="sigil_vtable_lookup",
        )
        method = builder.call(
            lookup,
            (
                builder.bitcast(vtable, pointer.as_pointer()),
                self._vtable_method_key(slot_key),  # type: ignore[attr-defined]
                ir.Constant(ir.IntType(64), slot),
            ),
        )
        return builder.bitcast(method, signature.as_pointer(), name="virtual_method")

    def _protocol_method_adapter(self, class_name, class_symbol, protocol, method_name, method, implementation_type):
        bindings = (
            dict(zip(protocol.type_parameters, implementation_type.arguments, strict=True))
            if isinstance(implementation_type, GenericType)
            else {}
        )
        if isinstance(implementation_type, GenericType):
            bindings.update(dict(implementation_type.associated_bindings))
        signature = self._substitute_type(method.type, bindings)
        if not signature.parameters or not isinstance(signature.parameters[0], TypeParameterType):
            raise self._error(f"Protocol method '{protocol.name}.{method_name}' must declare Self")
        source_class_name = self._class_source_name(class_name)
        owner_name, implementation_owner_symbol = next(
            (
                (owner_name, owner)
                for owner_name in (source_class_name, *class_symbol.mro[1:])
                if (owner := self._class_mro_symbol(class_symbol, owner_name)) is not None
                and method_name in owner.methods
            ),
            (source_class_name, None),
        )
        implementation = (
            implementation_owner_symbol.methods[method_name] if implementation_owner_symbol is not None else None
        )
        if implementation is None and method_name == "to_string":
            return self._emit_text_adapter(protocol, class_name, class_symbol.type)  # type: ignore[attr-defined]
        if implementation is None:
            raise self._error(f"Missing protocol method '{class_name}.{method_name}'")
        implementation_owner = (
            self._owner_layout_name(class_name, owner_name, implementation_owner_symbol)
            if implementation_owner_symbol is not None
            else source_class_name
        )
        parameter_types = tuple(
            self._protocol_llvm_type(protocol.type)
            if isinstance(parameter, TypeParameterType)
            else self._result_payload_llvm_type(parameter)
            for parameter in signature.parameters[1:]
        )
        return_type = self._protocol_return_llvm_type(signature.returns, protocol.type)
        returns_self = isinstance(signature.returns, TypeParameterType) or (
            isinstance(signature.returns, OptionType) and isinstance(signature.returns.inner, TypeParameterType)
        )
        if signature.effects - {"Blocking"}:
            return_type = (
                ir.LiteralStructType((ir.IntType(8), return_type, ir.IntType(8).as_pointer()))
                if returns_self
                else self._effect_outcome_type(signature.returns)
            )
        adapter_type = ir.FunctionType(
            return_type,
            [ir.IntType(8).as_pointer(), *parameter_types],
        )
        adapter = ir.Function(
            self.module,
            adapter_type,
            name=f"sigil.protocol.{self._protocol_codegen_name(protocol)}.{class_name}.{method_name}",
        )
        if self._module_name is not None:
            adapter.linkage = "internal"
        builder = ir.IRBuilder(adapter.append_basic_block("entry"))
        function_name = f"{class_name}.{method_name}"
        function = self.module.globals.get(function_name)
        if not isinstance(function, ir.Function) and implementation_owner != source_class_name:
            function_name = self._cooperative_method_name(class_name, owner_name, method_name)
            function = self.module.globals.get(function_name)
            if not isinstance(function, ir.Function):
                function_name = f"{implementation_owner}.{method_name}"
                function = self.module.globals.get(function_name)
        if not isinstance(function, ir.Function):
            raise self._error(f"Missing protocol implementation '{class_name}.{method_name}'")
        implementation_class_type = self._class_types[
            class_name if function_name.startswith(f"{class_name}.") else implementation_owner
        ]
        receiver = builder.bitcast(adapter.args[0], implementation_class_type.as_pointer(), name="protocol_receiver")
        call_arguments = []
        expected_witness = self._witnesses.get(
            (self._protocol_codegen_name(protocol), class_name, self._protocol_instance_key(implementation_type))
        )
        for index, parameter in enumerate(signature.parameters[1:], start=1):
            argument = adapter.args[index]
            if isinstance(parameter, TypeParameterType):
                other_witness = builder.extract_value(argument, 1, name="self_witness")
                mismatch = builder.icmp_unsigned("!=", other_witness, expected_witness, name="self_mismatch")
                continue_block = adapter.append_basic_block(f"after_self_check_{index}")
                builder.cbranch(mismatch, self._trap_target("self_mismatch", builder), continue_block)
                builder.position_at_end(continue_block)
                call_arguments.append(
                    # An inherited method takes its own class here.
                    builder.bitcast(builder.extract_value(argument, 0), function.function_type.args[index])
                )
            else:
                call_arguments.append(argument)
        effectful = bool(implementation.type.effects - {"Blocking"})
        target = self._protocol_dispatch_target(builder, receiver, class_name, method_name, effectful, function)
        result = builder.call(target, [receiver, *call_arguments], name="protocol_method")
        if returns_self and implementation.type.effects - {"Blocking"}:
            pointer = ir.IntType(8).as_pointer()
            converter = ir.Function(
                self.module,
                ir.FunctionType(return_type, (pointer, result.type.elements[1])),
                name=f".sigil.protocol.result.{len(self.module.globals)}",
            )
            converter.linkage = "private"
            converted_builder = ir.IRBuilder(converter.append_basic_block("entry"))
            converted = self._protocol_from_class_result(
                converted_builder, converter.args[1], expected_witness, protocol, signature.returns
            )
            converted_builder.ret(converted_builder.insert_value(ir.Constant(return_type, None), converted, 1))
            layouts = {}
            for effect_name in sorted(implementation.type.effects - {"Blocking"}):
                effect = self._effect_symbol(effect_name)
                if not isinstance(effect, EffectSymbol):
                    raise self._error(f"Unknown effect '{effect_name}' in protocol implementation")
                for operation, (parameters, returned) in effect.operations.items():
                    layouts[(effect_name, operation)] = (parameters, returned)
            previous_builder = self._builder
            self._builder = builder
            try:
                result = self._emit_cps_clause_select(
                    result, ir.Constant(pointer, None), converter, layouts, abort_continuation=converter
                )
            finally:
                self._builder = previous_builder
        elif returns_self:
            result = self._protocol_from_class_result(builder, result, expected_witness, protocol, signature.returns)
        if signature.effects - {"Blocking"} and result.type != return_type:
            if not returns_self and result.type != self._llvm_type(signature.returns):
                raise self._error(f"Protocol method '{protocol.name}.{method_name}' has incompatible effect ABI")
            outcome = builder.insert_value(ir.Constant(return_type, None), ir.Constant(ir.IntType(8), 0), 0)
            if signature.returns == NONE:
                result = ir.Constant(ir.IntType(8), 0)
            result = builder.insert_value(outcome, result, 1)
        if isinstance(result.type, ir.VoidType):
            builder.ret_void()
        else:
            builder.ret(result)
        return adapter.bitcast(ir.IntType(8).as_pointer())

    def _protocol_return_llvm_type(self, semantic_type, protocol_type):
        if isinstance(semantic_type, TypeParameterType):
            return self._protocol_llvm_type(protocol_type)
        if isinstance(semantic_type, OptionType):
            if semantic_type.inner == NONE:
                return self._llvm_type(semantic_type)
            return ir.LiteralStructType(
                [ir.IntType(1), self._protocol_return_llvm_type(semantic_type.inner, protocol_type)]
            )
        return self._llvm_type(semantic_type)

    def _protocol_from_class_result(self, builder, value, witness, protocol, semantic_type):
        if isinstance(semantic_type, TypeParameterType):
            result = ir.Constant(self._protocol_llvm_type(protocol.type), None)
            result = builder.insert_value(result, builder.bitcast(value, ir.IntType(8).as_pointer()), 0)
            return builder.insert_value(result, witness, 1)
        if isinstance(semantic_type, OptionType) and isinstance(semantic_type.inner, TypeParameterType):
            payload = builder.extract_value(value, 1, name="protocol_option_payload")
            protocol_payload = self._protocol_from_class_result(
                builder, payload, witness, protocol, semantic_type.inner
            )
            result = ir.Constant(self._protocol_return_llvm_type(semantic_type, protocol.type), None)
            result = builder.insert_value(result, builder.extract_value(value, 0), 0)
            return builder.insert_value(result, protocol_payload, 1)
        raise self._error(f"Unsupported nested protocol return type '{semantic_type}'")

    def _emit_protocol_field_adapter(
        self, class_name, class_symbol, protocol, field_name, field_type, write, implementation_type
    ):
        bindings = (
            dict(zip(protocol.type_parameters, implementation_type.arguments, strict=True))
            if isinstance(implementation_type, GenericType)
            else {}
        )
        if isinstance(implementation_type, GenericType):
            bindings.update(dict(implementation_type.associated_bindings))
        field_type = self._substitute_type(field_type, bindings)
        llvm_field_type = self._result_payload_llvm_type(field_type)
        parameters = [ir.IntType(8).as_pointer()]
        return_type = ir.VoidType() if write else llvm_field_type
        if write:
            parameters.append(llvm_field_type)
        adapter = ir.Function(
            self.module,
            ir.FunctionType(return_type, parameters),
            name=(
                f"sigil.protocol.{self._protocol_codegen_name(protocol)}.{class_name}.{field_name}."
                f"{'write' if write else 'read'}"
            ),
        )
        if self._module_name is not None:
            adapter.linkage = "internal"
        builder = ir.IRBuilder(adapter.append_basic_block("entry"))
        receiver = builder.bitcast(
            adapter.args[0], self._class_types[class_name].as_pointer(), name="protocol_receiver"
        )
        if field_name not in self._class_fields[class_name]:
            raise self._error(f"Missing protocol field '{class_name}.{field_name}'")
        pointer = self._object_field_pointer(receiver, class_name, field_name, builder)
        if write:
            missing_builder = object()
            previous_builder = getattr(self, "_builder", missing_builder)
            self._builder = builder
            try:
                self._refuse_frozen_object(adapter.args[0], builder, adapter=True)
                if self._type_ops_contains_complex(field_type):
                    value = self._acquire_value(adapter.args[1], field_type)
                    self._release_typeops_value(
                        builder.load(pointer, name="protocol_field_to_release"), field_type, builder
                    )
                    builder.store(value, pointer)
                else:
                    self._retain_managed(adapter.args[1], field_type)
                    self._release_managed(builder.load(pointer, name="protocol_field_to_release"), field_type)
                    builder.store(adapter.args[1], pointer)
            finally:
                if previous_builder is missing_builder:
                    del self._builder
                else:
                    self._builder = previous_builder
            builder.ret_void()
        else:
            builder.ret(builder.load(pointer, name="protocol_field"))
        return adapter.bitcast(ir.IntType(8).as_pointer())

    def _emit_protocol_value(self, node: ASTNode, protocol_type: object) -> ir.Value:
        # Generic specializations share this node, so ownership marked for a boxed record must not reach a class.
        node.metadata.pop("owned_typeops_result", None)
        actual_type = self._analysis["node_types"].get(id(node))
        if actual_type is not None and self._type_substitutions:
            actual_type = self._substitute_type(actual_type, self._type_substitutions)
        if isinstance(actual_type, RecordType) or (
            isinstance(actual_type, GenericType) and isinstance(actual_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(actual_type)
            borrowed = self._operand_is_borrowed(node)  # type: ignore[attr-defined]
            value = self._emit_expression(node, actual_type)
            data = self._box_record_value(value, layout_name, node)
            witness = self._witnesses.get(
                (self._protocol_global_name(protocol_type), layout_name, self._protocol_instance_key(protocol_type))
            )
            if witness is None:
                raise self._error(
                    f"Record '{layout_name}' has no witness for protocol '{self._protocol_global_name(protocol_type)}'"
                )
            result = ir.Constant(self._protocol_llvm_type(protocol_type), None)
            result = self._builder.insert_value(result, data, 0)
            result = self._builder.insert_value(result, witness, 1)
            if borrowed:
                # The box is a new value even when the record is borrowed, so this expression owns it.
                node.metadata["owned_typeops_result"] = True
            return result
        if not isinstance(actual_type, (ClassType, GenericType)) or (
            isinstance(actual_type, GenericType) and not isinstance(actual_type.base, ClassType)
        ):
            raise self._error(f"Protocol value requires a class value, got {actual_type}")
        class_name = (
            actual_type.name
            if isinstance(actual_type, ClassType)
            else self._specialized_class_name(actual_type.base.name, actual_type.arguments)
        )
        value = self._emit_expression(node, actual_type)
        witness = self._witnesses.get(
            (self._protocol_global_name(protocol_type), class_name, self._protocol_instance_key(protocol_type)),
            any_arguments=isinstance(protocol_type, ProtocolType),
        )
        if witness is None:
            raise self._error(
                f"Class '{class_name}' has no witness for protocol '{self._protocol_global_name(protocol_type)}'"
            )
        result = ir.Constant(self._protocol_llvm_type(protocol_type), None)
        result = self._builder.insert_value(result, self._builder.bitcast(value, ir.IntType(8).as_pointer()), 0)
        return self._builder.insert_value(result, witness, 1)
