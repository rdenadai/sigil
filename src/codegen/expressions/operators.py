"""Expression lowering mixin."""

from __future__ import annotations


from llvmlite import ir


class OperatorsCodegenMixin:
    def _guard_nonzero(self, value: ir.Value) -> None:
        zero = ir.Constant(value.type, 0)
        is_zero = self._builder.icmp_signed("==", value, zero, name="division_by_zero")
        trap_block = self._builder.function.append_basic_block("trap_division_by_zero")
        continue_block = self._builder.function.append_basic_block("after_division_guard")
        self._builder.cbranch(is_zero, trap_block, continue_block)
        trap_builder = ir.IRBuilder(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        trap_builder.call(trap, ())
        trap_builder.unreachable()
        self._builder.position_at_end(continue_block)

    def _guard_shift_count(self, value: ir.Value, width: int) -> None:
        zero = ir.Constant(value.type, 0)
        limit = ir.Constant(value.type, width)
        invalid = self._builder.or_(
            self._builder.icmp_signed("<", value, zero, name="negative_shift"),
            self._builder.icmp_signed(">=", value, limit, name="large_shift"),
            name="invalid_shift",
        )
        trap_block = self._builder.function.append_basic_block("trap_invalid_shift")
        continue_block = self._builder.function.append_basic_block("after_shift_guard")
        self._builder.cbranch(invalid, trap_block, continue_block)
        trap_builder = ir.IRBuilder(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        trap_builder.call(trap, ())
        trap_builder.unreachable()
        self._builder.position_at_end(continue_block)

    def _emit_integer_power(self, base: ir.Value, exponent: ir.Value) -> ir.Value:
        function = self._builder.function
        trap_block = function.append_basic_block("trap_negative_exponent")
        initial_block = function.append_basic_block("power_initial")
        loop_block = function.append_basic_block("power_loop")
        result_block = function.append_basic_block("power_result")
        even_block = function.append_basic_block("power_even")
        odd_block = function.append_basic_block("power_odd")
        join_block = function.append_basic_block("power_join")
        square_block = function.append_basic_block("power_square")
        done_block = function.append_basic_block("power_done")

        negative = self._builder.icmp_signed("<", exponent, ir.Constant(exponent.type, 0), name="negative_exponent")
        self._builder.cbranch(negative, trap_block, initial_block)
        trap_builder = ir.IRBuilder(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        trap_builder.call(trap, ())
        trap_builder.unreachable()

        initial_builder = ir.IRBuilder(initial_block)
        initial_builder.branch(loop_block)

        self._builder.position_at_end(loop_block)
        current_base = self._builder.phi(base.type, name="power_base")
        current_exponent = self._builder.phi(exponent.type, name="power_exponent")
        current_result = self._builder.phi(base.type, name="power_result")
        current_base.add_incoming(base, initial_block)
        current_exponent.add_incoming(exponent, initial_block)
        current_result.add_incoming(ir.Constant(base.type, 1), initial_block)
        is_done = self._builder.icmp_signed(
            "==", current_exponent, ir.Constant(exponent.type, 0), name="power_complete"
        )
        self._builder.cbranch(is_done, done_block, result_block)

        self._builder.position_at_end(result_block)
        odd = self._builder.icmp_unsigned(
            "==", self._builder.and_(current_exponent, ir.Constant(exponent.type, 1)), ir.Constant(exponent.type, 1)
        )
        self._builder.cbranch(odd, odd_block, even_block)

        self._builder.position_at_end(odd_block)
        odd_result = self._checked_integer_operation("*", current_result, current_base)
        odd_continue = self._builder.block
        self._builder.branch(join_block)

        self._builder.position_at_end(even_block)
        self._builder.branch(join_block)

        self._builder.position_at_end(join_block)
        next_result = self._builder.phi(base.type, name="next_result")
        next_result.add_incoming(odd_result, odd_continue)
        next_result.add_incoming(current_result, even_block)
        next_exponent = self._builder.lshr(current_exponent, ir.Constant(exponent.type, 1), name="next_exponent")
        no_square = self._builder.icmp_signed(
            "==", next_exponent, ir.Constant(exponent.type, 0), name="power_no_square"
        )
        self._builder.cbranch(no_square, done_block, square_block)

        self._builder.position_at_end(square_block)
        squared_base = self._checked_integer_operation("*", current_base, current_base)
        square_continue = self._builder.block
        self._builder.branch(loop_block)

        current_base.add_incoming(squared_base, square_continue)
        current_exponent.add_incoming(next_exponent, square_continue)
        current_result.add_incoming(next_result, square_continue)

        self._builder.position_at_end(done_block)
        final_result = self._builder.phi(base.type, name="power_value")
        final_result.add_incoming(current_result, loop_block)
        final_result.add_incoming(next_result, join_block)
        return final_result

    def _checked_integer_operation(
        self,
        operator: str,
        left: ir.Value,
        right: ir.Value,
        result_name: str = "value",
        signed: bool = True,
    ) -> ir.Value:
        intrinsic_name = {
            "+": "llvm.sadd.with.overflow",
            "-": "llvm.ssub.with.overflow",
            "*": "llvm.smul.with.overflow",
        }[operator]
        if not signed:
            intrinsic_name = intrinsic_name.replace("s", "u", 1)
        intrinsic_name = f"{intrinsic_name}.i{left.type.width}"
        result_type = ir.LiteralStructType([left.type, ir.IntType(1)])
        intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
            self.module, ir.FunctionType(result_type, (left.type, left.type)), name=intrinsic_name
        )
        result = self._builder.call(intrinsic, (left, right), name="checked_operation")
        overflowed = self._builder.extract_value(result, 1, name="overflowed")
        trap_block = self._builder.function.append_basic_block("trap_integer_overflow")
        continue_block = self._builder.function.append_basic_block("after_integer_overflow_guard")
        self._builder.cbranch(overflowed, trap_block, continue_block)
        trap_builder = ir.IRBuilder(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        trap_builder.call(trap, ())
        trap_builder.unreachable()
        self._builder.position_at_end(continue_block)
        return self._builder.extract_value(result, 0, name=result_name)

    def _is_complex_value(self, value):
        return (
            isinstance(value.type, ir.PointerType)
            and isinstance(value.type.pointee, ir.IdentifiedStructType)
            and value.type.pointee.name == "sigil.complex"
        )

    def _emit_complex_binary(self, operator, left, right):
        complex_type = self._complex_type
        slot = self._builder.alloca(complex_type, name="c_tmp")
        left_value = self._builder.load(left, name="c_load_l") if isinstance(left.type, ir.PointerType) else left
        right_value = self._builder.load(right, name="c_load_r") if isinstance(right.type, ir.PointerType) else right
        real_l = self._builder.extract_value(left_value, 0, name="c_real_l")
        imag_l = self._builder.extract_value(left_value, 1, name="c_imag_l")
        real_r = self._builder.extract_value(right_value, 0, name="c_real_r")
        imag_r = self._builder.extract_value(right_value, 1, name="c_imag_r")
        if operator == "+":
            new_real = self._builder.fadd(real_l, real_r, name="c_add")
            new_imag = self._builder.fadd(imag_l, imag_r, name="c_add")
        elif operator == "-":
            new_real = self._builder.fsub(real_l, real_r, name="c_sub")
            new_imag = self._builder.fsub(imag_l, imag_r, name="c_sub")
        elif operator == "*":
            ac = self._builder.fmul(real_l, real_r, name="c_mul")
            bd = self._builder.fmul(imag_l, imag_r, name="c_mul")
            ad = self._builder.fmul(real_l, imag_r, name="c_mul")
            bc = self._builder.fmul(imag_l, real_r, name="c_mul")
            new_real = self._builder.fsub(ac, bd, name="c_mul")
            new_imag = self._builder.fadd(ad, bc, name="c_mul")
        elif operator == "/":
            cc = self._builder.fmul(real_r, real_r, name="c_div")
            dd = self._builder.fmul(imag_r, imag_r, name="c_div")
            denom = self._builder.fadd(cc, dd, name="c_div")
            self._guard_complex_nonzero(denom)
            ac = self._builder.fmul(real_l, real_r, name="c_div")
            bd = self._builder.fmul(imag_l, imag_r, name="c_div")
            ad = self._builder.fmul(real_l, imag_r, name="c_div")
            bc = self._builder.fmul(imag_l, real_r, name="c_div")
            num_real = self._builder.fadd(ac, bd, name="c_div")
            num_imag = self._builder.fsub(bc, ad, name="c_div")
            new_real = self._builder.fdiv(num_real, denom, name="c_div")
            new_imag = self._builder.fdiv(num_imag, denom, name="c_div")
        else:
            raise self._error(f"Unsupported complex operator '{operator}'")
        result = ir.Constant(complex_type, None)
        result = self._builder.insert_value(result, new_real, 0, name="c_new")
        result = self._builder.insert_value(result, new_imag, 1, name="c_new")
        self._builder.store(result, slot)
        return slot

    def _emit_complex_compare(self, operator, left, right):
        left_value = self._builder.load(left, name="c_eq_l") if isinstance(left.type, ir.PointerType) else left
        right_value = self._builder.load(right, name="c_eq_r") if isinstance(right.type, ir.PointerType) else right
        real_l = self._builder.extract_value(left_value, 0, name="c_eq")
        imag_l = self._builder.extract_value(left_value, 1, name="c_eq")
        real_r = self._builder.extract_value(right_value, 0, name="c_eq")
        imag_r = self._builder.extract_value(right_value, 1, name="c_eq")
        real_eq = self._builder.fcmp_ordered("==", real_l, real_r, name="c_eq")
        imag_eq = self._builder.fcmp_ordered("==", imag_l, imag_r, name="c_eq")
        both = self._builder.and_(real_eq, imag_eq, name="c_eq")
        if operator == "==":
            return both
        return self._builder.not_(both, name="c_ne")

    def _guard_complex_nonzero(self, denom):
        zero = ir.Constant(denom.type, 0.0)
        is_zero = self._builder.fcmp_ordered("==", denom, zero, name="c_divz")
        trap_block = self._builder.function.append_basic_block("complex_div_zero")
        continue_block = self._builder.function.append_basic_block("complex_div_continue")
        self._builder.cbranch(is_zero, trap_block, continue_block)
        self._builder.position_at_end(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(continue_block)
