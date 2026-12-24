"""Imports, exports, and module declarations."""

from __future__ import annotations

from dataclasses import replace

from src.analyzer.base import AnalyzerBase
from src.analyzer.renamed_names import renamed_member_help
from src.analyzer.symbols import FunctionSymbol, ModuleSymbol, NumericLiteralSymbol, Symbol
from src.analyzer.types import ClassType
from src.lexer.scanners import is_custom_numeric_suffix
from src.parser.schema import ASTNode


class ModuleStatementAnalyzerMixin(AnalyzerBase):
    """Brings the names of other modules into scope."""

    def _visit_ImportStatement(self, node: ASTNode) -> None:
        if id(node) in self._predeclared_imports:
            return
        module_name = str(node.value)
        module = self.modules.get(module_name)
        if module is None:
            self._raise_error(f"Unknown module '{module_name}'", node, code="E0361")
        assert isinstance(module, ModuleSymbol)
        if node.children:
            for imported in node.children:
                name, alias = imported.value
                symbol = module.members.get(name)
                numeric_literal = module.numeric_literals.get(name)
                if symbol is None and numeric_literal is None:
                    self._raise_error(
                        f"Unknown symbol '{name}' in module '{module_name}'",
                        imported,
                        code="E0362",
                        help=renamed_member_help(module_name, name),
                    )
                if symbol is not None:
                    assert isinstance(symbol, Symbol)
                    if self.current_scope.contains_local(alias):
                        self._raise_error(f"Import '{alias}' conflicts with an existing name", imported, code="E0360")
                    self.current_scope.define(alias, symbol)
                    self._record_type(imported, symbol.type)
                if numeric_literal is not None:
                    if alias == "i":
                        self._raise_error(
                            "Numeric literal suffix 'i' is reserved for complex literals", imported, code="E0383"
                        )
                    if not is_custom_numeric_suffix(alias):
                        self._raise_error(
                            "Numeric literal suffix must use identifier characters", imported, code="E0383"
                        )
                    numeric_literals: dict[str, NumericLiteralSymbol] = getattr(self, "numeric_literals", {})
                    existing_literal = numeric_literals.get(alias)
                    if existing_literal is not None and existing_literal is not numeric_literal:
                        self._raise_error(f"Numeric literal suffix '{alias}' already imported", imported, code="E0360")
                    numeric_literals[alias] = numeric_literal
                    self._record_type(imported, numeric_literal.type)
        else:
            alias = node.metadata.get("alias")
            if alias is not None:
                if self.current_scope.contains_local(alias):
                    self._raise_error(f"Import '{alias}' conflicts with an existing name", node, code="E0360")
                self.current_scope.define(alias, module)
                return
            parts = module_name.split(".")
            root_name = parts[0]
            existing_root = self.current_scope.lookup(root_name)
            if len(parts) == 1:
                if existing_root is not None and existing_root is not module:
                    self._raise_error(f"Import '{root_name}' conflicts with an existing name", node, code="E0360")
                root_module = module
            else:
                root_module = self._copy_import_namespace(root_name, existing_root, node)
                parent = root_module
                prefix = root_name
                for part in parts[1:-1]:
                    prefix = f"{prefix}.{part}"
                    child = self._copy_import_namespace(prefix, parent.members.get(part), node)
                    parent.members[part] = child
                    parent = child
                existing_module = parent.members.get(parts[-1])
                if existing_module is None:
                    parent.members[parts[-1]] = module
                elif not isinstance(existing_module, ModuleSymbol) or existing_module.name != module_name:
                    self._raise_error(f"Import '{module_name}' conflicts with an existing name", node, code="E0360")
            self.current_scope.define(root_name, root_module)

    def _copy_import_namespace(self, path: str, existing: Symbol | None, node: ASTNode) -> ModuleSymbol:
        if existing is None:
            return ModuleSymbol(path, ClassType(f"module.{path}"))
        if not isinstance(existing, ModuleSymbol) or existing.name != path:
            self._raise_error(f"Import '{path}' conflicts with an existing name", node, code="E0360")
        return replace(existing, members=existing.members.copy())

    def _visit_ModuleDeclaration(self, node: ASTNode) -> None:
        return None

    def _visit_ExportDeclaration(self, node: ASTNode) -> None:
        for name_node in node.children:
            name = str(name_node.value)
            symbol = self.current_scope.lookup(name)
            if symbol is None or isinstance(symbol, FunctionSymbol) and symbol.is_builtin:
                self._raise_error(f"Cannot export unknown name '{name}'", name_node, code="E0361")
            assert isinstance(symbol, Symbol)
            self._ast.setdefault("module_exports", {})[name] = symbol
            self._record_type(name_node, symbol.type)


__all__ = ["ModuleStatementAnalyzerMixin"]
