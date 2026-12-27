from analyzer_comptime_eval import ConstantEvaluator
from analyzer_comptime_math import ConstantValue, constant_cast
from analyzer_core import ScalarAnalysis
from analyzer_local_purity import prove_local_purity
from analyzer_records import ModuleExports
from analyzer_scalars import integer_type
from analyzer_symbols import Annotation, Signature
from compiler_diagnostics import Diagnostic
from parser_ast import Node

fn annotation_site(node: Node) -> string:
    return `{node.token.line}:{node.token.column}:{node.kind}:{node.value}`

fn scalar_candidate(kind: string) -> bool:
    return kind in ['bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']

class ComptimeLint:
    analysis: ScalarAnalysis
    evaluator: ConstantEvaluator
    annotations: map[string, Annotation] = {}
    purity: map[string, bool] = {}
    findings: list[Diagnostic] = []
    attempts: int64 = 0

    fn new(analysis: ScalarAnalysis, evaluator: ConstantEvaluator):
        self.analysis = analysis
        self.evaluator = evaluator
        for annotation in analysis.annotations:
            let site = `{annotation.token.line}:{annotation.token.column}:{annotation.kind}:{annotation.value}`
            if not self.annotations.contains(site) or annotation.reference_name != '':
                self.annotations.set(site, annotation)

    fn routine(self, node: Node) -> Option[Signature]:
        let info = self.annotations.get(annotation_site(node))
        if info is not Annotation or info.reference_module.starts_with('@'):
            return None
        let home = info.reference_module == '' or info.reference_module == self.analysis.module_name
        let source = home ? self.analysis.exports : self.analysis.modules.get(info.reference_module)
        if source is ModuleExports:
            return source.proof_functions.get(info.reference_name == '' ? node.value : info.reference_name)
        return None

    fn verified_purity(self, routine: Signature) -> bool:
        let label = `{routine.module_name}:{routine.name}`
        let known = self.purity.get(label)
        if known is bool:
            return known
        let unit = self.analysis.modules.get(routine.module_name, self.analysis.exports)
        let valid = routine.pure or prove_local_purity(routine, routine.module_name, unit, self.analysis.modules) is None
        self.purity.set(label, valid)
        return valid

    fn known_inputs(self, node: Node, values: map[string, ConstantValue]) -> bool:
        if node.kind == 'Identifier':
            let info = self.annotations.get(annotation_site(node))
            if info is Annotation and info.binding_index >= 0:
                let binding = self.analysis.bindings.get(info.binding_index)
                let value = binding.integer_value
                if binding.mutable or value is None or not integer_type(binding.type_name):
                    return false
                values.set(binding.name, ConstantValue(binding.type_name, value ?? 0))
        for child in node.children:
            if not self.known_inputs(child, values):
                return false
        return true

    fn valid_value(self, kind: string, value: ConstantValue) -> bool:
        if value.kind != kind or value.text.len() > 4096:
            return false
        return match constant_cast(kind, value):
            Ok(_) => true
            Err(_) => false

    fn qualify(self, node: Node, call: Node, name: string) -> bool:
        if self.attempts >= 256:
            return false
        let info = self.annotations.get(annotation_site(node))
        if info is not Annotation or not scalar_candidate(info.inferred):
            return false
        let routine = self.routine(node)
        if (routine is not Signature or routine.native_intrinsic != '' or routine.c_import_name != '' or
            routine.asynchronous or routine.blocking or routine.effects.len() != 0 or routine.proof_only or
            not self.verified_purity(routine)):
            return false
        let explicit = false
        for part in call.children:
            if part.kind == 'TypeArguments':
                explicit := true
            else:
                let argument = part.kind == 'NamedArgument' ? part.children.get(0) : part
                let held = self.annotations.get(annotation_site(argument))
                if held is not Annotation or not scalar_candidate(held.inferred):
                    return false
        if routine.generics.names.len() != 0 and not explicit and call.kind != 'IndexedCall':
            return false
        let values: map[string, ConstantValue] = {}
        if not self.known_inputs(node, values):
            return false
        self.attempts += 1
        let outcome = self.evaluator.expression(node, values, info.inferred)
        let valid = match outcome:
            Ok(value) => self.valid_value(info.inferred, value)
            Err(_) => false
        if valid:
            let tick = '`'
            self.findings.append(Diagnostic { stage: 'lint', rule: 'comptime-candidate', code: 'L0401',
                message: 'this call can run at compile time', line: node.token.line,
                column: node.token.column, end_column: node.token.end_column,
                help: `write {tick}comptime {name}(...){tick}` })
        return valid

    fn visit(self, node: Node, repeated: bool) -> None:
        if node.kind == 'ComptimeExpression':
            return
        if node.kind == 'PipeExpression':
            self.visit(node.children.get(0), repeated)
            for index in 1..node.children.len():
                for argument in node.children.get(index).children:
                    self.visit(argument, repeated)
            return
        if repeated and node.kind in ['CallExpression', 'IndexedCall'] and self.qualify(node, node, node.value):
            return
        if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
            let member = node.children.get(0)
            if member.kind == 'CallExpression':
                if not repeated or not self.qualify(node, member, `{node.value}.{member.value}`):
                    for argument in member.children:
                        self.visit(argument, repeated)
                return
        for index in 0..node.children.len():
            let child = node.children.get(index)
            let loop_body = node.kind == 'LoopStatement' or (node.kind == 'ForStatement' and index == 2)
            self.visit(child, repeated or loop_body)

export fn comptime_findings(nodes: list[Node], analysis: ScalarAnalysis) -> list[Diagnostic]:
    let lint = ComptimeLint(analysis, analysis.comptime_evaluator())
    for node in nodes:
        let declaration = node.kind == 'ExportDeclaration' and node.value == 'declaration' ? node.children.get(0) : node
        lint.visit(declaration, declaration.kind == 'ConstantDeclaration')
    return lint.findings
