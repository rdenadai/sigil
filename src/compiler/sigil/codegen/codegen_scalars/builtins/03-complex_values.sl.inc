    fn pack_complex(self, real: string, imag: string) -> string:
        let real_part = self.output(`insertvalue {COMPLEX_VALUE} zeroinitializer, double {real}, 0`)
        return self.output(`insertvalue {COMPLEX_VALUE} {real_part}, double {imag}, 1`)

    fn complex_parts(self, value: string) -> tuple[string, string]:
        let real = self.output(`extractvalue {COMPLEX_VALUE} {value}, 0`)
        let imag = self.output(`extractvalue {COMPLEX_VALUE} {value}, 1`)
        return (real, imag)

    fn complex_cast(self, node: Node) -> Result[Operand, CodegenError]:
        if node.children.len() != 2:
            return Err(unsupported(node))
        let real = node.children.get(0)
        let imag = node.children.get(1)
        if imag.kind == 'ImplicitFloat' and refinement_storage(self.node_kind(real)) == 'string':
            return self.complex_from_text(try self.expression(real), node.token)
        let a = try self.coerce(try self.expression(real), 'float64', real)
        let b = try self.coerce(try self.expression(imag), 'float64', imag)
        return Ok(Operand { kind: 'complex', value: self.pack_complex(a, b) })

    fn complex_from_text(self, text: Operand, token: Token) -> Result[Operand, CodegenError]:
        let slot = self.entry_slot(COMPLEX_VALUE)
        let place = (token.line << 32) | token.column
        self.native_declarations.set('sigil_parse_complex_value', 'declare void @sigil_parse_complex_value(ptr, ptr, i64, ptr)')
        self.lines.append(`    call void @sigil_parse_complex_value(ptr {text.value}, ptr @{self.source_label}, i64 {place}, ptr {slot})`)
        self.release(text)
        return Ok(Operand { kind: 'complex', value: self.output(`load {COMPLEX_VALUE}, ptr {slot}`) })

    fn complex_unary(self, node: Node) -> Result[Operand, CodegenError]:
        let operand = try self.expression(node.children.get(0))
        if node.token.kind == '+':
            return Ok(operand)
        let (real, imag) = self.complex_parts(operand.value)
        let a = self.output(`fsub double 0.0, {real}`)
        let b = self.output(`fsub double 0.0, {imag}`)
        return Ok(Operand { kind: 'complex', value: self.pack_complex(a, b) })

    # Scale both components by the same exact power of two before
    # forming products. Split the scale in half so its ratio stays finite.
    fn complex_scale(self, real: string, imag: string) -> string:
        self.native_declarations.set('llvm.fabs.f64', 'declare double @llvm.fabs.f64(double)')
        let x = self.output(`call double @llvm.fabs.f64(double {real})`)
        let y = self.output(`call double @llvm.fabs.f64(double {imag})`)
        # Either above 2^500 or both below 2^-450.
        let large_x = self.output(`fcmp ogt double {x}, 0x5F30000000000000`)
        let large_y = self.output(`fcmp ogt double {y}, 0x5F30000000000000`)
        let large = self.output(`or i1 {large_x}, {large_y}`)
        let small_x = self.output(`fcmp olt double {x}, 0x23D0000000000000`)
        let small_y = self.output(`fcmp olt double {y}, 0x23D0000000000000`)
        let small = self.output(`and i1 {small_x}, {small_y}`)
        # Apply 2^300 or 2^-300 twice, as in the reference compiler.
        let up = self.output(`select i1 {small}, double 0x52B0000000000000, double 1.0`)
        return self.output(`select i1 {large}, double 0x2D30000000000000, double {up}`)

    fn double_scale(self, value: string, scale: string) -> string:
        let first = self.output(`fmul double {value}, {scale}`)
        return self.output(`fmul double {first}, {scale}`)

    fn complex_binary(self, node: Node, operator: string, left: string, right: string) -> Result[Operand, CodegenError]:
        let (a, b) = self.complex_parts(left)
        let (c, d) = self.complex_parts(right)
        let real = ''
        let imag = ''
        if operator in ['+', '-']:
            let instruction = operator == '+' ? 'fadd' : 'fsub'
            real := self.output(`{instruction} double {a}, {c}`)
            imag := self.output(`{instruction} double {b}, {d}`)
        else if operator in ['*', '/']:
            let undo = ''
            if operator == '/':
                let left_scale = self.complex_scale(a, b)
                let right_scale = self.complex_scale(c, d)
                a := self.double_scale(a, left_scale)
                b := self.double_scale(b, left_scale)
                c := self.double_scale(c, right_scale)
                d := self.double_scale(d, right_scale)
                undo := self.output(`fdiv double {right_scale}, {left_scale}`)
            let ac = self.output(`fmul double {a}, {c}`)
            let bd = self.output(`fmul double {b}, {d}`)
            let ad = self.output(`fmul double {a}, {d}`)
            let bc = self.output(`fmul double {b}, {c}`)
            if operator == '*':
                real := self.output(`fsub double {ac}, {bd}`)
                imag := self.output(`fadd double {ad}, {bc}`)
            else:
                let cc = self.output(`fmul double {c}, {c}`)
                let dd = self.output(`fmul double {d}, {d}`)
                let denominator = self.output(`fadd double {cc}, {dd}`)
                let zero = self.output(`fcmp oeq double {denominator}, 0.0`)
                self.constants.set('.complex_zero_divisor', 'complex division by zero')
                self.guard(zero, '.complex_zero_divisor', node.token)
                let real_numerator = self.output(`fadd double {ac}, {bd}`)
                let imag_numerator = self.output(`fsub double {bc}, {ad}`)
                real := self.output(`fdiv double {real_numerator}, {denominator}`)
                imag := self.output(`fdiv double {imag_numerator}, {denominator}`)
                real := self.double_scale(real, undo)
                imag := self.double_scale(imag, undo)
        else:
            return Err(unsupported(node))
        return Ok(Operand { kind: 'complex', value: self.pack_complex(real, imag) })

    fn equal_complexes(self, left: string, right: string) -> string:
        let (a, b) = self.complex_parts(left)
        let (c, d) = self.complex_parts(right)
        let same_real = self.output(`fcmp oeq double {a}, {c}`)
        let same_imag = self.output(`fcmp oeq double {b}, {d}`)
        return self.output(`and i1 {same_real}, {same_imag}`)

    fn complex_text(self, value: string) -> Operand:
        let (real, imag) = self.complex_parts(value)
        self.native_declarations.set('sigil_format_complex', 'declare ptr @sigil_format_complex(double, double)')
        let text = self.output(`call ptr @sigil_format_complex(double {real}, double {imag})`)
        return Operand { kind: 'string', value: text, owned: true }
