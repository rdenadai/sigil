from analyzer_effects import EffectOperations
from analyzer_symbols import Signature
from analyzer_core import ScalarAnalysis
from analyzer_classes import ClassField, ClassLayout, ClassMethod
from analyzer_records import CORE_BOUNDED, CORE_COLLECTION, CORE_CONTAINER, CORE_DEFAULT, CORE_EQUATABLE, CORE_HASHABLE, CORE_REVERSIBLE, CORE_INDEXABLE, CORE_SEQUENCE, CORE_ITERABLE, CORE_PARSABLE, CORE_SIZED, ModuleExports, RecordLayout
from lexer_core import scan, source_lines
from parser_ast import Node
from parser_core import Parser
import std.formats.encoding as encoding
import std.files.io as io
from std.files.io import IoError, IoReason

fn hex_text(value: string) -> string:
    return encoding.hex(encoding.utf8(value))

fn parse_tree(lines: list[string]) -> Result[list[Node], Error]:
    let scanner = scan(lines)
    if scanner.errors.len() > 0:
        let issue = scanner.errors.get(0)
        return Err(IoError { reason: IoReason.InvalidData, message: issue.message })
    let parsed = Parser(scanner.tokens).parse()
    if parsed.errors.len() > 0:
        let issue = parsed.errors.get(0)
        return Err(IoError { reason: IoReason.InvalidData, message: issue.message })
    return Ok(parsed.nodes)

export fn prelude_catalog(nodes: list[Node]) -> map[string, Node]:
    let entries: map[string, Node] = {}
    for node in nodes:
        if node.kind == 'ExportDeclaration' and node.value == 'declaration':
            let declaration = node.children.get(0)
            entries.set(declaration.value, declaration)
    return entries

fn emit_module(name: string, analysis: ScalarAnalysis, annotations: bool = true) -> None:
    print(`MODULE\t{name}`)
    for issue in analysis.errors:
        print('\t'.join(['SEMANTIC', issue.token.line.to_string(), issue.token.column.to_string(), issue.code, hex_text(issue.message),
                         hex_text(issue.note), hex_text(issue.help), issue.token.end_column.to_string()]))
    let unsupported = analysis.unsupported
    if unsupported is not None:
        let anchor = unsupported ?? analysis.signatures.get(0).token
        print('\t'.join(['UNSUPPORTED', anchor.line.to_string(), anchor.column.to_string()]))
    if annotations and analysis.errors.len() == 0 and unsupported is None:
        for effect_name in analysis.effect_catalog.keys():
            let catalog = analysis.effect_catalog.get(effect_name)
            if catalog is EffectOperations:
                print('\t'.join(['EFFECT', hex_text(effect_name)]))
                for name in catalog.operations.keys():
                    let signature = catalog.operations.get(name)
                    if signature is Signature:
                        let fields = ['EFFECT_OPERATION', hex_text(effect_name), hex_text(name), hex_text(signature.return_type)]
                        for parameter in signature.parameter_types:
                            fields.append(hex_text(parameter))
                        print('\t'.join(fields))
        for name in analysis.records.protocols.keys():
            let interface_layout = analysis.records.protocol_layout(name)
            let prelude = name in [CORE_BOUNDED, CORE_COLLECTION, CORE_CONTAINER, CORE_DEFAULT, CORE_EQUATABLE,
                                   CORE_HASHABLE, CORE_REVERSIBLE, CORE_INDEXABLE, CORE_SEQUENCE, CORE_ITERABLE, CORE_PARSABLE, CORE_SIZED,
                                   'sigil_module_3_std_8_language_4_core___Closeable', 'sigil_module_3_std_8_language_4_core___Error',
                                   'sigil_module_3_std_8_language_4_core___Stringable']
            if interface_layout is RecordLayout and (analysis.records.local_protocols.contains(name) or prelude):
                let fields = [prelude ? 'PRELUDE_PROTOCOL' : 'QUALIFIED_PROTOCOL', hex_text(name)]
                if not prelude:
                    fields.append(hex_text(interface_layout.source_name))
                for parameter in interface_layout.generics.names:
                    fields.append(hex_text(parameter))
                print('\t'.join(fields))
                for parent in interface_layout.parents:
                    print('\t'.join(['PROTOCOL_PARENT', hex_text(name), hex_text(parent)]))
                for field in interface_layout.fields:
                    print('\t'.join(['PROTOCOL_FIELD', hex_text(name), hex_text(field.name), hex_text(field.kind)]))
                for method_name in interface_layout.methods.keys():
                    let requirement = interface_layout.methods.get(method_name)
                    if requirement is ClassMethod:
                        let signature = requirement.signature
                        let method = ['PROTOCOL_METHOD', hex_text(name), hex_text(method_name), hex_text(signature.return_type),
                                      requirement.is_static ? 'static' : 'instance',
                                      signature.blocking ? 'blocking' : signature.pure ? 'pure' : 'ordinary']
                        for index in 0..signature.parameters.len():
                            method.append(hex_text(signature.parameters.get(index).value))
                            method.append(hex_text(signature.parameter_types.get(index)))
                        print('\t'.join(method))
        for enumeration in analysis.records.local_enums:
            let fields = ['ENUM', hex_text(enumeration.source_name), hex_text(enumeration.name)]
            for variant in enumeration.variants:
                fields.append(hex_text(variant))
                fields.append(hex_text(enumeration.records.get(variant, '')))
            print('\t'.join(fields))
            let parameters = ['ENUM_PARAMETERS', hex_text(enumeration.name)]
            for parameter in enumeration.generics.names:
                parameters.append(hex_text(parameter))
            print('\t'.join(parameters))
        for layout in analysis.records.ordered:
            if analysis.records.error_conformance(layout.name) == '':
                print('\t'.join(['PRELUDE_WITNESS', hex_text(layout.name), hex_text('sigil_module_3_std_8_language_4_core___Error')]))
            let prelude = layout.name == 'sigil_module_3_std_8_language_4_core___PipelineError'
            let fields = [prelude ? 'PRELUDE_RECORD' : 'RECORD', hex_text(layout.source_name), hex_text(layout.name)]
            for parameter in layout.generics.names:
                fields.append(hex_text(parameter))
            print('\t'.join(fields))
            for field in layout.fields:
                print('\t'.join(['FIELD', hex_text(layout.name), hex_text(field.name), hex_text(field.kind)]))
        for layout in analysis.class_order:
            if analysis.records.has_core_method(layout.self_kind, 'to_string'):
                print('\t'.join(['PRELUDE_WITNESS', hex_text(layout.name), hex_text('sigil_module_3_std_8_language_4_core___Stringable')]))
            let declaration = ['CLASS', hex_text(layout.node.value), hex_text(layout.name), hex_text(layout.bases.len().to_string())]
            for name in layout.bases:
                declaration.append(hex_text(name))
            for name in layout.order:
                declaration.append(hex_text(name))
            print('\t'.join(declaration))
            let base_types = ['CLASS_BASE_TYPES', hex_text(layout.name)]
            for kind in layout.base_types:
                base_types.append(hex_text(kind))
            print('\t'.join(base_types))
            let parameters = ['CLASS_PARAMETERS', hex_text(layout.name), layout.is_abstract ? 'abstract' : 'concrete']
            for name in layout.generics.names:
                parameters.append(hex_text(name))
            print('\t'.join(parameters))
            for name in layout.fields.keys():
                let field = layout.fields.get(name)
                if field is ClassField:
                    print('\t'.join(['CLASS_FIELD', hex_text(layout.name), hex_text(name), hex_text(field.kind),
                                      hex_text(field.initialized ? 'default' : 'required'), hex_text(field.constant ? 'constant' : 'mutable'),
                                      hex_text(field.public ? 'public' : 'private')]))
            for name in layout.static_fields.keys():
                let field = layout.static_fields.get(name)
                if field is ClassField:
                    print('\t'.join(['CLASS_STATIC', hex_text(layout.name), hex_text(name), hex_text(field.kind),
                                      hex_text(field.eager ? 'eager' : 'placed'), hex_text(field.constant ? 'constant' : 'mutable'),
                                      hex_text(field.public ? 'public' : 'private')]))
            for name in layout.methods.keys():
                let method = layout.methods.get(name)
                if method is ClassMethod:
                    let signature = method.signature
                    if method.derived != '':
                        let overrides = method.node.children.get(0).children.len() > 0
                        let written = ['METHOD_DERIVED', hex_text(layout.name), hex_text(name), hex_text(method.derived),
                                       hex_text(overrides ? 'override' : 'new')]
                        for field in layout.derived_fields:
                            written.append(hex_text(field))
                        print('\t'.join(written))
                    if signature.blocking:
                        print('\t'.join(['METHOD_BLOCKING', hex_text(layout.name), hex_text(name)]))
                    if signature.generator_element != '':
                        print('\t'.join(['METHOD_GENERATOR', hex_text(layout.name), hex_text(name), hex_text(signature.generator_element)]))
                    let line = ['CLASS_METHOD', hex_text(layout.name), hex_text(name), hex_text(signature.return_type),
                                hex_text(method.is_static ? 'static' : 'instance'), hex_text(method.public ? 'public' : 'private'),
                                hex_text(method.explicit_self ? 'explicit-self' : '')]
                    line.append(hex_text(method.synthetic ? 'inherited' : 'declared'))
                    for index in 0..signature.parameter_types.len():
                        line.append(hex_text(signature.parameters.get(index).value))
                        line.append(hex_text(signature.parameter_types.get(index)))
                    print('\t'.join(line))
                    let generic = ['METHOD_PARAMETERS', hex_text(layout.name), hex_text(name),
                                   method.is_abstract ? 'abstract' : 'concrete']
                    for parameter in signature.generics.names:
                        generic.append(hex_text(parameter))
                    print('\t'.join(generic))
        for name in analysis.tests.keys():
            print('\t'.join(['TEST', hex_text(name), analysis.tests.get(name, -1).to_string()]))
        for witness in analysis.protocol_witnesses:
            print('\t'.join(['PROTOCOL_WITNESS', hex_text(witness.concrete), hex_text(witness.requirement)]))
        for signature in analysis.signatures:
            if signature.blocking:
                print('\t'.join(['BLOCKING', hex_text(signature.name)]))
            if signature.generator_element != '':
                print('\t'.join(['GENERATOR', hex_text(signature.name), hex_text(signature.generator_element)]))
            if signature.native_intrinsic != '':
                let fields = ['INTRINSIC', hex_text(signature.name), hex_text(signature.native_intrinsic)]
                for parameter in signature.parameters:
                    fields.append(hex_text(parameter.value))
                print('\t'.join(fields))
            let fields = ['FUNCTION', hex_text(signature.name), hex_text(signature.return_type),
                          signature.generics.names.len().to_string()]
            for kind in signature.parameter_types:
                fields.append(hex_text(kind))
            print('\t'.join(fields))
            if signature.generics.names.len() != 0:
                let parameters = ['FUNCTION_PARAMETERS', hex_text(signature.name)]
                for parameter in signature.generics.names:
                    parameters.append(hex_text(parameter))
                print('\t'.join(parameters))
        for binding in analysis.bindings:
            let name = binding.local_name == '' ? binding.name : binding.local_name
            print('\t'.join(['BINDING', hex_text(name), hex_text(binding.scope), hex_text(binding.type_name),
                              binding.mutable ? 'mutable' : 'constant', hex_text(binding.module_name)]))
        for annotation in analysis.annotations:
            let token = annotation.token
            print('\t'.join(['NODE', annotation.kind, token.line.to_string(), token.column.to_string(),
                              token.end_column.to_string(), hex_text(annotation.value), hex_text(annotation.inferred),
                              hex_text(annotation.reference_module), hex_text(annotation.reference_name),
                              annotation.binding_index.to_string(), hex_text(annotation.variant),
                              annotation.selects_member ? 'selects-member' : '']))
        for call in analysis.specialized_calls:
            let token = call.token
            let fields = ['SPECIALIZED_CALL', call.kind, token.line.to_string(), token.column.to_string(),
                          token.end_column.to_string(), hex_text(call.value), call.arguments.len().to_string(),
                          call.positions.len().to_string()]
            for kind in call.arguments:
                fields.append(hex_text(kind))
            for index in 0..call.positions.len():
                fields.append(call.positions.get(index).to_string())
                fields.append(hex_text(call.types.get(index)))
            for part in call.bindings:
                fields.append(hex_text(part))
            print('\t'.join(fields))
        for placement in analysis.call_placements:
            let token = placement.token
            let fields = [placement.value == 'super' ? 'SUPER_PLACEMENT' : 'PLACEMENT', placement.kind, token.line.to_string(), token.column.to_string(),
                          token.end_column.to_string(), hex_text(placement.value)]
            for index in 0..placement.positions.len():
                fields.append(placement.positions.get(index).to_string())
                if placement.value == 'super':
                    fields.append(hex_text(placement.names.get(index)))
                    fields.append(hex_text(placement.types.get(index)))
                    fields.append(hex_text(placement.owners.get(index)))
            print('\t'.join(fields))
        for name in analysis.exports.functions.keys():
            print('\t'.join(['EXPORT', hex_text(name)]))
        for name in analysis.exports.values.keys():
            print('\t'.join(['EXPORT', hex_text(name)]))
        for name in analysis.exports.record_types.keys():
            print('\t'.join(['EXPORT', hex_text(name)]))
        for name in analysis.exports.named_types.keys():
            print('\t'.join(['EXPORT', hex_text(name)]))
        for name in analysis.exports.class_names.keys():
            print('\t'.join(['EXPORT', hex_text(name)]))
        for name in analysis.exports.other_names:
            print('\t'.join(['EXPORT', hex_text(name)]))
    print('END')

async fn read_source(value: string, in_memory: bool) -> Result[string, Error]:
    if in_memory:
        let bytes = try encoding.from_hex(value)
        return Ok(try encoding.from_utf8(bytes))
    return Ok(try await io.read_text(value))

export fn verification_declaration(node: Node, strict: set[string]) -> Node:
    if (node.kind == 'ExportDeclaration' and node.value == 'declaration' and node.children.len() == 1 and
        node.children.get(0).kind == 'VerifyAttribute'):
        let subject = verification_declaration(node.children.get(0), strict)
        return Node(node.kind, node.value, node.token, [subject])
    if node.kind != 'VerifyAttribute':
        return node
    let declaration = verification_declaration(node.children.get(1), strict)
    let subject = declaration
    loop subject.kind in ['FinishesAttribute', 'ExportDeclaration']:
        subject := subject.children.get(subject.children.len() - 1)
    strict.add(subject.kind == 'MainDeclaration' ? 'main' : subject.value)
    return declaration

export async fn analyze_graph(plan: string, in_memory: bool = false) -> Result[int32, Error]:
    let contents = in_memory ? plan : try await io.read_text(plan)
    let lines = contents.split('\n')
    if lines.len() < 2 or lines.get(0) != 'sigil-native-analysis/1':
        print('Invalid native module analysis plan')
        return Ok(2)
    let prelude = prelude_catalog(try parse_tree(source_lines(try await read_source(lines.get(1), in_memory))))
    let modules: map[string, ModuleExports] = {}
    let prelude_exports = ModuleExports()
    for name in prelude.keys():
        prelude_exports.other_names.add(name)
    modules.set('std.core', prelude_exports)
    modules.set('std.language.core', prelude_exports)
    # The wire protocol follows initialization order, even when a call
    # depends on writes from a later module. Buffer only that suffix.
    let pending: list[ScalarAnalysis] = []
    print('sigil-native-analysis/1')
    for index in 2..lines.len():
        let line = lines.get(index)
        if line == '':
            continue
        let fields = line.split('\t')
        if fields.len() != 2:
            print('Invalid native module analysis entry')
            return Ok(2)
        let name = fields.get(0)
        if name in ['std.core', 'std.language.core']:
            if pending.len() == 0:
                emit_module(name, ScalarAnalysis(), false)
            else:
                let core = ScalarAnalysis()
                core.module_name := name
                pending.append(core)
            continue
        let module_lines = source_lines(try await read_source(fields.get(1), in_memory))
        let nodes = try parse_tree(module_lines)
        let analysis = ScalarAnalysis()
        analysis.module_name := name
        analysis.modules := modules
        analysis.install_prelude(prelude)
        analysis.capture_types := true
        if not in_memory:
            analysis.exports.source_filename := fields.get(1)
        analysis.exports.contract_lines := module_lines
        # The CLI retains the verification policy from the original AST.
        # Check the same declarations as the standalone source loader.
        let strict: set[string] = {}
        let lowered: list[Node] = []
        for node in nodes:
            lowered.append(verification_declaration(node, strict))
        analysis.analyze(lowered)
        analysis.validate_open_options()
        analysis.exports.incomplete := analysis.unsupported is not None or analysis.errors.len() != 0
        if pending.len() > 0 or analysis.has_imported_defaults() or analysis.exports.pending_purity:
            pending.append(analysis)
        else:
            emit_module(name, analysis)
        let exports_contracts = false
        for signature in analysis.exports.functions.values():
            if signature.body.len() != 0 and signature.body.get(0).kind == 'ContractClause':
                exports_contracts := true
                break
        if not exports_contracts:
            for kind in analysis.exports.class_names.values():
                let layout = analysis.exports.class_catalog.get(kind)
                if layout is ClassLayout:
                    let constructor = layout.methods.get('new')
                    if constructor is ClassMethod and constructor.signature.body.len() != 0 and constructor.signature.body.get(0).kind == 'ContractClause':
                        exports_contracts := true
                        break
        if not exports_contracts:
            analysis.exports.contract_lines := []
        modules.set(name, analysis.exports)
    for reader in pending:
        if reader.errors.len() == 0 and reader.has_imported_defaults():
            reader.report_stale_callable_defaults()
        if reader.errors.len() == 0:
            reader.report_module_reads()
        emit_module(reader.module_name, reader, reader.module_name not in ['std.core', 'std.language.core'])
    return Ok(0)
