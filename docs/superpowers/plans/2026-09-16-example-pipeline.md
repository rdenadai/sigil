# Example Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Validate documented examples through semantic analysis and LLVM IR verification.

**Architecture:** Extend the existing parametrized example gate with the compiler pipeline. Known parser, semantic, and codegen gaps remain explicit strict xfails keyed by example filename.

**Tech Stack:** Python 3.13, pytest, llvmlite, Sigil lexer/parser/analyzer/codegen.

## Global Constraints

- Keep `docs/examples` as the source of truth.
- Do not invoke native linking or create `build/` artifacts.
- Preserve strict xfail behavior for unsupported documented features.

## Task 1: Extend Example Gate

**Files:**
- Modify: `tests/test_examples.py`

- [ ] Add imports for `llvmlite.binding`, `SemanticAnalyzer`, and `CodeGenerator`.
- [ ] Parse each example, analyze its AST, generate LLVM IR, and verify the IR.
- [ ] Add explicit strict xfail mappings for currently known semantic and codegen gaps.
- [ ] Run `uv run pytest tests/test_examples.py -q` and confirm supported examples pass.

## Task 2: Verify Repository

**Files:**
- No additional files.

- [ ] Run Ruff format and lint on the changed test.
- [ ] Run the fast test suite and inspect failures.
- [ ] Commit the gate change with `test: validate documented examples through codegen`.
