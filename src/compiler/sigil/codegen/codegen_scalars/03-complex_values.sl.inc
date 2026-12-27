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
        let a = try self.coerce(try self.expression(real), 'float64', real)
        let b = try self.coerce(try self.expression(imag), 'float64', imag)
        return Ok(Operand { kind: 'complex', value: self.pack_complex(a, b) })

    fn complex_unary(self, node: Node) -> Result[Operand, CodegenError]:
        let operand = try self.expression(node.children.get(0))
        if node.token.kind == '+':
            return Ok(operand)
        let (real, imag) = self.complex_parts(operand.value)
        let a = self.output(`fsub double 0.0, {real}`)
        let b = self.output(`fsub double 0.0, {imag}`)
        return Ok(Operand { kind: 'complex', value: self.pack_complex(a, b) })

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
