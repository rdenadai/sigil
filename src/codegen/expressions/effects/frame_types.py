"""Type of the frames that a handler clause keeps as locals."""

from dataclasses import dataclass
from typing import ClassVar

from src.analyzer.types import HandleType


@dataclass(frozen=True, slots=True, eq=False)
class EffectFrameType(HandleType):
    """A frame that several frames hold. A copy of the suspended computation gets its own copy of it."""

    kind: ClassVar[str] = "effect frame"
    runtime: ClassVar[str] = "sigil_effect_frame"


# The suspended computation that a clause handles, and the variables that a handler shares between its clauses.
REQUEST = EffectFrameType("effect request")
ENVIRONMENT = EffectFrameType("handler environment")
