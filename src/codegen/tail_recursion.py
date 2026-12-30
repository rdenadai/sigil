"""Turn direct scalar self returns into back edges before optional LLVM passes.

Run after ordinary call and cleanup emission. The operands are already bound
(including defaults), and even an implicit release between a call and its
return prevents the rewrite. Contract entry checks remain ordinary calls.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.contracts.names import again_name, body_name, checked_name, kept_name, proven_name
from src.analyzer.types import BOOL, BYTE, CHAR, FLOAT32, FLOAT64, INT8, INT32, INT64, NONE
from src.parser import ASTNode, ASTType

_SCALARS = (BOOL, BYTE, CHAR, FLOAT32, FLOAT64, INT8, INT32, INT64)


def _sites(body: ASTNode) -> set[int]:
    """Direct return expressions and standalone calls outside protected regions.

    For a standalone call the IR must still prove immediate void exit. Never
    descend into a call's arguments or a nested declaration.
    """
    sites = set()
    pending = list(body.children)
    while pending:
        node = pending.pop()
        if not isinstance(node, ASTNode) or node.metadata.get("unsafe"):
            continue
        if node.type in (
            ASTType.CONDITIONAL_STATEMENT,
            ASTType.IF_STATEMENT,
            ASTType.ELSE_IF_STATEMENT,
            ASTType.ELSE_STATEMENT,
            ASTType.MATCH_STATEMENT,
            ASTType.FOR_STATEMENT,
            ASTType.LOOP_STATEMENT,
            ASTType.RETURN_STATEMENT,
        ):
            pending.extend(node.children)
        elif node.type == ASTType.MATCH_ARM:
            pending.append(node.children[-1])
        elif node.type == ASTType.TERNARY_EXPRESSION:
            pending.extend(node.children[1:])
        elif node.type == ASTType.CALL_EXPRESSION:
            sites.add(id(node))
    return sites


def _returns_call(call: ir.CallInstr) -> bool:
    """Follow only empty joins and the chosen arm of a returned conditional."""
    block = call.parent
    result = None if isinstance(call.type, ir.VoidType) else call
    seen = set()
    while block not in seen:
        seen.add(block)
        term = block.terminator
        if isinstance(term, ir.Ret):
            return term.return_value is result
        if not isinstance(term, ir.Branch):
            return False
        previous, block = block, term.operands[0]
        for instruction in block.instructions[:-1]:
            if not isinstance(instruction, ir.PhiInstr):
                return False
            if not any(value is result and source is previous for value, source in instruction.incomings):
                return False
            result = instruction
    return False


def _detach_call(call: ir.CallInstr) -> ir.IRBuilder:
    block = call.parent
    if isinstance(block.terminator, ir.Branch):
        target = block.terminator.operands[0]
        for phi in target.instructions[:-1]:
            phi.incomings = [(value, source) for value, source in phi.incomings if source is not block]
            if not phi.incomings:
                # Both arms recur. The merge is unreachable and has no predecessors left.
                target.instructions.remove(phi)
                for user in block.function.blocks:
                    for instruction in user.instructions:
                        instruction.replace_usage(phi, ir.Constant(phi.type, ir.Undefined))
    del block.instructions[-2:]
    block.terminator = None
    return ir.IRBuilder(block)


def _prefix(codegen: Any, symbol: Any, measured: bool) -> ir.Function:
    """Compile the same analyzed entry checks without the final dispatch.

    'again' consumes the previous measure and caller location. 'kept'
    returns the newly saved measure, even on a proof-redirected edge.
    No verifier input or normal entry point is modified.
    """
    name = symbol.codegen_name + "$tail"
    if name not in codegen.module.globals:
        wrapper = symbol.declaration
        children = wrapper.children[:-1]
        if measured:
            last = wrapper.children[-1]
            dispatch = last.children[0] if last.type == ASTType.RETURN_STATEMENT else last
            children.append(ASTNode(ASTType.RETURN_STATEMENT, "return", [dispatch.children[0]], last.token))
        signature = replace(symbol.type, returns=INT64 if measured else NONE)
        codegen._emit_function(replace(wrapper, children=children), signature, function_name=name)
        codegen.module.globals[name].linkage = "internal"
    return codegen.module.globals[name]


def _loop_header(function: ir.Function) -> tuple[list, Any]:
    """Keep parameter storage in the physical frame. Replay all local initializers."""
    entry = function.entry_basic_block
    setup = function.insert_basic_block(0, "tail.entry")
    slots = []
    for instruction in entry.instructions.copy():
        if isinstance(instruction, ir.StoreInstr) and instruction.operands[0] in function.args[1:]:
            slots.append(instruction.operands[1])
        elif not isinstance(instruction, ir.AllocaInstr) or instruction.operands:
            continue
        entry.instructions.remove(instruction)
        instruction.parent = setup
        setup.instructions.append(instruction)
    assert len(slots) == len(function.args) - 1
    builder = ir.IRBuilder(setup)
    restore = None
    # _move_stack_slots_to_entry hoists every fixed-size slot, including
    # slots created inside match arms. Only dynamic storage needs a restore.
    if any(isinstance(i, ir.AllocaInstr) and i.operands for block in function.blocks[1:] for i in block.instructions):
        # A local in a branch (including a compiler temporary) may allocate
        # only on some paths. Reclaim its storage before each logical entry.
        pointer = ir.IntType(8).as_pointer()
        module = function.module
        if "llvm.stacksave.p0" not in module.globals:
            ir.Function(module, ir.FunctionType(pointer, []), "llvm.stacksave.p0")
            ir.Function(module, ir.FunctionType(ir.VoidType(), [pointer]), "llvm.stackrestore.p0")
        restore = builder.call(module.globals["llvm.stacksave.p0"], [])
    builder.branch(entry)
    return slots, restore


def eliminate_tail_recursion(codegen: Any, node: ASTNode, signature: Any, name: str) -> None:
    declaration = node.value
    own = declaration.name
    source = checked_name(own)
    symbols = codegen._analysis["symbols"]
    if (
        own not in (source, body_name(source))
        or declaration.is_async
        or declaration.type_parameters
        or signature.effects - {"Blocking"}
        or signature.returns not in (*_SCALARS, NONE)
        or any(t not in _SCALARS for t in signature.parameters)
        or source not in symbols
        or symbols[source].c_function
        or id(symbols[source].declaration) in codegen._decorator_chains
    ):
        return
    function = codegen.module.globals[name]
    wrapped = own != source
    kept = symbols.get(kept_name(source)) if wrapped else None
    targets = [symbols[source]]
    if kept:
        targets.extend((symbols[again_name(source)], kept))
    elif wrapped and proven_name(source) in symbols:
        targets.append(symbols[proven_name(source)])
    entries = {codegen.module.globals.get(s.codegen_name): s for s in targets}
    calls = []
    for block in function.blocks:
        if len(block.instructions) >= 2:
            call = block.instructions[-2]
            if isinstance(call, ir.CallInstr) and call.callee in entries and _returns_call(call):
                calls.append(call)
    if not calls:
        return
    if wrapped:
        # A postcondition leaves work after every logical return, even if proven.
        last = (kept or symbols[source]).declaration.children[-1]
        run = last.children[0] if last.type == ASTType.RETURN_STATEMENT and last.children else last
        if run.type != ASTType.CALL_EXPRESSION or run.value != own:
            return
    sites = _sites(node)
    calls = [call for call in calls if getattr(call, "sigil_call_site", None) in sites]
    if not calls:
        return
    entry = function.entry_basic_block
    slots, restore = _loop_header(function)
    for call in calls:
        builder = _detach_call(call)
        target = entries[call.callee]
        env, *args = call.args
        if wrapped and target is not kept and target.name != proven_name(source):
            builder.call(_prefix(codegen, target, False), [env, *args])
            if kept and target is not symbols[source]:
                args = args[1:]
        if kept:
            measure = builder.call(_prefix(codegen, kept, True), [env, *args])
            args.insert(0, measure)
        for value, slot in zip(args, slots, strict=True):
            builder.store(value, slot)
        if restore is not None:
            builder.call(function.module.globals["llvm.stackrestore.p0"], [restore])
        builder.branch(entry)
