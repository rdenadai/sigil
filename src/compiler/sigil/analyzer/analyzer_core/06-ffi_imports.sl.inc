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
        if exported or node.children.len() != 5:
            self.skip(node.token)
            return
        if node.children.get(3).children.len() != 0:
            self.error(node.token, 'E0332', `extern '{original}' cannot be generic`)
            return
        let params = node.children.get(0)
        let kinds: list[string] = []
        let machine: list[string] = []
        for param in params.children:
            if param.kind == 'Variadic':
                self.skip(param.token)
                return
            if param.children.len() > 1:
                self.error(node.token, 'E0332', `extern '{original}' cannot have default arguments`)
                return
            let annotation = param.children.get(0)
            let kind = annotation.value == 'ptr' and annotation.children.len() == 0 and not self.records.named_type('ptr') ? 'ptr' : self.annotation(annotation)
            if kind == '':
                return
            if not is_c_scalar(kind) and not is_c_pointer(kind) and kind != 'string':
                self.error(node.token, 'E0333', `Parameter '{param.value}' of type {self.records.shown(kind)} cannot cross the C boundary`,
                           help='Use a C scalar, ptr[T] or cstring, or string for a C string argument')
                return
            kinds.append(kind)
            machine.append(c_llvm_type(kind))
        let returns = node.children.get(1).children
        let kind = returns.len() == 0 ? 'none' : self.annotation(returns.get(0))
        if kind == '':
            return
        if kind != 'none' and not is_c_scalar(kind) and not is_c_pointer(kind):
            self.error(node.token, 'E0333', `Return type {self.records.shown(kind)} cannot cross the C boundary`,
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
        if declared != '' and declared != `{','.join(machine)}->{c_llvm_type(kind)}`:
            let parts = declared.split('->')
            let parameters = ', '.join(parts.get(0).split(','))
            self.error(node.token, 'E0335', `extern '{name}' conflicts with the declaration the compiler uses`,
                       note=`The compiler declares {name}({parameters}) -> {parts.get(1)}`)
            return
        if self.functions.get(original, -1) >= 0 or self.imported_name(original):
            self.error(node.token, 'E0360', `Function '{original}' already declared`)
            return
        let signature = Signature(original, node.token, params.children, kinds, kind, [], self.empty_generics)
        signature.module_name := self.module_name
        signature.c_import_name := name
        signature.blocking := blocking
        signature.pure := effects.value == 'explicit' and not blocking
        signature.finish_parameter := self.finish_parameters.get(original, '')
        let own = self.exports.c_imports.get(name)
        if own is Signature and (kinds != own.parameter_types or kind != own.return_type):
            self.error(node.token, 'E0335', `C symbol '{name}' is declared with two different signatures`)
            return
        for imported_unit in self.modules.values():
            let previous = imported_unit.c_imports.get(name)
            if previous is Signature and (kinds != previous.parameter_types or kind != previous.return_type):
                self.error(node.token, 'E0335', `C symbol '{name}' is declared with two different signatures`)
                return
        self.exports.c_imports.set(name, signature)
        self.functions.set(original, self.signatures.len())
        self.signatures.append(signature)
