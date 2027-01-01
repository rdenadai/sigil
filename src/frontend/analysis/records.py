"""Declare record and enum identities before resolving fields in native module packets."""

from src.analyzer.symbols import EnumSymbol, RecordSymbol, VariableSymbol, qualified_codegen_name
from src.analyzer.types import RecordType, SemanticType
from src.frontend.analysis.packet import MATRIX_MODULE, unit_declarations
from src.frontend.analysis.types import wire_type
from src.parser.schema import ASTNode, ASTRecordField, ASTType


def native_record_symbols(graph, tables, namespace, types, matrix_error_only):
    record_symbols = {}
    wire_records = {}
    records_by_module = {}
    enums_by_module = {}
    bodies = {}

    for name, table in tables.items():
        body = []
        for node in unit_declarations(graph.modules[name].ast):
            if (
                matrix_error_only
                and name == MATRIX_MODULE
                and node.type not in {ASTType.RECORD_DECLARATION, ASTType.ENUM_DECLARATION}
            ):
                continue
            if node.type == "TypeAliasDeclaration":
                continue
            if node.type == ASTType.ENUM_DECLARATION:
                node.metadata["variants"] = [child.value for child in node.children]
                body.extend(node.children)
                node.children = []
            body.append(node)
        bodies[name] = body
        declarations = {node.value: node for node in body if node.type == ASTType.RECORD_DECLARATION}
        records_by_module[name] = {}
        for wire_name, (local, parameters, _) in table["records"].items():
            if wire_name in table["prelude_records"]:
                if wire_name not in wire_records:
                    declaration = ASTNode(ASTType.RECORD_DECLARATION, local, metadata={"codegen_name": wire_name})
                    record = RecordSymbol(local, RecordType(wire_name), declaration=declaration, codegen_name=wire_name)
                    types[wire_name] = record.type
                    wire_records[wire_name] = record
                    record_symbols[wire_name] = record
                continue
            codegen_name = qualified_codegen_name(name if namespace else None, local.replace(".", "::"))
            declaration = declarations[local]
            declaration.metadata["codegen_name"] = codegen_name
            record = RecordSymbol(
                local,
                RecordType(codegen_name),
                type_parameters=parameters,
                declaration=declaration,
                codegen_name=codegen_name,
            )
            types[wire_name] = record.type
            wire_records[wire_name] = record
            record_symbols[codegen_name] = record
            records_by_module[name][local] = record
    for name, table in tables.items():
        enums_by_module[name] = {}
        declarations = {node.value: node for node in bodies[name] if node.type == ASTType.ENUM_DECLARATION}
        for wire_name, (local, variants) in table["enums"].items():
            codegen = qualified_codegen_name(name if namespace else None, local)
            symbol = EnumSymbol(
                local,
                SemanticType(local),
                declaration=declarations[local],
                codegen_name=codegen,
                type_parameters=table["enum_parameters"].get(wire_name, ()),
            )
            for variant, wire_record in variants:
                record = wire_records[wire_record]
                symbol.variants[variant] = record
                record.enum = symbol
            symbol.type = symbol.applied(())
            types[wire_name] = symbol.type
            enums_by_module[name][local] = symbol
    for table in tables.values():
        for wire_name, (_, _, fields) in table["records"].items():
            record = wire_records[wire_name]
            record.fields.update(
                {field: VariableSymbol(field, wire_type(kind, types)) for field, kind in fields.items()}
            )
            if wire_name in table["prelude_records"] and not record.declaration.children:
                record.declaration.children = [
                    ASTNode(ASTType.RECORD_FIELD, ASTRecordField(field, None)) for field in fields
                ]
    return record_symbols, wire_records, records_by_module, enums_by_module, bodies
