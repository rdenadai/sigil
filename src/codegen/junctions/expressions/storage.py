"""Lower junction value storage, type operations, and ownership."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import COMPLEX, NONE, OptionType, ResultType, JunctionType, SemanticType, TupleType
from src.parser.schema import ASTNode, ASTType


class JunctionStorageCodegenMixin:
    if TYPE_CHECKING:
        _builder: ir.IRBuilder
        _local_semantic_types: dict[str, SemanticType]
        _option_locals: list[tuple[ir.AllocaInstr, object]]

        # Member writes and operator callbacks dispatch through the composed mixin.
        _emit_expression: Callable[[ASTNode, object | None], ir.Value]
        _module_symbol_name: Callable[[str], str]

    @staticmethod
    def _member_access_returns_call(node: ASTNode) -> bool:
        member = node
        while member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
            member = member.children[0]
        return member.type == ASTType.CALL_EXPRESSION

    def _operand_is_borrowed(self, node: ASTNode) -> bool:
        """Report whether an operand names a stored value, which the result must retain."""
        return node.type in {
            ASTType.IDENTIFIER,
            ASTType.CLASS_MEMBER_ACCESS,
            ASTType.ASSIGNMENT_EXPRESSION,
        } and not self._member_access_returns_call(node)

    def _junction_expression_is_borrowed(self, node: ASTNode) -> bool:
        return self._operand_is_borrowed(node) and not (
            node.metadata.get("owned_typeops_result")
            or self._junction_member_expression_owned(node)
            or self._junction_member_write_result_owned(node)
        )

    def _llvm_type(self, semantic_type: object, *, length: int | None = None) -> ir.Type:
        if isinstance(semantic_type, JunctionType):
            return ir.IntType(8).as_pointer()
        return super()._llvm_type(semantic_type, length=length)

    def _type_ops_supported(self, semantic_type: SemanticType, seen: set[str] | None = None) -> bool:
        if isinstance(semantic_type, JunctionType):
            seen = set() if seen is None else seen
            if semantic_type.name in seen:
                return False
            seen.add(semantic_type.name)
            try:
                return all(self._junction_member_type_ops_supported(member, seen) for member in semantic_type.members)
            finally:
                seen.remove(semantic_type.name)
        return super()._type_ops_supported(semantic_type, seen)

    def _junction_member_type_ops_supported(self, semantic_type: SemanticType, seen: set[str]) -> bool:
        if (
            isinstance(semantic_type, TupleType)
            and not semantic_type.variadic
            and all(
                self._junction_optional_complex(member) or self._type_ops_supported(member, seen)
                for member in semantic_type.elements
            )
        ):
            return True
        if isinstance(semantic_type, ResultType) and (
            self._junction_optional_complex(semantic_type.success)
            and self._type_ops_supported(semantic_type.error, seen)
            or self._junction_optional_complex(semantic_type.error)
            and self._type_ops_supported(semantic_type.success, seen)
        ):
            return True
        return self._junction_optional_complex(semantic_type) or self._type_ops_supported(semantic_type, seen)

    @staticmethod
    def _junction_optional_complex(semantic_type: SemanticType) -> bool:
        while isinstance(semantic_type, OptionType):
            semantic_type = semantic_type.inner
        return semantic_type == COMPLEX

    def _junction_type_ops_descriptor(self, semantic_type: SemanticType) -> ir.GlobalVariable:
        allow_complex = self._type_ops_contains_complex(semantic_type) and self._junction_member_type_ops_supported(
            semantic_type, set()
        )
        return self._type_ops_descriptor(semantic_type, allow_complex=allow_complex)

    def _type_ops_copy_owns(self, semantic_type: SemanticType) -> bool:
        if isinstance(semantic_type, JunctionType):
            return True
        return super()._type_ops_copy_owns(semantic_type)

    def _type_ops_size(self, semantic_type: SemanticType) -> int:
        if isinstance(semantic_type, JunctionType):
            return 8
        return super()._type_ops_size(semantic_type)

    def _type_ops_alignment(self, semantic_type: SemanticType) -> int:
        if isinstance(semantic_type, JunctionType):
            return 8
        return super()._type_ops_alignment(semantic_type)

    def _type_ops_llvm_type(self, semantic_type: SemanticType) -> ir.Type:
        if isinstance(semantic_type, JunctionType):
            return ir.IntType(8).as_pointer()
        return super()._type_ops_llvm_type(semantic_type)

    def _emit_type_ops_callbacks(self, semantic_type: SemanticType) -> tuple[ir.Function, ...]:
        if not isinstance(semantic_type, JunctionType):
            return super()._emit_type_ops_callbacks(semantic_type)
        callbacks = self._type_ops_callbacks_cache.get(semantic_type)
        if callbacks is not None:
            return callbacks

        pointer = ir.IntType(8).as_pointer()
        slot_type = pointer.as_pointer()
        suffix = str(semantic_type)
        copy = self._new_type_ops_function(f".sigil.typeops.{suffix}.copy", ir.VoidType(), (pointer, pointer))
        copy_builder = ir.IRBuilder(copy.append_basic_block("entry"))
        value = copy_builder.load(copy_builder.bitcast(copy.args[1], slot_type), name="junction_copy_source")
        module: ir.Module = self.module  # type: ignore[attr-defined]
        copy_runtime = module.globals.get("sigil_junction_copy") or ir.Function(
            module, ir.FunctionType(pointer, (pointer,)), name="sigil_junction_copy"
        )
        copy_builder.store(copy_builder.call(copy_runtime, (value,)), copy_builder.bitcast(copy.args[0], slot_type))
        retain_runtime = self.module.globals.get("sigil_junction_retain") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_junction_retain"
        )
        copy_builder.ret_void()

        retain = self._new_type_ops_function(f".sigil.typeops.{suffix}.retain", ir.VoidType(), (pointer,))
        retain_builder = ir.IRBuilder(retain.append_basic_block("entry"))
        value = retain_builder.load(retain_builder.bitcast(retain.args[0], slot_type))
        retain_builder.call(retain_runtime, (value,))
        retain_builder.ret_void()

        release = self._new_type_ops_function(f".sigil.typeops.{suffix}.release", ir.VoidType(), (pointer,))
        release_builder = ir.IRBuilder(release.append_basic_block("entry"))
        value = release_builder.load(release_builder.bitcast(release.args[0], slot_type))
        release_runtime = self.module.globals.get("sigil_junction_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_junction_release"
        )
        release_builder.call(release_runtime, (value,))
        release_builder.ret_void()

        freeze = self._new_type_ops_function(f".sigil.typeops.{suffix}.freeze", ir.IntType(1), (pointer,))
        freeze_builder = ir.IRBuilder(freeze.append_basic_block("entry"))
        freeze_runtime = self.module.globals.get("sigil_junction_freeze") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(8), (pointer,)), name="sigil_junction_freeze"
        )
        value = freeze_builder.load(freeze_builder.bitcast(freeze.args[0], slot_type))
        frozen = freeze_builder.call(freeze_runtime, (value,))
        freeze_builder.ret(freeze_builder.icmp_unsigned("!=", frozen, ir.Constant(ir.IntType(8), 0)))

        equal = self._new_type_ops_function(f".sigil.typeops.{suffix}.equal", ir.IntType(1), (pointer, pointer))
        equal_builder = ir.IRBuilder(equal.append_basic_block("entry"))
        left = equal_builder.load(equal_builder.bitcast(equal.args[0], slot_type))
        right = equal_builder.load(equal_builder.bitcast(equal.args[1], slot_type))
        equals_runtime = self.module.globals.get("sigil_junction_equals") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(8), (pointer, pointer)), name="sigil_junction_equals"
        )
        equal_builder.ret(
            equal_builder.icmp_unsigned(
                "!=", equal_builder.call(equals_runtime, (left, right)), ir.Constant(ir.IntType(8), 0)
            )
        )

        hash_function = self._new_type_ops_function(f".sigil.typeops.{suffix}.hash", ir.IntType(64), (pointer,))
        hash_builder = ir.IRBuilder(hash_function.append_basic_block("entry"))
        value = hash_builder.load(hash_builder.bitcast(hash_function.args[0], slot_type))
        hash_runtime = self.module.globals.get("sigil_junction_hash") or ir.Function(
            self.module, ir.FunctionType(ir.IntType(64), (pointer,)), name="sigil_junction_hash"
        )
        hash_builder.ret(hash_builder.call(hash_runtime, (value,)))

        base_callbacks = (copy, retain, release, freeze, equal, hash_function)
        callbacks = (*base_callbacks, self._emit_content_equal(semantic_type, base_callbacks))
        self._type_ops_callbacks_cache[semantic_type] = callbacks
        return callbacks

    def _emit_junction_values(
        self, mode: str, members: list[tuple[ir.Value, SemanticType, bool]], *, share: bool = False
    ) -> ir.Value:
        """Make a junction of copies of the values, or with `share` of the values themselves for one operation."""
        pointer = ir.IntType(8).as_pointer()
        input_type = self.module.context.get_identified_type("sigil.junction_input")
        if input_type.is_opaque:
            input_type.set_body(pointer, pointer, pointer, pointer)
        items = None
        if members:
            item_array_type = ir.ArrayType(input_type, len(members))
            items = self._entry_alloca(item_array_type, "junction_input_items")
            for index, (value, member_type, _) in enumerate(members):
                descriptor = self._junction_type_ops_descriptor(member_type)
                printer = self._junction_print_callback(member_type)
                value_slot = self._entry_alloca(
                    ir.IntType(8) if member_type == NONE else self._llvm_type(member_type), "junction_member_value"
                )
                self._builder.store(value, value_slot)
                entry = ir.Constant(input_type, None)
                entry = self._builder.insert_value(entry, descriptor.bitcast(pointer), 0)
                entry = self._builder.insert_value(entry, self._emit_string(str(member_type)), 1)
                entry = self._builder.insert_value(entry, self._void_pointer(value_slot), 2)
                entry = self._builder.insert_value(
                    entry, printer.bitcast(pointer) if printer is not None else ir.Constant(pointer, None), 3
                )
                item_pointer = self._builder.gep(
                    items,
                    [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)],
                    inbounds=True,
                )
                self._builder.store(entry, item_pointer)

        name = "sigil_junction_share" if share else "sigil_junction_new"
        runtime = self.module.globals.get(name) or ir.Function(
            self.module,
            ir.FunctionType(pointer, (ir.IntType(8), pointer, ir.IntType(64))),
            name=name,
        )
        mode_value = ir.Constant(ir.IntType(8), int(mode == "all"))
        item_pointer = self._void_pointer(items) if items is not None else ir.Constant(pointer, None)
        junction = self._builder.call(runtime, (mode_value, item_pointer, ir.Constant(ir.IntType(64), len(members))))
        for value, member_type, release in members:
            if release:
                if any(tracked_value is value for tracked_value, _ in getattr(self, "_expression_temporaries", ())):
                    self._release_expression_temporary(value, member_type)
                else:
                    self._release_managed(value, member_type)
        return junction

    def _managed_runtime(self, semantic_type, operation: str):
        if isinstance(semantic_type, JunctionType):
            name = f"sigil_junction_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
            return self.module.globals.get(name) or ir.Function(self.module, function_type, name=name)
        return super()._managed_runtime(semantic_type, operation)

    def _managed_value_needs_traversal(self, semantic_type) -> bool:
        if isinstance(semantic_type, JunctionType):
            return True
        return super()._managed_value_needs_traversal(semantic_type)

    def _track_managed_local(self, slot, semantic_type) -> None:
        if isinstance(semantic_type, JunctionType):
            self._option_locals.append((slot, semantic_type))
            return
        super()._track_managed_local(slot, semantic_type)
