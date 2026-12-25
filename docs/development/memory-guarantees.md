# Memory Guarantees and Their Tests

For maintainers. The guide page [Memory safety](../lang/04-expert/19-memory-safety.md) makes these
promises. A change of the code behind one of them needs its test, and a new promise needs a row here.
`tests/test_guide_status.py` checks that each test still exists.

## Memory

| Rule | Code | Test |
|---|---|---|
| An object stays while something refers to it | `src/codegen/statements/ownership/`, `src/runtime/lists.c`, `src/runtime/maps.c` | `tests/e2e/test_native_random_classes.py`, `tests/e2e/test_native_changes_while_compared.py::test_a_method_can_replace_every_variable` |
| The body of a loop can change its collection | `src/codegen/statements/control_flow.py` | `tests/e2e/test_native_changes_in_loops.py::test_a_loop_whose_body_empties_and_fills_its_collection` |
| An access outside a collection stops the program | `src/codegen/traps.py`, `sigil_report_at` | `tests/e2e/test_native_element_access.py::test_a_refused_access_reports_its_position` |
| An access outside a `SharedBuffer` stops the program | `at` in `src/runtime/std/system/shared.c` | `tests/e2e/shared/test_buffers.py::test_an_access_outside_the_buffer_ends_the_program` |
| Only an `Option` can be `None` | `src/analyzer/` | `tests/analyzer/test_option_result.py::test_none_is_rejected_by_non_optional_type` |
| No code reads a field without a value | `src/analyzer/` | `tests/analyzer/test_unset_fields.py::test_a_constructor_cannot_reach_a_field_without_a_value` |
| Arithmetic and casts that do not fit stop the program | `src/codegen/traps.py` | `tests/e2e/test_native_runtime_errors.py::test_an_invalid_operation_prints_its_message` |
| A stack overflow stops the program with a message | `src/runtime/stack.c` | `tests/e2e/test_native_stack_overflow.py::test_a_stack_overflow_is_explained_after_the_output`, `tests/e2e/test_native_stack_overflow.py::test_an_overflow_in_a_worker_ends_the_program` |
| C calls and pointer access need `unsafe:` | `src/analyzer/` | `tests/analyzer/test_ffi.py::test_call_of_an_import_needs_an_unsafe_block`, `tests/analyzer/test_ffi.py::test_pointer_access_needs_unsafe` |
| The tools find cycles of objects | `src/linter/`, `src/runtime/testing/` | `tests/linter/test_reference_cycles.py::test_other_cycles_are_reported`, `tests/e2e/test_native_unreachable_objects.py::test_a_test_fails_when_it_leaves_objects_that_nothing_can_reach` |

## Tasks

The code is `src/runtime/tasks/executor.c`.

| Rule | Test |
|---|---|
| A Task lets others run only at the listed places | `tests/e2e/tasks/test_switch_points.py::test_a_task_lets_others_run_only_at_known_places` |
| A change without an `await` is whole | `tests/e2e/tasks/test_switch_points.py::test_a_change_without_an_await_is_whole` |
| A cancelled Task stops at its next `await`, also one that would not wait | `tests/e2e/tasks/test_switch_points.py::test_a_cancelled_task_stops_at_an_await_that_would_not_wait` |
| Ready Tasks run in order | `tests/e2e/tasks/test_executor.py::test_spawn_and_await_follow_fifo_order` |
| Tasks that wait only for each other end the program | `tests/e2e/tasks/test_async_programs.py::test_a_deadlock_aborts_with_the_runtime_message` |

## Workers

The code is in `src/runtime/workers/`, and that of `SharedBuffer` in `src/runtime/std/system/shared.c`.
`run_everywhere` also runs a program under ThreadSanitizer. It sees the memory of the messages, but not a
wrong order of `SharedBuffer`, whose accesses are all atomic. So the test of the atomics is a C
program with plain memory between two threads.

| Rule | Test |
|---|---|
| Each worker has its own variables | `tests/e2e/workers/test_values.py::test_every_worker_has_its_own_variables` |
| Only types that can be copied cross | `tests/cli/test_std_worker.py::test_types_that_do_not_cross` |
| A message is a copy from the call of `send` | `tests/e2e/workers/test_channels.py::test_a_message_is_a_copy_from_the_time_of_the_call` |
| The messages of one sender arrive in order | `tests/e2e/workers/test_channels.py::test_messages_arrive_in_order_through_a_full_channel`, `tests/e2e/workers/test_channels.py::test_many_senders_and_one_receiver` |
| `spawn`, a message, `close`, and `join` order the shared bytes | `tests/e2e/workers/test_memory_order.py::test_a_handover_shows_what_was_written_before_it` |
| An atomic orders the memory around it | `tests/e2e/shared/test_atomic_order.py::test_an_atomic_orders_the_memory_around_it`, `tests/e2e/shared/test_two_processes.py::test_a_lock_of_atomics_orders_the_plain_views` |
| Atomic additions are not lost | `tests/e2e/shared/test_two_processes.py::test_atomic_adds_of_several_processes_are_not_lost`, `tests/e2e/workers/test_channels.py::test_a_shared_buffer_is_the_same_memory` |

## Stops

| Rule | Test |
|---|---|
| In the main program: no `finally`; an index error writes the text of open files, the others lose it | `tests/e2e/files/test_open_files.py::test_what_a_program_that_stops_does_with_unwritten_text` |
| The main program ends its workers | `tests/e2e/workers/test_endings.py::test_a_trap_in_the_main_thread_ends_the_process` |
| A worker ends alone, and `join` says `Trapped` | `tests/e2e/workers/test_endings.py::test_a_trap_ends_only_the_worker` |
| A worker leaves no descriptor and no lock | `tests/e2e/workers/test_trapped_resources.py::test_many_traps_leave_no_descriptor_and_no_lock` |
| The memory of a trapped worker stays | measured by hand: [SEP-045](../proposals/045-workers-and-isolates.md#traps) |
| No memory left and `process.exit` end the whole program | `tests/e2e/workers/test_endings.py::test_workers_that_use_all_the_memory_end_with_a_message`, `tests/e2e/workers/test_endings.py::test_process_exit_does_not_wait` |

## Without a test

- The order of `SharedBuffer` after a handover on a processor with weak order, such as ARM: the test
  runs on x86-64, where the processor keeps the order of writes. The locks give the order, and
  ThreadSanitizer checks them through the messages.
- Workers that wait for each other, and a Task that waits for a message that nobody sends, wait for ever.
