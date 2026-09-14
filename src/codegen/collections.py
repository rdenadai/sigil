"""Collection and runtime ownership lowering mixin."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import BOOL, FLOAT32, FLOAT64, INT32, INT64, STRING, CollectionType
from src.parser.schema import ASTNode


class CollectionCodegenMixin:
    def _collection_abi(self, element: object, kind: str) -> tuple[ir.IdentifiedStructType, ir.Type, str]:
        entries = {
            INT32: (self._list_i32_type, ir.IntType(32), "i32"),
            INT64: (self._list_i64_type, ir.IntType(64), "i64"),
            FLOAT32: (self._list_f32_type, ir.FloatType(), "f32"),
            FLOAT64: (self._list_f64_type, ir.DoubleType(), "f64"),
            BOOL: (self._list_bool_type, ir.IntType(8), "bool"),
        }
        if kind == "set":
            entries.update(
                {
                    INT32: (self._set_i32_type, ir.IntType(32), "i32"),
                    FLOAT64: (self._set_f64_type, ir.DoubleType(), "f64"),
                    BOOL: (self._set_bool_type, ir.IntType(8), "bool"),
                }
            )
        entry = entries.get(element)
        if entry is None:
            raise self._error(f"Unsupported {kind} primitive type: {element}")
        return entry

    def _emit_string(self, value: str) -> ir.Value:
        global_value = self._string_constants.get(value)
        if global_value is None:
            data = bytearray(value.encode("utf-8")) + b"\x00"
            array_type = ir.ArrayType(ir.IntType(8), len(data))
            global_value = ir.GlobalVariable(self.module, array_type, name=f".str.{len(self._string_constants)}")
            global_value.global_constant = True
            global_value.linkage = "private"
            global_value.initializer = ir.Constant(array_type, data)
            self._string_constants[value] = global_value
        zero = ir.Constant(ir.IntType(32), 0)
        return self._builder.gep(global_value, [zero, zero], inbounds=True, name="string")

    def _emit_list(self, node: ASTNode, element: object) -> ir.Value:
        list_type, element_type, suffix = self._collection_abi(element, "list")
        values = [self._emit_expression(child, element) for child in node.children]
        if element == BOOL:
            values = [self._builder.zext(value, element_type, name="bool_value") for value in values]
        array_type = ir.ArrayType(element_type, len(values))
        storage = self._builder.alloca(array_type, name="list_values")
        for index, value in enumerate(values):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            self._builder.store(value, self._builder.gep(storage, position, inbounds=True))
        runtime_type = ir.FunctionType(list_type.as_pointer(), (element_type.as_pointer(), ir.IntType(64)))
        runtime = self.module.globals.get(f"sigil_list_{suffix}_new")
        if runtime is None:
            runtime = ir.Function(self.module, runtime_type, name=f"sigil_list_{suffix}_new")
        data = self._builder.gep(
            storage, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True
        )
        return self._builder.call(runtime, (data, ir.Constant(ir.IntType(64), len(values))), name="list")

    def _emit_list_i32(self, node: ASTNode) -> ir.Value:
        return self._emit_list(node, INT32)

    def _emit_list_f32(self, node: ASTNode) -> ir.Value:
        return self._emit_list(node, FLOAT32)

    def _emit_set(self, node: ASTNode, element: object) -> ir.Value:
        set_type, element_type, suffix = self._collection_abi(element, "set")
        values = [self._emit_expression(child, element) for child in node.children]
        if element == BOOL:
            values = [self._builder.zext(value, element_type, name="bool_value") for value in values]
        array_type = ir.ArrayType(element_type, len(values))
        storage = self._builder.alloca(array_type, name="set_values")
        for index, value in enumerate(values):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            self._builder.store(value, self._builder.gep(storage, position, inbounds=True))
        runtime_type = ir.FunctionType(set_type.as_pointer(), (element_type.as_pointer(), ir.IntType(64)))
        runtime = self.module.globals.get(f"sigil_set_{suffix}_new")
        if runtime is None:
            runtime = ir.Function(self.module, runtime_type, name=f"sigil_set_{suffix}_new")
        data = self._builder.gep(
            storage, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True
        )
        return self._builder.call(runtime, (data, ir.Constant(ir.IntType(64), len(values))), name="set")

    def _emit_set_i32(self, node: ASTNode) -> ir.Value:
        return self._emit_set(node, INT32)

    def _emit_map_string_i32(self, node: ASTNode) -> ir.Value:
        return self._emit_map(node, self._map_string_i32_type, ir.IntType(8).as_pointer(), "sigil_map_string_i32_new")

    def _emit_map_i32_i32(self, node: ASTNode) -> ir.Value:
        return self._emit_map(node, self._map_i32_i32_type, ir.IntType(32), "sigil_map_i32_i32_new")

    def _emit_map(self, node: ASTNode, map_type: ir.Type, element_type: ir.Type, runtime_name: str) -> ir.Value:
        entries = [(entry.children[0], entry.children[1]) for entry in node.children]
        key_storage = self._builder.alloca(ir.ArrayType(element_type, len(entries)), name="map_keys")
        value_storage = self._builder.alloca(
            ir.ArrayType(ir.IntType(32) if runtime_name == "sigil_map_string_i32_new" else element_type, len(entries)),
            name="map_values",
        )
        for index, (key, value) in enumerate(entries):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            self._builder.store(self._emit_expression(key), self._builder.gep(key_storage, position, inbounds=True))
            self._builder.store(self._emit_expression(value), self._builder.gep(value_storage, position, inbounds=True))
        value_type = ir.IntType(32) if runtime_name == "sigil_map_string_i32_new" else element_type
        runtime_type = ir.FunctionType(
            map_type.as_pointer(), (element_type.as_pointer(), value_type.as_pointer(), ir.IntType(64))
        )
        runtime = self.module.globals.get(runtime_name)
        if runtime is None:
            runtime = ir.Function(self.module, runtime_type, name=runtime_name)
        zero = ir.Constant(ir.IntType(32), 0)
        keys = self._builder.gep(key_storage, [zero, zero], inbounds=True)
        values = self._builder.gep(value_storage, [zero, zero], inbounds=True)
        return self._builder.call(runtime, (keys, values, ir.Constant(ir.IntType(64), len(entries))), name="map")

    def _emit_map_primitive(self, node: ASTNode, element: object) -> ir.Value:
        map_types = {
            INT64: (self._map_i64_i64_type, ir.IntType(64), "i64_i64"),
            FLOAT64: (self._map_f64_f64_type, ir.DoubleType(), "f64_f64"),
            BOOL: (self._map_bool_bool_type, ir.IntType(8), "bool_bool"),
        }
        map_type, element_type, suffix = map_types[element]
        entries = [(entry.children[0], entry.children[1]) for entry in node.children]
        key_storage = self._builder.alloca(ir.ArrayType(element_type, len(entries)), name="map_keys")
        value_storage = self._builder.alloca(ir.ArrayType(element_type, len(entries)), name="map_values")
        for index, (key, value) in enumerate(entries):
            position = [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)]
            key_value = self._emit_expression(key, element)
            value_value = self._emit_expression(value, element)
            if element == BOOL:
                key_value = self._builder.zext(key_value, element_type, name="bool_key")
                value_value = self._builder.zext(value_value, element_type, name="bool_value")
            self._builder.store(key_value, self._builder.gep(key_storage, position, inbounds=True))
            self._builder.store(value_value, self._builder.gep(value_storage, position, inbounds=True))
        runtime_type = ir.FunctionType(
            map_type.as_pointer(), (element_type.as_pointer(), element_type.as_pointer(), ir.IntType(64))
        )
        runtime_name = f"sigil_map_{suffix}_new"
        runtime = self.module.globals.get(runtime_name)
        if runtime is None:
            runtime = ir.Function(self.module, runtime_type, name=runtime_name)
        zero = ir.Constant(ir.IntType(32), 0)
        keys = self._builder.gep(key_storage, [zero, zero], inbounds=True)
        values = self._builder.gep(value_storage, [zero, zero], inbounds=True)
        return self._builder.call(runtime, (keys, values, ir.Constant(ir.IntType(64), len(entries))), name="map")

    def _release_lists(self) -> None:
        for slot, semantic_type in self._list_locals:
            element = semantic_type.element if isinstance(semantic_type, CollectionType) else INT32
            list_type, _, suffix = self._collection_abi(element, "list")
            runtime_name = f"sigil_list_{suffix}_release"
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (list_type.as_pointer(),)), name=runtime_name
            )
            self._builder.call(runtime, (self._builder.load(slot, name="list_to_release"),))
        self._release_sets()

    def _release_sets(self) -> None:
        """Release tracked set locals before releasing maps."""
        for slot, semantic_type in self._set_locals:
            set_type, _, suffix = self._collection_abi(semantic_type.element, "set")
            runtime_name = f"sigil_set_{suffix}_release"
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (set_type.as_pointer(),)), name=runtime_name
            )
            self._builder.call(runtime, (self._builder.load(slot, name="set_to_release"),))
        self._release_maps()
        self._release_classes()
        for slot, semantic_type in self._option_locals:
            self._release_managed(self._builder.load(slot, name="option_to_release"), semantic_type)
        self._release_closures()

    def _release_maps(self) -> None:
        map_types = {
            (STRING, INT32): (self._map_string_i32_type, "sigil_map_string_i32_release"),
            (INT32, INT32): (self._map_i32_i32_type, "sigil_map_i32_i32_release"),
            (INT64, INT64): (self._map_i64_i64_type, "sigil_map_i64_i64_release"),
            (FLOAT64, FLOAT64): (self._map_f64_f64_type, "sigil_map_f64_f64_release"),
            (BOOL, BOOL): (self._map_bool_bool_type, "sigil_map_bool_bool_release"),
        }
        for slot, semantic_type in self._map_locals:
            map_type, runtime_name = map_types[(semantic_type.key, semantic_type.value)]
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (map_type.as_pointer(),)), name=runtime_name
            )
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
