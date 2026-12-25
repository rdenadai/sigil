"""Find each `resume` that is the only one of its path and its last step (SEP-022).

It continues the computation itself: nothing can resume that computation again, so nothing needs a copy.
"""

from src.parser.schema import ASTNode, ASTType

# A clause cannot resume from these: they are functions of their own.
OWN_RESUMES = {ASTType.LAMBDA_EXPRESSION, ASTType.FUNCTION_DECLARATION}


def resumes(node):
    """Return each `resume` in `node` that belongs to the clause that holds it."""
    found = []
    pending = [node]
    while pending:
        current = pending.pop()
        if current.type == ASTType.RESUME_EXPRESSION:
            found.append(current)
        if current.type == ASTType.HANDLE_EXPRESSION:
            pending.append(current.children[0])
        elif current.type not in OWN_RESUMES:
            nested = current.value if isinstance(current.value, (list, tuple)) else (current.value,)
            receiver = current.metadata.get("junction_receiver_expression")
            pending.extend(child for child in (*nested, *current.children, receiver) if isinstance(child, ASTNode))
    return found


def last_resumes(statements):
    """Return the ids of the `resume` nodes of a clause that are the only one of their path and its last step."""
    found = set()
    _scan_block(statements, False, found)
    return found


def _scan_block(statements, resumed, found):
    """Scan statements that may run after a `resume` when `resumed`; return whether the code after them may too."""
    for statement in statements:
        if statement.type == ASTType.RETURN_STATEMENT:
            if statement.children:
                _scan_result(statement.children[0], resumed, found)
            return False
        if statement.type == ASTType.CONDITIONAL_STATEMENT:
            resumed = _scan_conditional(statement, resumed, found)
        elif statement.type == ASTType.TRY_STATEMENT:
            resumed = _scan_try(statement, resumed, found)
        else:
            resumed = resumed or bool(resumes(statement))
    return resumed


def _scan_conditional(statement, resumed, found):
    paths = []
    for branch in statement.children:
        if branch.type != ASTType.ELSE_STATEMENT:
            resumed = resumed or bool(resumes(branch.value))
        paths.append(_scan_block(branch.children, resumed, found))
    return resumed or any(paths)


def _scan_try(statement, resumed, found):
    if any(clause.type == ASTType.FINALLY_CLAUSE for clause in statement.children):
        return resumed or bool(resumes(statement))  # The `finally` runs after each `resume` in the statement.
    after = _scan_block(statement.value, resumed, found)
    # A `return resume x` leaves the clause, so only another `resume` can come before a `catch`.
    failed = resumed or any(id(node) not in found for body in statement.value for node in resumes(body))
    return any([after, *(_scan_block(clause.children, failed, found) for clause in statement.children)])


def _scan_result(node, resumed, found):
    """Add the result of a clause when it is a `resume`, or each branch of it that is one."""
    if node.type == ASTType.RESUME_EXPRESSION:
        if not resumed and not any(resumes(child) for child in node.children):
            found.add(id(node))
    elif node.type == ASTType.TERNARY_EXPRESSION:
        resumed = resumed or bool(resumes(node.children[0]))
        for branch in node.children[1:]:
            _scan_result(branch, resumed, found)
    elif node.type == ASTType.MATCH_EXPRESSION:
        resumed = resumed or bool(resumes(node.value))
        for arm in node.children:
            resumed = resumed or any(resumes(child) for child in arm.children[:-1])
            _scan_result(arm.children[-1], resumed, found)
