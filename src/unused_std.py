"""Leave out the functions, classes, and methods of the standard modules that a program cannot reach.

A program with one call of a module would otherwise pay for the analysis and the compilation of all of it. The syntax
decides: a declaration stays when a statement that stays has its name in any place but as a member of a value, or behind
the name of its module when that is how it is imported, so a name that means another thing only keeps too much. Every
other statement stays, and so does the code of the program itself.

A method of a class that stays needs its name too, because the syntax does not tell the class of a value: in any place
in the program, and as a member of a value in the standard modules, but for a list, map, set, or string. What the
compiler calls without a name in the source is a method of a protocol of std.language.core, which always stays, or one
of `_UNNAMED`. A class has its methods of std.formats.json in a program that writes or reads documents.
"""

from __future__ import annotations

import re
from collections.abc import Container, Iterable
from dataclasses import fields, is_dataclass, replace
from typing import Any

from src.analyzer.core_protocols import core_declarations
from src.analyzer.json_methods.functions import JSON_METHODS, MODULE as JSON_MODULE
from src.analyzer.standard import standard_functions
from src.lexer.token import Token, TokenAnnotationTypes
from src.module_graph import ModuleGraph, declaration_of
from src.parser.schema import ASTNode, ASTType

_WORD = re.compile(r"\w+")
_MEMBER = re.compile(r"(\w+)\.(?=(\w+))")
_MEMBER_NAME = re.compile(r"\.\w+")
_PRUNED = {ASTType.FUNCTION_DECLARATION, ASTType.CLASS_DECLARATION}
# The operations of a matrix find the functions of this module without a name in the source.
_WHOLE = {"std.numbers.matrix"}
_BUILT_IN = {
    TokenAnnotationTypes.LIST,
    TokenAnnotationTypes.MAP,
    TokenAnnotationTypes.SET,
    TokenAnnotationTypes.STRING,
}
# The methods that the compiler calls when the source has another name, or none.
_UNNAMED = {"new", "get_or", "iter_keys", "ranked"}
# The protocols that `@derive` writes, with their methods, and the module with the functions that this code calls.
_DERIVED = {name: module for method, (protocol, _, module) in JSON_METHODS.items() for name in (protocol, method)}


# What a statement can see of a module: names by the names that they have here, all of them behind such a start, or,
# when empty, all of them as they are.
type _Names = dict[str, str] | str
type _Import = tuple[str, _Names]
type _Scope = list[_Import]


def _words(node: ASTNode, built_in: Container[str] = ()) -> set[str]:
    """Every word in a syntax tree: names, and also the words of its texts. A member b of a is there as `.b` and `a.b`,
    because no function of a module has its name behind another one, but for that of the module.

    The members of the names in `built_in`, which are variables as `a` and fields as `.a`, are not there."""
    found: set[str] = set()
    pending: list[Any] = [node]
    while pending:
        value = pending.pop()
        if isinstance(value, ASTNode):
            pending += (value.value, value.metadata)
            start = ""
            while value.type == ASTType.CLASS_MEMBER_ACCESS and value.children:
                member = value.children[0]
                if f"{start}{value.value}" not in built_in:
                    found.update((f".{member.value}", f"{value.value}.{member.value}"))
                start = "."
                pending += (value.children[1:], member.metadata)
                value = member
            pending += value.children
        elif type(value) is str:
            if value.isidentifier():
                found.add(value)
            else:
                found.update(_WORD.findall(value))
                found.update(f"{owner}.{name}" for owner, name in _MEMBER.findall(value))
                found.update(_MEMBER_NAME.findall(value))
        elif isinstance(value, (list, tuple, set, frozenset)):
            pending.extend(value)
        elif isinstance(value, dict):
            pending.extend(value.values())
        elif is_dataclass(value) and not isinstance(value, (type, Token)):
            pending.extend(getattr(value, part.name) for part in fields(value))
    return found


def _with_members(words: set[str]) -> set[str]:
    """The words of code where any of them can name a method, as in a class that replaces it."""
    return words | {f".{word.rpartition('.')[2]}" for word in words}


class _Module:
    """The statements of a standard module: those that always stay, and the others by the name that they declare."""

    def __init__(self, name: str, body: list[ASTNode]) -> None:
        self.kept: set[int] = set()
        self.start: list[ASTNode] = []
        self.declared: dict[str, ASTNode] = {}
        # The functions that no program can name.
        self.private: set[str] = set()
        self.imports: _Scope = []
        # The names that it passes on from other modules, and those of them that something needs.
        self.passed_on: set[str] = set()
        self.needed: set[str] = set()
        # The methods that something needs.
        self.called: set[int] = set()
        for statement in body:
            node = declaration_of(statement)
            if node.type in _PRUNED:
                declared = str(node.value if node.type == ASTType.CLASS_DECLARATION else node.value.name)
                self.declared[declared] = statement
                if node.type == ASTType.FUNCTION_DECLARATION and statement.type != ASTType.EXPORT_DECLARATION:
                    self.private.add(declared)
            elif node.type == ASTType.IMPORT_STATEMENT:
                self.imports.append(_imported(node))
            elif statement.type == ASTType.EXPORT_DECLARATION and statement.value == "names":
                imported = {name for _, names in self.imports if isinstance(names, dict) for name in names}
                self.passed_on.update(imported.intersection(str(child.value) for child in statement.children))
                self.start.append(replace(statement, children=[]))
            else:
                self.start.append(statement)
        # The fields of its classes and records, each with whether it holds a value of a type of the language.
        self.fields = [
            (f".{field.value.name}", _is_built_in(field.value, getattr(field.value, "attr_type", None)))
            for node in map(declaration_of, body)
            if node.type in {ASTType.CLASS_DECLARATION, ASTType.RECORD_DECLARATION}
            for field in node.children
            if field.type in {ASTType.CLASS_ATTRIBUTE, ASTType.RECORD_FIELD}
        ]
        # A native can return an object of a class of its module.
        self.of_natives = {word for native in standard_functions(name) for word in _WORD.findall(str(native.type))}


def _methods(statement: ASTNode) -> list[ASTNode]:
    return [child for child in declaration_of(statement).children if child.type == ASTType.CLASS_METHOD]


def _is_built_in(value: Any, kind: object) -> bool:
    """Whether the declaration of a variable or a field names a type of the language."""
    return (value.declared_type.value if value.declared_type is not None else kind) in _BUILT_IN


def _built_in_variables(function: ASTNode) -> set[str]:
    """The parameters and the variables of a function that hold values of the types of the language."""
    declaration = function.value.fn if function.type == ASTType.CLASS_METHOD else function.value
    kinds = [(value.name, _is_built_in(value, value.value)) for value in declaration.params]
    pending: list[Any] = [function.children]
    while pending:
        value = pending.pop()
        if isinstance(value, ASTNode):
            if value.type == ASTType.VARIABLE_DECLARATION:
                kinds.append((value.value.name, _is_built_in(value.value, value.value.var_type)))
            pending += (value.value, value.children)
        elif isinstance(value, list):
            pending += value
    return {name for name, _ in kinds} - {name for name, built_in in kinds if not built_in}


def _with_methods(statement: ASTNode, kept: Container[int]) -> ASTNode:
    """A class with only these of its methods."""
    if declaration_of(statement) is not statement:
        return replace(statement, children=[_with_methods(child, kept) for child in statement.children])
    children = [child for child in statement.children if child.type != ASTType.CLASS_METHOD or id(child) in kept]
    return replace(statement, children=children)


def _imported(node: ASTNode) -> _Import:
    """The module of an import, and its names there by the names that they have here, or how names of it start here."""
    module = str(node.value)
    if not node.children:
        return module, f"{(node.metadata or {}).get('alias') or module.rpartition('.')[2]}."
    return module, {alias: original for original, alias in (child.value for child in node.children)}


def _named(words: set[str], names: _Names) -> set[str]:
    """The words that can name something of the module of an import."""
    if isinstance(names, str):
        return {word.removeprefix(names) for word in words if word.startswith(names)}
    return {names[word] for word in words & names.keys()} if names else words


def _listening_as_asked(graph: ModuleGraph) -> ModuleGraph:
    """A server of std.network.http only links OpenSSL in a program that can name its certificate.

    In the others the function that would use it is another one, which is an error: never a server without TLS.
    """
    server = graph.modules.get("std.network.http.server")
    if server is None:
        return graph
    has_name = any(
        "certificate" in _words(node)
        for name, unit in graph.modules.items()
        if not name.startswith("std.")
        for node in unit.ast.get("body", [])
    )
    body = []
    for node in server.ast["body"]:
        name = node.value.name if node.type == ASTType.FUNCTION_DECLARATION else ""
        if name == "listen_without_tls" and not has_name:
            node = replace(node, value=replace(node.value, name="listen_with_tls"))
        elif name == ("listen_without_tls" if has_name else "listen_with_tls"):
            continue
        body.append(node)
    return replace(graph, modules=graph.modules | {server.name: replace(server, ast=server.ast | {"body": body})})


def without_unused_std(graph: ModuleGraph) -> ModuleGraph:
    graph = _listening_as_asked(graph)
    modules = {
        name: _Module(name, unit.ast.get("body", []))
        for name, unit in graph.modules.items()
        if name.startswith("std.") and name not in _WHOLE and name != graph.root_name
    }
    if not modules:
        return graph
    fields = [field for module in modules.values() for field in module.fields]
    built_in = {name for name, _ in fields} - {name for name, is_built_in in fields if not is_built_in}
    pending: list[tuple[_Scope, set[str]]] = []
    # The methods of the classes that stay, by the name that they wait for. Those of std.formats.json wait for
    # documents.
    waiting: dict[str, list[tuple[_Module, _Scope, ASTNode]]] = {}
    named = _UNNAMED | {
        method.value.fn.name
        for protocol in core_declarations()
        if protocol.type == ASTType.PROTOCOL_DECLARATION
        for method in protocol.children
        if method.type == ASTType.PROTOCOL_METHOD
    }

    def call(name: str) -> None:
        named.add(name)
        for module, seen, method in waiting.pop(name, ()):
            module.called.add(id(method))
            pending.append((seen, _words(method, built_in | _built_in_variables(method))))

    def keep(name: str, words: Iterable[str]) -> None:
        module = modules[name]
        for word in words:
            statement = module.declared.get(word)
            if statement is not None and id(statement) not in module.kept:
                module.kept.add(id(statement))
                seen = [(name, {}), *module.imports]
                known = declaration_of(statement).type == ASTType.FUNCTION_DECLARATION
                variables = _built_in_variables(declaration_of(statement)) if known else set()
                pending.append((seen, _words(_with_methods(statement, ()), built_in | variables)))
                for method in _methods(statement):
                    # The compiler calls `x.set_in_place(v)` where the program says `x := x.set(v)`.
                    called = method.value.fn.name.removesuffix("_in_place")
                    called = JSON_MODULE if _DERIVED.get(called) == JSON_MODULE else called
                    waiting.setdefault(called, []).append((module, seen, method))
                    if called in named:
                        call(called)
            elif word in module.passed_on - module.needed:
                module.needed.add(word)
                pending.append((module.imports, {word}))

    for name, unit in graph.modules.items():
        if name not in modules:
            body = unit.ast.get("body", [])
            imports = [_imported(node) for node in body if node.type == ASTType.IMPORT_STATEMENT]
            for node in body:
                pending.append((imports, _with_members(_words(node))))
                if node.type == ASTType.IMPORT_STATEMENT:
                    pending[-1][1].update(alias for _, names in imports if isinstance(names, dict) for alias in names)
            continue
        module = modules[name]
        keep(name, module.of_natives)
        for statement in module.start:
            # The declarations of the protocols name their methods, and that is no use of them.
            words = _with_members({word for word in _words(statement) if _DERIVED.get(word) != name})
            pending.append(([(name, {}), *module.imports], words))
    while pending:
        imports, words = pending.pop()
        for word in {word[1:] for word in words if word[:1] == "."} - named:
            call(word)
        for source in {
            _DERIVED[word] for word in {word.removeprefix(".") for word in words} & _DERIVED.keys()
        } & modules.keys():
            keep(source, modules[source].private)  # What `@derive` and the methods of a type call.
            if source == JSON_MODULE:
                call(JSON_MODULE)
        for source, names in imports:
            if source in modules:
                keep(source, _named(words, names))
    units = dict(graph.modules)
    for name, module in modules.items():
        dropped = {id(node) for node in module.declared.values()} - module.kept
        kept = [node for node in module.declared.values() if id(node) not in dropped]
        shorter = {
            id(node): _with_methods(node, module.called)
            for node in kept
            if any(id(method) not in module.called for method in _methods(node))
        }
        if not dropped and not shorter and module.passed_on <= module.needed:
            continue
        ast = dict(units[name].ast)
        nodes = (shorter.get(id(node), node) for node in ast["body"] if id(node) not in dropped)
        body = (_without_names(node, module, modules) for node in nodes)
        ast["body"] = [node for node in body if node is not None]
        # The functions and methods with a contract are listed besides the body, too.
        for statement in module.declared.values():
            if id(statement) in dropped:
                node = declaration_of(statement)
                dropped.update(map(id, (node, node.value)))
            dropped.update(id(method.value.fn) for method in _methods(statement) if id(method) not in module.called)
        classes = {id(declaration_of(node)): declaration_of(shorter[id(node)]) for node in kept if id(node) in shorter}
        ast["contracts"] = [
            classes.get(id(node), node)
            for node in ast.get("contracts", ())
            if id(node) not in dropped and id(node.value) not in dropped
        ]
        units[name] = replace(units[name], ast=ast)
    return replace(graph, modules=units)


def _without_names(node: ASTNode, own: _Module, modules: dict[str, _Module]) -> ASTNode | None:
    """An import or a list of exports without the names of declarations that are gone."""
    if node.type == ASTType.EXPORT_DECLARATION and node.value == "names":
        kept = [child for child in node.children if str(child.value) not in own.passed_on - own.needed]
        return replace(node, children=kept) if kept else None
    if node.type != ASTType.IMPORT_STATEMENT or not node.children or (source := modules.get(str(node.value))) is None:
        return node
    children = [
        child
        for child in node.children
        if child.value[0] not in source.passed_on - source.needed
        and ((statement := source.declared.get(child.value[0])) is None or id(statement) in source.kept)
    ]
    return replace(node, children=children) if children else None


__all__ = ["without_unused_std"]
