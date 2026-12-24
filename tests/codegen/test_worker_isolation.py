"""The text pass that gives each worker its own variables and traps.

docs/examples/04-expert/21f-workers.sl
"""

from src.codegen.workers import isolate_workers

IR = """@total = internal global i32 0
@text = internal constant [13 x i8] c"@llvm.trap()\\00"
@"sigil.ffi.init.done" = internal global i1 false

declare void @llvm.trap() #1

define void @run() {
  call void @llvm.trap()
  ret void
}
"""


def test_only_the_code_gets_the_trap_of_a_worker() -> None:
    isolated = isolate_workers(IR, frozenset({"total"}), library=False)
    assert 'c"@llvm.trap()\\00"' in isolated
    assert "  call void @sigil_worker_trap()\n" in isolated and "declare void @sigil_worker_trap()" in isolated


def test_only_the_named_variables_belong_to_a_worker() -> None:
    isolated = isolate_workers(IR, frozenset({"total", "sigil.ffi.init.done"}), library=True)
    assert "@total = internal thread_local global i32 0" in isolated
    assert '@"sigil.ffi.init.done" = internal thread_local global i1 false' in isolated
    assert "@text = internal constant" in isolated
