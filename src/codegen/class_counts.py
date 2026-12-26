"""The common paths of the count of the references to an object, in the generated code.

`sigil_class_retain`, and `sigil_class_release` when the object keeps an owner, change one number. Generated code has
its own definition of both, so the optimizer can put them in place, and removes a retain and a release that follow each
other. The end of an object stays in `src/runtime/ownership.c`.
"""

from __future__ import annotations

from llvmlite import ir  # type: ignore[import-untyped]

_COUNT = ir.IntType(64)
# The two highest bits are flags: the object is frozen, or a Weak refers to it. See `SIGIL_CLASS_FLAGS`.
FLAGS = 3 << 62


def define_class_counts(module: ir.Module) -> None:
    """Define the functions that the module calls. The names are internal, so the C functions stay for the runtime."""
    for name in ("sigil_class_retain", "sigil_class_release"):
        function = module.globals.get(name)
        if function is None:
            continue
        function.linkage = "internal"
        function.attributes.add("alwaysinline")
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        address = function.args[0]
        with builder.if_then(builder.icmp_unsigned("!=", address, ir.Constant(address.type, None))):
            count = builder.bitcast(address, _COUNT.as_pointer())
            header = builder.load(count, name="count")
            if name == "sigil_class_retain":
                builder.store(builder.add(header, _COUNT(1)), count)
            else:
                last = builder.icmp_unsigned("==", builder.and_(header, _COUNT(~FLAGS & (1 << 64) - 1)), _COUNT(1))
                with builder.if_else(last, likely=False) as (ends, stays):
                    with ends:
                        end = ir.Function(module, function.function_type, name="sigil_class_release_last")
                        builder.call(end, (address,))
                    with stays:
                        builder.store(builder.sub(header, _COUNT(1)), count)
        builder.ret_void()
