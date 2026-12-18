"""Junction type construction and contextual analysis."""

from __future__ import annotations

from src.analyzer.junctions.assignments import JunctionAssignmentAnalyzerMixin
from src.analyzer.junctions.calls import JunctionCallAnalyzerMixin
from src.analyzer.junctions.literals import JunctionLiteralAnalyzerMixin
from src.analyzer.junctions.members import JunctionMemberAnalyzerMixin
from src.analyzer.junctions.operators import JunctionOperatorAnalyzerMixin
from src.analyzer.junctions.statements import JunctionStatementAnalyzerMixin


class JunctionAnalyzerMixin(  # type: ignore[misc]
    JunctionOperatorAnalyzerMixin,
    JunctionLiteralAnalyzerMixin,
    JunctionMemberAnalyzerMixin,
    JunctionAssignmentAnalyzerMixin,
    JunctionCallAnalyzerMixin,
    JunctionStatementAnalyzerMixin,
):
    """Compose the junction analysis mixins; each one overrides a separate set of visitors."""
