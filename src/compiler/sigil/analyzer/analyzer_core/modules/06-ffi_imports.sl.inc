    fn register_extern(self, wrapper: Node) -> None:
        let node = wrapper.children.get(wrapper.children.len() - 1)
        let abi = wrapper.children.get(0).value
        let exported = node.kind != 'ExternDeclaration'
        let category = exported ? 'C export' : 'extern'
        let original = node.value
        let name = wrapper.children.len() == 3 ? wrapper.children.get(1).value : original
        if abi != 'C':
            self.error(node.token, 'E0332', `Unsupported ABI '{abi}'; only 'C' is supported`)
            return
        if not is_c_identifier(name):
            self.error(node.token, 'E0332', `C name '{name}' of {category} '{original}' is not a C identifier`)
            return
        if name == 'main' or original == 'main' or name.starts_with('sigil_'):
            self.error(node.token, 'E0332', `{category} '{name}' uses a name reserved for the program entry point and runtime`)
            return
        if exported:
            self.register_c_export(node, name)
            return
        if node.children.len() != 5:
            self.skip(node.token)
            return
        if node.children.get(3).children.len() != 0:
            self.error(node.token, 'E0332', `extern '{original}' cannot be generic`)
            return
        let params = node.children.get(0)
        let formal: list[Node] = []
        let kinds: list[string] = []
        let machine: list[string] = []
        let variadic = false
        let unresolved = false
        for param in params.children:
            if param.kind == 'Variadic':
                variadic := true
                continue
            if param.children.len() > 1:
                self.error(node.token, 'E0332', `extern '{original}' cannot have default arguments`)
                return
            let annotation = param.children.get(0)
            let builtin_callback = not self.records.named_type('cfn') and not self.records.contains('cfn')
            if builtin_callback and self.nested_c_callback(annotation):
                self.error(node.token, 'E0350', `Parameter '{param.value}' nests a cfn type; a C callback must be a parameter type itself`)
                return
            let callback = annotation.value == 'cfn' and builtin_callback
            let raw_pointer = annotation.value == 'ptr' and annotation.children.len() == 0 and not self.records.named_type('ptr')
            let kind = callback ? self.c_callback_type(annotation, param, node.token) : raw_pointer ? 'ptr' : self.annotation(annotation)
            if kind == '':
                unresolved := true
                continue
            if not is_c_scalar(kind) and not is_c_pointer(kind) and not is_c_callback(kind) and kind != 'string':
                self.error(node.token, 'E0333', `Parameter '{param.value}' of type {self.records.shown(kind, source_types=true)} cannot cross the C boundary`,
                           help=self.records.base(kind) == 'Matrix' ?
                                'A matrix has no C layout yet: pass its elements one by one, or copy them into memory that C owns' :
                                'Use a C scalar, ptr[T] or cstring, or string for a C string argument')
                return
            formal.append(param)
            kinds.append(kind)
            machine.append(c_llvm_type(kind))
        let returns = node.children.get(1).children
        let kind = returns.len() == 0 ? 'none' : self.annotation(returns.get(0))
        if kind == '' or unresolved:
            return
        if kind != 'none' and not is_c_scalar(kind) and not is_c_pointer(kind):
            self.error(node.token, 'E0333', `Return type {self.records.shown(kind, source_types=true)} cannot cross the C boundary`,
                       help='Return a C scalar, ptr[T], cstring or None; convert a cstring with string(...)')
            return
        if kinds.contains('string') and is_c_pointer(kind):
            self.error(node.token, 'E0333', `extern '{original}' takes a string and returns {kind}, which may point into the temporary C string freed after the call`,
                       help='Pass a C-owned buffer, a ptr[byte] or cstring that C allocated, instead of string')
            return
        let effects = node.children.get(4)
        let blocking = false
        for declared_effect in effects.children:
            if declared_effect.value != 'Blocking':
                if self.effect_catalog.get(declared_effect.value) is None:
                    self.error(node.token, 'E0361', `Unknown effect '{declared_effect.value}'`)
                else:
                    self.error(node.token, 'E0336', `extern '{original}' can only declare the Blocking effect`)
                return
            blocking := true
        let declared = compiler_c_signature(name)
        if declared != '' and (variadic or declared != `{','.join(machine)}->{c_llvm_type(kind)}`):
            let parts = declared.split('->')
            let parameters = ', '.join(parts.get(0).split(','))
            self.error(node.token, 'E0335', `extern '{name}' conflicts with the declaration the compiler uses`,
                       note=`The compiler declares {name}({parameters}) -> {parts.get(1)}`)
            return
        if self.functions.get(original, -1) >= 0 or self.imported_name(original):
            self.error(node.token, 'E0360', `Function '{original}' already declared`)
            return
        let signature = Signature(original, node.token, formal, kinds, kind, [], self.empty_generics)
        signature.module_name := self.module_name
        signature.c_import_name := name
        signature.c_variadic := variadic
        signature.blocking := blocking
        signature.pure := effects.value == 'explicit' and not blocking
        signature.finish_parameter := self.finish_parameters.get(original, '')
        let own = self.exports.c_imports.get(name)
        if not self.check_c_export_conflicts(name, node.token, self.exports, exporting=false):
            return
        if own is Signature and (variadic != own.c_variadic or kinds != own.parameter_types or kind != own.return_type):
            self.error(node.token, 'E0335', `C symbol '{name}' is declared with two different signatures`)
            return
        for imported_unit in self.modules.values():
            if not self.check_c_export_conflicts(name, node.token, imported_unit, exporting=false):
                return
            let previous = imported_unit.c_imports.get(name)
            if previous is Signature and (variadic != previous.c_variadic or kinds != previous.parameter_types or kind != previous.return_type):
                self.error(node.token, 'E0335', `C symbol '{name}' is declared with two different signatures`)
                return
        self.exports.c_imports.set(name, signature)
        self.functions.set(original, self.signatures.len())
        self.signatures.append(signature)

    fn check_c_export_conflicts(self, name: string, token: Token, scope: ModuleExports, exporting: bool) -> bool:
        if self.module_name == '':
            return true
        let exported = scope.c_exports.get(name) is Signature
        let position = Token { ...token, end_column: 0 }
        if exported and exporting:
            self.error(position, 'E0335', `C symbol '{name}' is exported twice`)
            return false
        if exported or exporting and scope.c_imports.get(name) is Signature:
            self.error(position, 'E0335', `C symbol '{name}' is both exported and imported as an extern`)
            return false
        return true

    fn register_c_export(self, node: Node, name: string) -> None:
        if reserved_c_name(name):
            self.error(node.token, 'E0332', `C export '{name}' is a C or C++ keyword or reserved name`,
                       help='A C header cannot declare this name; give the export another C name with as \'...\'')
            return
        if node.children.len() != 0 and node.children.get(0).kind == 'Parameters':
            if node.children.get(3).children.len() != 0:
                self.error(node.token, 'E0332', `C export '{node.value}' cannot be generic`)
                return
            for parameter in node.children.get(0).children:
                if parameter.kind == 'Variadic':
                    self.error(node.token, 'E0332', `C export '{node.value}' cannot be variadic`)
                    return
                if parameter.children.len() > 1:
                    self.error(node.token, 'E0332', `C export '{node.value}' cannot have default arguments`)
                    return
            if node.children.get(0).value.starts_with('async+') or node.children.get(4).children.len() != 0:
                self.error(node.token, 'E0336', `C export '{node.value}' must be effect-pure`)
                return
        let index = self.signatures.len()
        self.register(node)
        if self.signatures.len() == index:
            return
        let signature = self.signatures.get(index)
        for position in 0..signature.parameter_types.len():
            let kind = signature.parameter_types.get(position)
            if not is_c_scalar(kind) and not is_c_pointer(kind):
                let parameter = signature.parameters.get(position).value
                let shown = self.records.shown(kind, source_types=true)
                self.error(node.token, 'E0333', `Parameter '{parameter}' of type {shown} cannot cross the C boundary`,
                           help='Use a C scalar, ptr[T] or cstring')
                return
        let returns = signature.return_type
        if returns != 'none' and not is_c_scalar(returns) and not is_c_pointer(returns):
            let shown = self.records.shown(returns, source_types=true)
            self.error(node.token, 'E0333', `Return type {shown} cannot cross the C boundary`,
                       help='Return a C scalar, ptr[T], cstring or None; convert a cstring with string(...)')
            return
        if runtime_c_name(name):
            self.error(node.token, 'E0335', `C export '{name}' would replace the C library function the program itself uses`,
                       help='Give the export another name')
            return
        if not self.check_c_export_conflicts(name, node.token, self.exports, exporting=true):
            return
        for unit in self.modules.values():
            if not self.check_c_export_conflicts(name, node.token, unit, exporting=true):
                return
        signature.c_export_name := name
        self.exports.c_exports.set(name, signature)

    fn c_variadic_argument(self, argument: Node, returns: string) -> string:
        let operand = argument.kind == 'UnaryExpression' and argument.children.len() > 0 ? argument.children.get(0) : argument
        let expected = operand.kind == 'FloatLiteral' ? 'float64' : ''
        let actual = self.expression_type(argument, expected)
        if actual == '':
            return ''
        if actual not in ['int32', 'int64', 'float64', 'string'] and not is_c_pointer(actual):
            self.error(argument.token, 'E0334', `A variadic C argument cannot have type {self.records.shown(actual, source_types=true)}`,
                       help='Pass int32, int64, float64, ptr[T], cstring or string; convert others, as in int32(value)')
            return ''
        if actual == 'string' and is_c_pointer(returns):
            self.error(argument.token, 'E0334', `A string argument cannot be passed to a variadic C call that returns {self.records.shown(returns, source_types=true)}`,
                       help='The result may point into the temporary C string; pass a C-owned buffer instead')
            return ''
        return actual

    fn validate_c_record(self, node: Node, layout: RecordLayout) -> None:
        let problems: list[string] = []
        if layout.generics.names.len() != 0:
            problems.append('cannot be generic')
        if layout.fields.len() == 0:
            problems.append('needs at least one field')
        if reserved_c_name(node.value):
            problems.append('has a name that C reserves')
        for field in layout.fields:
            if reserved_c_name(field.name):
                problems.append(`has field '{field.name}', a name that C reserves`)
            if not self.records.c_memory_kind(field.kind):
                let shown = self.records.shown(field.kind, source_types=true)
                problems.append(`has field '{field.name}' of type {shown}, which is not a C type`)
        for problem in problems:
            let token = Token { ...node.token, end_column: 0 }
            self.error(token, 'E0352', `@repr(C) record '{node.value}' {problem}`,
                       help='A C struct field is a C scalar, ptr[T], cstring or another @repr(C) record')
