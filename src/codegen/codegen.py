"""Public LLVM IR code-generator facade."""

from src.codegen.base import CodegenBase, CodegenError
from src.codegen.casts import CastCodegenMixin
from src.codegen.contracts import ContractCodegenMixin
from src.codegen.classes import ClassCodegenMixin
from src.codegen.decorators import DecoratorCodegenMixin
from src.codegen.ffi import ForeignFunctionCodegenMixin
from src.codegen.junctions import JunctionCallsCodegenMixin, JunctionCodegenMixin
from src.codegen.literal_rows import LiteralRowsMixin
from src.codegen.record_cells import RecordCellCodegenMixin
from src.codegen.records import RecordCodegenMixin
from src.codegen.enums import EnumCodegenMixin
from src.codegen.protocols import ProtocolCodegenMixin
from src.codegen.collections import CollectionCodegenMixin
from src.codegen.properties import PropertiesCodegenMixin
from src.codegen.testing import TestingCodegenMixin
from src.codegen.typeops import TypeOpsCodegenMixin
from src.codegen.union_patterns import UnionPatternCodegenMixin
from src.codegen.expressions import ExpressionCodegenMixin
from src.codegen.statements import StatementCodegenMixin
from src.codegen.tasks import TaskCodegenMixin
from src.codegen.workers import WorkerCodegenMixin


class CodeGenerator(
    RecordCellCodegenMixin,
    UnionPatternCodegenMixin,
    EnumCodegenMixin,
    JunctionCallsCodegenMixin,
    JunctionCodegenMixin,
    DecoratorCodegenMixin,
    ClassCodegenMixin,
    RecordCodegenMixin,
    ProtocolCodegenMixin,
    StatementCodegenMixin,
    ExpressionCodegenMixin,
    CollectionCodegenMixin,
    LiteralRowsMixin,
    TypeOpsCodegenMixin,
    CastCodegenMixin,
    ContractCodegenMixin,
    PropertiesCodegenMixin,
    TestingCodegenMixin,
    TaskCodegenMixin,
    ForeignFunctionCodegenMixin,
    WorkerCodegenMixin,
    CodegenBase,
):
    """Generate LLVM IR from analyzed Sigil AST data."""


__all__ = ["CodeGenerator", "CodegenError"]
