"""Names of the functions that the compiler makes for a contract. No source can spell them.

`f` with a contract keeps its name and its signature, and checks the clauses around a call of `f$contract$body`, which
has the statements of the source. Each clause is a pure function of its own, such as `f$contract$requires1`.
"""

import re

# The error of a refinement type, in a file that need not import it.
REFINEMENT_ERROR = "$RefinementError"
_MARK = "$contract$"
# The owner of a method also has the name of its module, which a message leaves out.
_CLAUSE = re.compile(r"'(?:\w*__)?([\w$]+)\$contract\$(requires|ensures|invariant|decreases|where)\d+'")
_CONDITION = re.compile(r"\$contract\$(?:requires|ensures|invariant|decreases|where)\d+$")
_MADE = re.compile(r"(?:\w*__)?([\w$]+)\$contract\$\w+")


def body_name(function: str) -> str:
    return f"{function}{_MARK}body"


def kept_name(function: str) -> str:
    """The function that runs the body of one with a `decreases`, for a call whose `requires` holds."""
    return f"{function}{_MARK}kept"


def again_name(function: str) -> str:
    """The function that a call in the same recursion runs, which has to make the value of `decreases` smaller."""
    return f"{function}{_MARK}again"


def proven_name(function: str) -> str:
    """The function without its `requires`, for the calls that `--verify=remove` proved."""
    return f"{function}{_MARK}proven"


def checked_name(function: str) -> str:
    """The name of the function, or the type, that a made function belongs to. Any other name is its own."""
    return function.partition(_MARK)[0]


def is_clause(function: str) -> bool:
    """Whether a function is the condition of a clause."""
    return _CONDITION.search(function) is not None


def check_name(checked: str) -> str:
    """The function that takes a value of a record or of a refinement type, checks it, and returns it."""
    return f"{checked}{_MARK}check"


def convert_name(refinement: str) -> str:
    return f"{refinement}{_MARK}from"


def is_check(function: str) -> bool:
    return function.endswith(f"{_MARK}check")


def is_kept(function: str) -> bool:
    return function.endswith(f"{_MARK}kept")


def is_again(function: str) -> bool:
    return function.endswith(f"{_MARK}again")


def ends_with_caller(function: str) -> bool:
    """Whether a call of a made function ends when the function that makes it does, because of a `decreases`."""
    return function.endswith((f"{_MARK}body", f"{_MARK}kept", f"{_MARK}again"))


def clause_name(owner: str, kind: str, number: int) -> str:
    return f"{owner}{_MARK}{kind}{number}"


def method_owner(class_name: str, method: str) -> str:
    return f"{class_name}${method}"


def is_made(name: str) -> bool:
    """Whether the compiler made this function, so that no message asks to change it."""
    return _MARK in name


def in_clause(message: str) -> bool:
    """Whether a message is about what a clause itself does."""
    return _CLAUSE.match(message) is not None


def shown(text: str) -> str:
    """Write a message with the names of the source."""
    if _MARK not in text:
        return text
    text = re.sub(r"^('[^']+[a-z]\d+') is declared pure", r"\1 must be pure", text)
    text = _CLAUSE.sub(lambda match: f"the `{match[2]}` clause of '{match[1].replace('$', '.')}'", text)
    text = _MADE.sub(lambda match: match[1].replace("$", "."), text)
    return f"T{text[1:]}" if text.startswith("the `") else text
