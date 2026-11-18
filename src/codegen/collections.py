"""Collection and runtime ownership lowering mixin."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import BOOL
from src.parser.schema import ASTNode, ASTType
from src.lexer.scanners import decode_string_value


class CollectionCodegenMixin:
    def _collection_element_llvm_type(self, element: object) -> ir.Type:
        return ir.IntType(8) if element == BOOL else self._llvm_type(element)

    def _void_pointer(self, value: ir.Value) -> ir.Value:
        pointer = ir.IntType(8).as_pointer()
        return value if value.type == pointer else self._builder.bitcast(value, pointer)

    def _emit_string(self, value: str) -> ir.Value:
        global_value = self._string_constants.get(value)
        if global_value is None:
            data = bytearray(value.encode("utf-8")) + b"\x00"
            array_type = ir.ArrayType(ir.IntType(8), len(data))
            global_value = ir.GlobalVariable(self.module, array_type, name=f".str.{len(self._string_constants)}")
            global_value.global_constant = True
            global_value.linkage = "private"
            global_value.initializer = ir.Constant(array_type, [ir.Constant(ir.IntType(8), byte) for byte in data])
            self._string_constants[value] = global_value
        zero = ir.Constant(ir.IntType(32), 0)
        return self._builder.gep(global_value, [zero, zero], inbounds=True, name="string")

    def _emit_string_value(self, value: str) -> ir.Value:
        decoded = decode_string_value(value)
        encoded = decoded.encode("utf-8")
        data = encoded + b"\x00"
        global_value = self._string_constants.get(decoded)
        if global_value is None:
            array_type = ir.ArrayType(ir.IntType(8), len(data))
            global_value = ir.GlobalVariable(self.module, array_type, name=f".str.{len(self._string_constants)}")
            global_value.global_constant = True
            global_value.linkage = "private"
            global_value.initializer = ir.Constant(array_type, [ir.Constant(ir.IntType(8), byte) for byte in data])
            self._string_constants[decoded] = global_value
        zero = ir.Constant(ir.IntType(32), 0)
        pointer = self._builder.gep(global_value, [zero, zero], inbounds=True, name="string_bytes")
        runtime = self.module.globals.get("sigil_string_new_static") or ir.Function(
            self.module,
            ir.FunctionType(
                ir.IntType(8).as_pointer(),
                (ir.IntType(8).as_pointer(), ir.IntType(64), ir.IntType(64)),
            ),
            name="sigil_string_new_static",
        )
        return self._builder.call(
            runtime,
            (
                pointer,
                ir.Constant(ir.IntType(64), len(encoded)),
                ir.Constant(ir.IntType(64), len(decoded)),
            ),
            name="string_value",
        )

    def _emit_list(self, node: ASTNode, element: object) -> ir.Value:
        element_type = self._collection_element_llvm_type(element)
        values = [self._emit_expression(child, element) for child in node.children]
        values = [
            self._builder.zext(value, element_type, name="bool_value") if element == BOOL else value for value in values
        ]
        storage = self._builder.alloca(ir.ArrayType(element_type, len(values)), name="list_values")
        for index, value in enumerate(values):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            self._builder.store(value, self._builder.gep(storage, position, inbounds=True))
        data = (
            self._builder.gep(storage, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True)
            if values
            else ir.Constant(ir.IntType(8).as_pointer(), None)
        )
        runtime_type = ir.FunctionType(
            ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(64))
        )
        runtime = self.module.globals.get("sigil_list_new") or ir.Function(
            self.module, runtime_type, name="sigil_list_new"
        )
        result = self._builder.call(
            runtime,
            (
                self._void_pointer(self._type_ops_descriptor(element)),
                self._void_pointer(data),
                ir.Constant(ir.IntType(64), len(values)),
            ),
            name="list",
        )
        for child, value in zip(node.children, values, strict=True):
            if child.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION}:
                if child.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, element)  # type: ignore[attr-defined]
                else:
                    self._release_managed(value, element)
        return result

    def _emit_array(self, node: ASTNode, element: object) -> ir.Value:
        element_type = self._collection_element_llvm_type(element)
        values = [self._emit_expression(child, element) for child in node.children]
        values = [
            self._builder.zext(value, element_type, name="bool_value") if element == BOOL else value for value in values
        ]
        storage = self._builder.alloca(ir.ArrayType(element_type, len(values)), name="array_values")
        for index, value in enumerate(values):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            self._builder.store(value, self._builder.gep(storage, position, inbounds=True))
        data = (
            self._builder.gep(storage, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True)
            if values
            else ir.Constant(ir.IntType(8).as_pointer(), None)
        )
        runtime = self.module.globals.get("sigil_array_new") or ir.Function(
            self.module,
            ir.FunctionType(
                ir.IntType(8).as_pointer(),
                (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(64)),
            ),
            name="sigil_array_new",
        )
        result = self._builder.call(
            runtime,
            (
                self._void_pointer(self._type_ops_descriptor(element)),
                self._void_pointer(data),
                ir.Constant(ir.IntType(64), len(values)),
            ),
            name="array",
        )
        for child, value in zip(node.children, values, strict=True):
            if child.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION}:
                if child.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, element)  # type: ignore[attr-defined]
                else:
                    self._release_managed(value, element)
        return result

    def _emit_tuple(self, node: ASTNode, element: object) -> ir.Value:
        element_type = self._collection_element_llvm_type(element)
        values = [self._emit_expression(child, element) for child in node.children]
        values = [
            self._builder.zext(value, element_type, name="bool_value") if element == BOOL else value for value in values
        ]
        storage = self._builder.alloca(ir.ArrayType(element_type, len(values)), name="tuple_values")
        for index, value in enumerate(values):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            self._builder.store(value, self._builder.gep(storage, position, inbounds=True))
        data = (
            self._builder.gep(storage, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True)
            if values
            else ir.Constant(ir.IntType(8).as_pointer(), None)
        )
        runtime = self.module.globals.get("sigil_tuple_new") or ir.Function(
            self.module,
            ir.FunctionType(
                ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(64))
            ),
            name="sigil_tuple_new",
        )
        result = self._builder.call(
            runtime,
            (
                self._void_pointer(self._type_ops_descriptor(element)),
                self._void_pointer(data),
                ir.Constant(ir.IntType(64), len(values)),
            ),
            name="tuple",
        )
        for child, value in zip(node.children, values, strict=True):
            if child.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION}:
                if child.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, element)  # type: ignore[attr-defined]
                else:
                    self._release_managed(value, element)
        return result

    def _emit_set(self, node: ASTNode, element: object) -> ir.Value:
        element_type = self._collection_element_llvm_type(element)
        values = [self._emit_expression(child, element) for child in node.children]
        values = [
            self._builder.zext(value, element_type, name="bool_value") if element == BOOL else value for value in values
        ]
        storage = self._builder.alloca(ir.ArrayType(element_type, len(values)), name="set_values")
        for index, value in enumerate(values):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            self._builder.store(value, self._builder.gep(storage, position, inbounds=True))
        data = (
            self._builder.gep(storage, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True)
            if values
            else ir.Constant(ir.IntType(8).as_pointer(), None)
        )
        runtime_type = ir.FunctionType(
            ir.IntType(8).as_pointer(), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(64))
        )
        runtime = self.module.globals.get("sigil_set_new") or ir.Function(
            self.module, runtime_type, name="sigil_set_new"
        )
        result = self._builder.call(
            runtime,
            (
                self._void_pointer(self._type_ops_descriptor(element)),
                self._void_pointer(data),
                ir.Constant(ir.IntType(64), len(values)),
            ),
            name="set",
        )
        for child, value in zip(node.children, values, strict=True):
            if child.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION}:
                if child.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, element)  # type: ignore[attr-defined]
                else:
                    self._release_managed(value, element)
        return result

    def _emit_map(self, node: ASTNode, key_type: object, value_type: object) -> ir.Value:
        key_llvm = self._collection_element_llvm_type(key_type)
        value_llvm = self._collection_element_llvm_type(value_type)
        entries = [(entry.children[0], entry.children[1]) for entry in node.children]
        key_storage = self._builder.alloca(ir.ArrayType(key_llvm, len(entries)), name="map_keys")
        value_storage = self._builder.alloca(ir.ArrayType(value_llvm, len(entries)), name="map_values")
        owned_values = []
        for index, (key, value) in enumerate(entries):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            key_value = self._emit_expression(key, key_type)
            value_value = self._emit_expression(value, value_type)
            if key_type == BOOL:
                key_value = self._builder.zext(key_value, key_llvm, name="bool_key")
            if value_type == BOOL:
                value_value = self._builder.zext(value_value, value_llvm, name="bool_value")
            owned_values.append((key, value, key_value, value_value))
            self._builder.store(key_value, self._builder.gep(key_storage, position, inbounds=True))
            self._builder.store(value_value, self._builder.gep(value_storage, position, inbounds=True))
        zero = ir.Constant(ir.IntType(32), 0)
        key_data = (
            self._builder.gep(key_storage, [zero, zero], inbounds=True)
            if entries
            else ir.Constant(ir.IntType(8).as_pointer(), None)
        )
        value_data = (
            self._builder.gep(value_storage, [zero, zero], inbounds=True)
            if entries
            else ir.Constant(ir.IntType(8).as_pointer(), None)
        )
        runtime_type = ir.FunctionType(
            ir.IntType(8).as_pointer(),
            (
                ir.IntType(8).as_pointer(),
                ir.IntType(8).as_pointer(),
                ir.IntType(8).as_pointer(),
                ir.IntType(8).as_pointer(),
                ir.IntType(64),
            ),
        )
        runtime = self.module.globals.get("sigil_map_new") or ir.Function(
            self.module, runtime_type, name="sigil_map_new"
        )
        result = self._builder.call(
            runtime,
            (
                self._void_pointer(self._type_ops_descriptor(key_type)),
                self._void_pointer(self._type_ops_descriptor(value_type)),
                self._void_pointer(key_data),
                self._void_pointer(value_data),
                ir.Constant(ir.IntType(64), len(entries)),
            ),
            name="map",
        )
        for key, value, key_value, value_value in owned_values:
            if key.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION}:
                if key.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(key_value, key_type)  # type: ignore[attr-defined]
                else:
                    self._release_managed(key_value, key_type)
            if value.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION}:
                if value.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value_value, value_type)  # type: ignore[attr-defined]
                else:
                    self._release_managed(value_value, value_type)
        return result

    def _release_lists(self) -> None:
        runtime = self.module.globals.get("sigil_list_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_list_release"
        )
        for slot, _ in self._list_locals:
            self._builder.call(runtime, (self._builder.load(slot, name="list_to_release"),))
        self._release_sets()

    def _release_sets(self) -> None:
        runtime = self.module.globals.get("sigil_set_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_set_release"
        )
        for slot, _ in self._set_locals:
            self._builder.call(runtime, (self._builder.load(slot, name="set_to_release"),))
        self._release_maps()
        self._release_classes()
        for slot, semantic_type in self._option_locals:
            value = self._builder.load(slot, name="option_to_release")
            if self._type_ops_contains_complex(semantic_type):
                self._release_typeops_value(value, semantic_type)
            else:
                self._release_managed(value, semantic_type)
        self._release_closures()

    def _release_maps(self) -> None:
        runtime = self.module.globals.get("sigil_map_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_map_release"
        )
        for slot, _ in self._map_locals:
            self._builder.call(runtime, (self._builder.load(slot, name="map_to_release"),))

    def _release_closures(self) -> None:
        if not self._closure_locals:
            return
        runtime = self.module.globals.get("sigil_closure_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_closure_release"
        )
        for slot in self._closure_locals.values():
            self._release_closure_slot(slot, runtime)

    def _release_closure_slot(self, slot, runtime=None) -> None:
        if runtime is None:
            runtime = self.module.globals.get("sigil_closure_release") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_closure_release"
            )
        closure = self._builder.load(slot, name="closure_to_release")
        environment = self._builder.extract_value(closure, 1, name="environment_to_release")
        self._builder.call(runtime, (environment,))

    def _release_classes(self) -> None:
        if not self._class_locals:
            return
        runtime = self.module.globals.get("sigil_class_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)), name="sigil_class_release"
        )
        for slot, _ in self._class_locals:
            object_pointer = self._builder.bitcast(
                self._builder.load(slot, name="class_to_release"), ir.IntType(8).as_pointer()
            )
            self._builder.call(runtime, (object_pointer,))
