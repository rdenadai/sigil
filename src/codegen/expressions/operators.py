"""Expression lowering mixin."""

from __future__ import annotations

from collections.abc import Collection
from functools import partial

from llvmlite import ir


class OperatorsCodegenMixin:
    _builder: ir.IRBuilder
    module: ir.Module

    def _emit_integer_division(
        self,
        operator: str,
        left: ir.Value,
        right: ir.Value,
        *,
        signed: bool = True,
        proven: Collection[str] = (),
    ) -> ir.Value:
        """`proven` has the names of the traps that cannot happen, as `--verify=remove` finds them."""
        if signed and operator in ("//", "%") and isinstance(right, ir.Constant):
            divisor = right.constant
            if isinstance(divisor, int) and 0 < divisor < 1 << (right.type.width - 1) and divisor.bit_count() == 1:
                # An arithmetic shift rounds down even for negative dividends. The discarded
                # bits are the nonnegative remainder. Neither operation can trap here.
                if operator == "%":
                    return self._builder.and_(left, ir.Constant(left.type, divisor - 1), name="floor_remainder")
                shift = ir.Constant(left.type, divisor.bit_length() - 1)
                return self._builder.ashr(left, shift, name="floor_quotient")

        zero = ir.Constant(right.type, 0)
        if "zero" not in proven:
            self._trap_if(self._builder.icmp_signed("==", right, zero), "division_by_zero")  # type: ignore[attr-defined]
        if not signed:
            operation = self._builder.urem if operator == "%" else self._builder.udiv
            return operation(left, right, name="value")

        negative_one = self._builder.icmp_signed("==", right, ir.Constant(right.type, -1))
        if operator != "%" and "quotient" not in proven:
            minimum = ir.Constant(left.type, -(1 << (left.type.width - 1)))
            is_minimum = self._builder.icmp_signed("==", left, minimum)
            self._trap_if(self._builder.and_(is_minimum, negative_one), "quotient_overflow")  # type: ignore[attr-defined]
        # MIN % -1 is undefined in LLVM. With a divisor of 1 instead, the remainder is zero too, and the quotient only
        # needs the other sign. `//` does the same as `%`, so that LLVM uses one division for both.
        right = self._builder.select(negative_one, ir.Constant(right.type, 1), right, name="safe_divisor")
        if operator != "%":
            quotient = self._builder.sdiv(left, right, name="truncated_quotient")
            opposite = self._builder.sub(zero, left, name="opposite")
            quotient = self._builder.select(negative_one, opposite, quotient, name="signed_quotient")
            if operator == "/":
                return quotient

        # Truncation differs from floor only when the division leaves a
        # nonzero remainder with a sign opposite to the divisor.
        remainder = self._builder.srem(left, right, name="truncated_remainder")
        nonzero = self._builder.icmp_signed("!=", remainder, zero)
        opposite_signs = self._builder.icmp_signed("<", self._builder.xor(remainder, right), zero)
        adjust = self._builder.and_(nonzero, opposite_signs, name="floor_adjust")
        if operator == "%":
            return self._builder.add(remainder, self._builder.select(adjust, right, zero), name="floor_remainder")
        return self._builder.sub(quotient, self._builder.zext(adjust, left.type), name="floor_quotient")

    def _emit_integer_shift(
        self, operator: str, left: ir.Value, right: ir.Value, *, width: int, proven: Collection[str] = ()
    ) -> ir.Value:
        if "shift" not in proven:
            # The unsigned comparison also rejects negative signed counts.
            invalid = self._builder.icmp_unsigned(">=", right, ir.Constant(right.type, width), name="invalid_shift")
            self._trap_if(invalid, "invalid_shift")  # type: ignore[attr-defined]
        if left.type.width < width:
            # A byte destination supplies its unpromoted value.
            left = self._builder.zext(left, ir.IntType(width), name="promoted_byte")
        if right.type.width < left.type.width:
            right = self._builder.zext(right, left.type, name="shift_count")
        elif right.type.width > left.type.width:
            right = self._builder.trunc(right, left.type, name="shift_count")
        if operator == "<<":
            return self._builder.shl(left, right, name="value")
        return self._builder.lshr(left, right, name="value")

    def _emit_float_operation(self, operator: str, left: ir.Value, right: ir.Value) -> ir.Value:
        operations = {
            "+": self._builder.fadd,
            "-": self._builder.fsub,
            "*": self._builder.fmul,
            "/": self._builder.fdiv,
        }
        if operator in operations:
            return operations[operator](left, right, name="value")
        if operator == "//":
            quotient = self._builder.fdiv(left, right, name="quotient")
            floor = self.module.declare_intrinsic("llvm.floor", [left.type])
            return self._builder.call(floor, (quotient,), name="value")
        if operator == "**":
            power = self.module.declare_intrinsic("llvm.pow", [left.type])
            return self._builder.call(power, (left, right), name="value")
        if operator != "%":
            raise self._error(f"Unsupported floating-point operator '{operator}'")  # type: ignore[attr-defined]

        remainder = self._builder.frem(left, right, name="truncated_remainder")
        zero = ir.Constant(left.type, 0.0)
        nonzero = self._builder.fcmp_ordered("!=", remainder, zero)
        remainder_negative = self._builder.fcmp_ordered("<", remainder, zero)
        divisor_negative = self._builder.fcmp_ordered("<", right, zero)
        opposite_signs = self._builder.xor(remainder_negative, divisor_negative)
        fabs = self.module.declare_intrinsic("llvm.fabs", [right.type])
        magnitude = self._builder.call(fabs, (right,), name="divisor_magnitude")
        finite_divisor = self._builder.fcmp_ordered("<", magnitude, ir.Constant(right.type, float("inf")))
        adjust = self._builder.and_(self._builder.and_(nonzero, opposite_signs), finite_divisor)
        return self._builder.select(
            adjust, self._builder.fadd(remainder, right, name="floor_remainder"), remainder, name="value"
        )

    def _emit_integer_power(self, base: ir.Value, exponent: ir.Value) -> ir.Value:
        function = self._builder.function
        initial_block = function.append_basic_block("power_initial")
        loop_block = function.append_basic_block("power_loop")
        result_block = function.append_basic_block("power_result")
        even_block = function.append_basic_block("power_even")
        odd_block = function.append_basic_block("power_odd")
        join_block = function.append_basic_block("power_join")
        square_block = function.append_basic_block("power_square")
        done_block = function.append_basic_block("power_done")

        negative = self._builder.icmp_signed("<", exponent, ir.Constant(exponent.type, 0), name="negative_exponent")
        self._builder.cbranch(negative, self._trap_target("negative_exponent"), initial_block)  # type: ignore[attr-defined]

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
        proven: Collection[str] = (),
    ) -> ir.Value:
        if "overflow" in proven:
            plain = {"+": self._builder.add, "-": self._builder.sub, "*": self._builder.mul}
            return plain[operator](left, right, name=result_name)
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
        self._trap_if(overflowed, "integer_overflow")  # type: ignore[attr-defined]
        return self._builder.extract_value(result, 0, name=result_name)

    def _is_complex_value(self, value):
        return (
            isinstance(value.type, ir.PointerType)
            and isinstance(value.type.pointee, ir.IdentifiedStructType)
            and value.type.pointee.name == "sigil.complex"
        )

    def _emit_complex_binary(self, operator, left, right):
        complex_type = self._complex_type
        slot = self._entry_alloca(complex_type, "c_tmp")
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
            real_l, imag_l, left_scale = self._scaled_complex(real_l, imag_l)
            real_r, imag_r, right_scale = self._scaled_complex(real_r, imag_r)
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
            undo = self._builder.fdiv(right_scale, left_scale, name="c_scale")
            for _ in range(2):
                new_real, new_imag = (self._builder.fmul(part, undo, name="c_div") for part in (new_real, new_imag))
        else:
            raise self._error(f"Unsupported complex operator '{operator}'")
        result = ir.Constant(complex_type, None)
        result = self._builder.insert_value(result, new_real, 0, name="c_new")
        result = self._builder.insert_value(result, new_imag, 1, name="c_new")
        self._builder.store(result, slot)
        return slot

    def _scaled_complex(self, real, imag):
        """Multiply two parts twice by a power of two when their products would overflow or vanish.

        Returns the parts and that power, which is 1 for all usual numbers. Half of the scale at a time keeps it
        finite when a quotient needs it from both of its operands.
        """
        builder = self._builder
        fabs = self.module.declare_intrinsic("llvm.fabs", [ir.DoubleType()])
        sizes = [builder.call(fabs, (part,), name="c_size") for part in (real, imag)]
        number = partial(ir.Constant, ir.DoubleType())
        large = builder.or_(*(builder.fcmp_ordered(">", size, number(2.0**500)) for size in sizes))
        small = builder.and_(*(builder.fcmp_ordered("<", size, number(2.0**-450)) for size in sizes))
        scale = builder.select(small, number(2.0**300), number(1.0), name="c_scale")
        scale = builder.select(large, number(2.0**-300), scale, name="c_scale")
        for _ in range(2):
            real, imag = (builder.fmul(part, scale, name="c_scaled") for part in (real, imag))
        return real, imag, scale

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
        self._trap_if(self._builder.fcmp_ordered("==", denom, zero, name="c_divz"), "complex_div_zero")  # type: ignore[attr-defined]
