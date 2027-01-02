    invalid_overrides: int64 = 0

    pub fn analyze(self, source: list[Node]) -> None:
        self.capture_purity := not self.capture_types and self.purity_annotations_needed(source)
        self.install_standard_intrinsics(source)
        if self.module_name != '':
            self.exports.layouts := self.records
            self.exports.class_catalog := self.classes
            self.exports.numeric_expansions := self.numeric_expansions
        let nodes: list[Node] = []
        let exported: list[Node] = []
        for node in source:
            if self.module_name != '' and node.kind == 'ImportStatement':
                self.import_module(node)
            else if self.module_name == '' or node.kind != 'ModuleDeclaration':
                let declaration = self.strip_finishes(self.unwrap_derived(node))
                if self.module_name != '' and declaration.kind == 'ExportDeclaration' and declaration.value == 'declaration':
                    let subject = self.strip_finishes(declaration.children.get(0))
                    nodes.append(subject)
                    exported.append(subject)
                else:
                    nodes.append(declaration)
        self.records.collect_value_names(nodes)
        self.install_refinement_error(nodes)
        for node in nodes:
            if node.kind in ['TypeAliasDeclaration', 'RefinementDeclaration']:
                if self.records.named_type(node.value) or self.imported_name(node.value):
                    self.error(node.token, 'E0360', `Type '{node.value}' already declared`)
                    return
                self.records.declare_alias(node)
                if node.kind == 'RefinementDeclaration':
                    self.records.declare_refinement(node, self.record_identity(node.value))
        let final_numbers = self.resolve_declaration_lengths(nodes)
        self.register_effect_names(nodes)
        self.declare_classes(nodes)
        if self.deferred_comptime:
            for item in nodes:
                if item.kind == 'ConstantDeclaration' and item.children.len() != 0:
                    if item.children.get(item.children.len() - 1).kind == 'ComptimeExpression':
                        self.pending_module_values.add(item.value)
                else if item.kind == 'DestructuringDeclaration' and item.value == 'const':
                    self.pending_pattern(item.children.get(1), item.children.get(0), self.pending_module_values)
        self.register_layouts(nodes)
        if self.errors.len() != self.invalid_overrides or self.unsupported is not None:
            return
        for node in nodes:
            if node.kind in ['TypeAliasDeclaration', 'RefinementDeclaration']:
                let resolved = self.records.alias_type(node.value)
                let valid = match resolved:
                    Ok(_) => true
                    Err(issue) => self.annotation_issue(issue) != ''
                if not valid:
                    return
        for node in nodes:
            if node.kind == 'EffectDeclaration':
                self.declare_effect(node)
        for layout in self.class_order:
            self.set_generic_bounds(layout.node.children.get(0), layout.node.token, layout.generics)
        for layout in self.class_order:
            self.resolve_class_order(layout)
        self.declare_members_in_order(nodes)
        let derived: set[string] = {}
        for layout in self.class_order:
            self.install_class_derives(layout, derived)
        for layout in self.class_order:
            self.check_derived_methods(layout)
        for layout in self.class_order:
            self.validate_class(layout)
            self.validate_abstract_methods(layout)
            self.check_inherited_clone(layout)
            self.check_hash_method(layout)
            self.check_class_collection_fields(layout)
            self.check_finish_overrides(layout)
            if self.errors.len() == 0:
                self.validate_abstract_super(layout)
        if self.errors.len() == 0 and self.unsupported is None:
            for layout in self.class_order:
                self.inherit_constructor(layout)
        for generated in self.refinement_functions(nodes):
            self.generated_functions.append(generated)
        # Comparable conformance participates in checking user signatures.
        for generated in self.add_record_derives(nodes):
            self.generated_functions.append(generated)
        let invoked: set[string] = {}
        let scanned = false
        # An invalidated length is a known module name, not an unknown type.
        for node in nodes:
            if node.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                self.module_number_names.add(node.value)
            if node.kind == 'DestructuringDeclaration':
                let _ = self.collect_initializer_writes(node.children.get(1), self.module_number_names, {}, target_pattern=true)
        self.signature_phase := true
        for node in nodes:
            if node.kind in ['MainDeclaration', 'FunctionDeclaration', 'ExternWrapper']:
                self.register_with_lengths(node, final_numbers)
            else if self.record_needs_lengths(node) and not self.record_needs_inference(node):
                let layout = self.records.get(node.value)
                if layout is RecordLayout:
                    self.define_record(node, layout)
            else if node.kind == 'Decorator':
                let subject = node
                loop subject.kind == 'Decorator':
                    subject := subject.children.get(1)
                if subject.kind == 'ExternWrapper':
                    let routine = subject.children.get(subject.children.len() - 1)
                    let category = routine.kind == 'ExternDeclaration' ? 'extern' : 'C export'
                    self.error(routine.token, 'E0332', `{category} '{routine.value}' cannot be decorated`)
            else:
                scanned := self.track_module_numbers(node, nodes, invoked, scanned)
        self.define_inferred_records(nodes)
        # A field whose length depends on comptime can add an initializer
        # during registration. Derive and register helpers after all fields exist.
        for generated in self.add_record_derives(nodes, delayed=true):
            self.generated_functions.append(generated)
        for generated in self.generated_functions:
            nodes.append(generated)
            self.register_with_lengths(generated, final_numbers)
        self.type_inferred_initializers()
        self.signature_phase := false
        for issue in self.rejected_parameters:
            let _ = self.annotation_issue(issue)
        # Numeric suffix templates can call the generated refinement cast.
        self.bind_refinement_functions(nodes)
        if not self.check_numeric_dependencies(nodes):
            return
        for node in nodes:
            if node.kind == 'LiteralDeclaration' and not self.numeric_needs_values(node.children.get(1)):
                self.declare_numeric_literal(node)
        self.bind_record_derives(nodes)
        # A field default can depend on a generated refinement predicate.
        for layout in self.class_order:
            self.check_derived_methods(layout, defaults=true)
        self.bind_record_initializers()
        self.check_derived_ordering(nodes)
        # A signature mismatch still leaves complete method tables for
        # independent declarations. Structural failures remain fatal.
        if self.errors.len() != self.invalid_overrides or self.unsupported is not None:
            return
        self.enable_recursion_checks()
        if self.errors.len() != self.invalid_overrides:
            return
        for layout in self.class_order:
            for field in layout.static_fields.values():
                if field.eager:
                    if field.node.children.get(0).kind != 'TypeAnnotation':
                        self.static_initializer(layout, field)
                    self.report_static_binding(field)
        for item in nodes:
            let node = item.kind == 'ExternWrapper' ? item.children.get(item.children.len() - 1) : item
            if node.kind == 'MainDeclaration' or node.kind == 'FunctionDeclaration':
                self.statics.context := `function:{node.value}`
                self.function_body(self.signatures.get(self.functions.get(node.value, 0)))
                self.statics.context := ''
            else if node.kind == 'ClassDeclaration':
                let layout = self.classes.get(self.records.class_types.get(node.value, ''))
                if layout is ClassLayout:
                    self.class_body(layout)
                else:
                    self.skip(node.token)
            else if self.module_name != '' and node.kind == 'ExportDeclaration' and node.value == 'names':
                for item in node.children:
                    self.publish(item.value, item.token)
            else if node.kind == 'LiteralDeclaration' and self.numeric_needs_values(node.children.get(1)):
                self.declare_numeric_literal(node)
            else if node.kind == 'TestDeclaration':
                self.analyze_test(node)
            else if node.kind == 'RecordDeclaration':
                self.check_refined_defaults(node)
                # Check invariants in declaration order, just like function
                # contracts, so earlier module constants are in scope.
                let layout = self.records.get(node.value)
                if layout is RecordLayout:
                    self.check_record_default_fields(node, layout)
                    if layout.invariants.len() > 0:
                        self.analyze_record_invariants(layout)
            else if node.kind == 'ProtocolDeclaration':
                self.protocol_defaults(node)
            else if node.kind == 'EnumDeclaration':
                if self.records.enum_type(node.value) is None:
                    self.skip(node.token)
                else:
                    for index in 1..node.children.len():
                        self.check_refined_defaults(node.children.get(index))
            else if node.kind != 'RecordDeclaration' and node.kind != 'RefinementDeclaration' and node.kind != 'ProtocolDeclaration' and node.kind != 'EnumDeclaration' and node.kind != 'LiteralDeclaration' and node.kind != 'ExternDeclaration' and node.kind != 'EffectDeclaration':
                let name = `statement:{node.token.line}:{node.token.column}`
                self.statics.roots.append(StaticRoot { name: name, token: node.token })
                self.statics.context := name
                let _ = self.statement(node)
                self.statics.context := ''
        if self.module_name != '':
            for declaration in exported:
                if declaration.kind == 'LiteralDeclaration':
                    # Literal suffixes and ordinary values have separate
                    # namespaces and can share an exported spelling.
                    let template = self.numeric_literals.get(declaration.value)
                    if template is Node:
                        self.exports.numeric_templates.set(declaration.value, template)
                        self.publish_numeric_names(template.children.get(1))
                else if declaration.kind == 'DestructuringDeclaration':
                    self.publish_pattern(declaration.children.get(1))
                else if declaration.kind == 'ExternWrapper':
                    let subject = declaration.children.get(declaration.children.len() - 1)
                    self.publish(subject.value, subject.token)
                else:
                    self.publish(declaration.value, declaration.token)
        if self.errors.len() == 0 and self.unsupported is None:
            self.validate_constructor_dispatches()
            self.check_measured_cycles()
        if self.errors.len() == 0 and self.unsupported is None:
            for check in self.collection_checks:
                # A generic conversion may be analyzed after its first call.
                # Check every erased record with the concrete bindings at that site.
                for (source, target) in check.signature.boxed_records:
                    let concrete = self.records.substitute(source, check.bindings)
                    let interface_kind = self.records.substitute(target, check.bindings)
                    if not self.check_record_boxing(concrete, interface_kind, check.token, specialized=true):
                        break
                for index in check.checked..check.signature.type_uses.len():
                    let kind = self.records.substitute(check.signature.type_uses.get(index), check.bindings)
                    if self.checked_collection(kind, check.token) == '':
                        break
                let _ = self.check_matrix_sources(check.signature, check.bindings, check.token, check.checked_matrix_sources)
                let _ = self.check_order_uses(check.signature, check.bindings, check.token, check.checked_orders)
                for index in check.checked_comparisons..check.signature.comparison_uses.len():
                    let compared = self.records.substitute(check.signature.comparison_uses.get(index), check.bindings)
                    if not self.supports_comparing_tasks(compared, check.token) or not self.require_equality(compared, check.token):
                        break
                for index in check.checked_hashes..check.signature.hash_uses.len():
                    let kind = self.records.substitute(check.signature.hash_uses.get(index), check.bindings)
                    if not self.check_hashed_value(kind, check.token):
                        break
            self.link_defaults_through_calls(nodes)
            self.check_initializer_cycles()
            self.check_omitted_effects()
            self.validate_blocking_calls()
            for callback in self.c_callback_references:
                if callback.target.blocking:
                    self.error(callback.token, 'E0351', 'A C callback must be effect-pure, but it has Blocking')
            for signature in self.exports.c_exports.values():
                if signature.blocking:
                    let token = Token { ...signature.token, end_column: 0 }
                    self.error(token, 'E0336', `C export '{signature.name}' must be effect-pure, but it has Blocking`)
            self.validate_annotated_class_prints()
            self.check_owned_bodies()
            if self.module_name != '':
                self.publish_readonly_lists(nodes)
                self.publish_purity(nodes)
                self.check_changed_constants()
                let purity_start = self.errors.len()
                self.check_pure_callbacks()
                self.check_pure_protocol_dispatch()
                self.check_purity_promises()
                self.order_purity_issues(purity_start)
                self.check_contract_proofs()
                self.check_lemma_arguments()
                self.check_property_generators()
            self.validate_static_initialization()
            for layout in self.records.ordered:
                let path: set[string] = {}
                let recursive = self.records.cycle(layout.name, path)
                if recursive != '':
                    self.error(layout.token, 'E0379', `Recursive record field involving '{self.records.shown(recursive, source_types=true)}'`)
                    break
        else if self.errors.len() > 0:
            # Independent assignments still see effects already established by
            # the call graph, even if a different argument or field is invalid.
            self.infer_omitted_effects()
            self.check_blocking_assignments()
        # Range checks for independent literals survive errors elsewhere in the body.
        self.report_large_floats()
        # Each specialization contributes a separate purity proof. A
        # witness failure still leaves the complete call graph intact.
        if self.only_purity_issues():
            let prior = self.errors.len()
            self.check_type_flows()
            if prior == self.errors.len():
                self.check_specialized_copies()
                if self.errors.len() != 0 and self.only_purity_issues():
                    # This module cannot be published. Resolve its pending
                    # reads now, before the driver reports its diagnostics.
                    self.report_module_reads()
                    self.order_purity_issues(0)
        self.report_stale_callable_defaults()
        if self.errors.len() == 0:
            for issue in self.open_results:
                self.errors.append(issue)
