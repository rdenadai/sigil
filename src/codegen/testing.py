"""Lowering of assertions and of the entry point that runs one test."""

from __future__ import annotations

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.symbols import WEAK, module_initializer_name
from src.analyzer.types import BOOL, ClassType
from src.codegen.expressions.comparisons import emit_owned_operands
from src.parser.schema import ASTNode, ASTType
from src.codegen.ffi import compiler_c_function

CASE_FUNCTION = ir.FunctionType(ir.VoidType(), ()).as_pointer()


class TestingCodegenMixin:
    def _assertion_message(self: Any, node: ASTNode, fallback: str) -> ir.Value:
        """Return the text a failed assertion reports: its source, then its location."""
        text = node.metadata.get("source_text") or fallback
        token = node.token
        if token is not None:
            text = f"{text}\n  --> {token.filename}:{token.line}:{token.column}"
        return self._emit_string(text)

    def _test_runtime(self: Any, name: str, parameters: tuple[ir.Type, ...]) -> ir.Function:
        return self.module.globals.get(name) or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), parameters), name=name
        )

    def _emit_object_begins(self: Any, builder: ir.IRBuilder, instance: ir.Value, class_name: str) -> None:
        """Tell the runtime of a test program about a new object, by the name of its class in the source."""
        # A Weak is only noise in a report: it keeps nothing alive.
        if not self._tracks_objects or class_name.partition(".")[0] == WEAK:
            return
        pointer = ir.IntType(8).as_pointer()
        begins = self._test_runtime("sigil_test_object_begins", (pointer, pointer))
        name = self._static_string(self._source_type_name(ClassType(class_name)))
        builder.call(begins, (builder.bitcast(instance, pointer), name))

    def _emit_assert_comparison(self: Any, node: ASTNode) -> ir.Value:
        """Lower assert_eq/assert_ne: evaluate each operand once, compare, and report both on failure."""
        # Effect lowering may rebuild the call with bound operands, so they come from the call itself.
        source = node.metadata["assert_comparison"]
        comparison = ASTNode(source.type, source.value, node.children, source.token)
        values, types, temporaries = emit_owned_operands(self, comparison)
        operands = []
        for index, (value, kind) in enumerate(zip(values, types, strict=True)):
            # The comparison and the report read each operand through a hidden local.
            name = f".sigil.assert.{index}"
            slot = self._entry_alloca(value.type, name)
            self._builder.store(value, slot)
            self._locals[name] = slot
            operand = ASTNode(ASTType.IDENTIFIER, name, token=comparison.children[index].token)
            self._synthetic_node_types[self._keep_synthetic_node(operand)] = kind
            operands.append(operand)
        check = ASTNode(ASTType.LOGICAL_EXPRESSION, comparison.value, operands, comparison.token)
        self._synthetic_node_types[self._keep_synthetic_node(check)] = BOOL
        passed = self._emit_expression(check)
        fail_block = self._builder.function.append_basic_block("assert_compare_fail")
        continue_block = self._builder.function.append_basic_block("assert_compare_continue")
        self._builder.cbranch(passed, continue_block, fail_block)
        self._builder.position_at_end(fail_block)
        pointer = ir.IntType(8).as_pointer()
        report = self._test_runtime("sigil_assert_report", (pointer,))
        self._builder.call(report, (self._assertion_message(node, str(node.value)),))
        if all(self._has_text(kind) for kind in types):
            tracked = list(self._expression_temporaries)
            label = self._test_runtime("sigil_assert_label", (pointer,))
            for operand, text in zip(operands, ("  left:  ", "  right: "), strict=True):
                self._builder.call(label, (self._emit_string(text),))
                self._emit_builtin_print(ASTNode(ASTType.CALL_EXPRESSION, "print", [operand], operand.token))
            self._expression_temporaries = tracked
        self._builder.call(self._test_runtime("sigil_assert_abort", ()), ())
        self._builder.unreachable()
        self._builder.position_at_end(continue_block)
        for operand in operands:
            del self._locals[operand.value]
        self._release_expression_temporaries(temporaries)
        return ir.Constant(ir.IntType(8), 0)

    def _emit_assert_matches(self: Any, node: ASTNode) -> ir.Value:
        """Lower assert_matches: evaluate the value once, test the pattern, and report the value on failure."""
        (value,), (kind,), temporaries = emit_owned_operands(self, node)
        matched = self._emit_match_pattern(node.metadata["assert_pattern"], value, kind)
        fail_block = self._builder.function.append_basic_block("assert_matches_fail")
        continue_block = self._builder.function.append_basic_block("assert_matches_continue")
        self._builder.cbranch(matched, continue_block, fail_block)
        self._builder.position_at_end(fail_block)
        pointer = ir.IntType(8).as_pointer()
        report = self._test_runtime("sigil_assert_report", (pointer,))
        self._builder.call(report, (self._assertion_message(node, "assert_matches"),))
        label = self._test_runtime("sigil_assert_label", (pointer,))
        if self._has_text(kind):
            # The report reads the value through a hidden local, like assert_eq.
            name = ".sigil.assert.value"
            slot = self._entry_alloca(value.type, name)
            self._builder.store(value, slot)
            self._locals[name] = slot
            operand = ASTNode(ASTType.IDENTIFIER, name, token=node.children[0].token)
            self._synthetic_node_types[self._keep_synthetic_node(operand)] = kind
            tracked = list(self._expression_temporaries)
            self._builder.call(label, (self._emit_string("  value:   "),))
            self._emit_builtin_print(ASTNode(ASTType.CALL_EXPRESSION, "print", [operand], operand.token))
            self._expression_temporaries = tracked
            del self._locals[name]
        if (pattern_text := node.metadata.get("pattern_text")) is not None:
            self._builder.call(label, (self._emit_string(f"  pattern: {pattern_text}\n"),))
        self._builder.call(self._test_runtime("sigil_assert_abort", ()), ())
        self._builder.unreachable()
        self._builder.position_at_end(continue_block)
        self._release_expression_temporaries(temporaries)
        return ir.Constant(ir.IntType(8), 0)

    def _emit_test_main(self: Any, tests: list[ASTNode]) -> None:
        """Emit a main that runs module initialization, then the test whose index is the first argument."""
        int32 = ir.IntType(32)
        pointer = ir.IntType(8).as_pointer()
        function = ir.Function(self.module, ir.FunctionType(int32, (int32, pointer.as_pointer())), name="main")
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        argc, argv = function.args
        unknown = function.append_basic_block("unknown_test")
        select = function.append_basic_block("select_test")
        self._builder.cbranch(self._builder.icmp_signed("<", argc, ir.Constant(int32, 2)), unknown, select)
        self._builder.position_at_end(unknown)
        self._builder.ret(ir.Constant(int32, 2))
        self._builder.position_at_end(select)
        self._emit_stack_watch()
        atoi = compiler_c_function(self.module, "atoi")
        index = self._builder.call(atoi, (self._builder.load(self._builder.gep(argv, (ir.Constant(int32, 1),))),))
        # The test index is not an argument of the program.
        self._emit_environment_start(ir.Constant(int32, 1), argv)
        for module_name in self._module_initializers:
            function_name = module_initializer_name(module_name)
            initializer = self.module.globals.get(function_name) or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name=function_name
            )
            self._builder.call(initializer, ())
        if not self._module_initializers:
            self._emit_decorator_initializer_call()
        switch = self._builder.switch(index, unknown)
        for position, test in enumerate(tests):
            block = function.append_basic_block(f"test_{position}")
            switch.add_case(ir.Constant(int32, position), block)
            self._builder.position_at_end(block)
            if test.value.params:
                run = self._property_runtime("sigil_property_run", int32, (int32, argv.type, CASE_FUNCTION))
                self._builder.ret(self._builder.call(run, (argc, argv, self._emit_property_case(test))))
                continue
            symbol = self._analysis["symbols"][test.value.name]
            # A test takes only the environment argument of every callable, and has none.
            self._builder.call(self.module.globals[symbol.codegen_name], (ir.Constant(pointer, None),))
            self._builder.call(self._test_runtime("sigil_test_finish", ()), ())
            self._builder.ret(ir.Constant(int32, 0))


__all__ = ["TestingCodegenMixin"]
