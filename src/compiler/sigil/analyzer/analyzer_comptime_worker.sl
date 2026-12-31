# SEP-051. The native distribution targets Linux x86-64. The child inherits
# the typed environment by copy-on-write, never the parent's mutable state.
from analyzer_comptime_math import ConstantProblem, ConstantValue
import std.formats.encoding as encoding

extern 'C' fn fork() -> int32
extern 'C' fn dup2(source: int32, destination: int32) -> int32
extern 'C' fn platform_errno_interrupted() -> int32
extern 'C' fn waitpid(pid: int32, status: ptr[int32], options: int32) -> int32
extern 'C' fn _exit(status: int32) -> None
extern 'C' fn alarm(seconds: int32) -> int32
extern 'C' fn getpagesize() -> int32
extern 'C' fn getrlimit(resource: int32, limits: ptr[int64]) -> int32
extern 'C' fn setrlimit(resource: int32, limits: ptr[int64]) -> int32
extern 'C' fn setitimer(which: int32, timer: ptr[int64], previous: ptr[int64]) -> int32
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn fileno(stream: ptr[byte]) -> int32
extern 'C' fn strlen(text: string) -> int64
extern 'C' fn pwrite(descriptor: int32, text: string, size: int64, position: int64) -> int64
extern 'C' fn tmpfile() -> ptr[byte]
extern 'C' fn open(filename: string, flags: int32, ...) -> int32
extern 'C' fn read(descriptor: int32, memory: ptr[byte], count: int64) -> int64
extern 'C' fn close(descriptor: int32) -> int32
extern 'C' fn fclose(stream: ptr[byte]) -> int32
extern 'C' fn fgetc(stream: ptr[byte]) -> int32
extern 'C' fn fputc(value: int32, stream: ptr[byte]) -> int32
extern 'C' fn fflush(stream: ptr[byte]) -> int32
extern 'C' fn fseek(stream: ptr[byte], offset: int64, origin: int32) -> int32
extern 'C' fn fread(data: ptr[byte], size: int64, count: int64, stream: ptr[byte]) -> int64
extern 'C' fn fwrite(data: ptr[byte], size: int64, count: int64, stream: ptr[byte]) -> int64

const STACK_LIMIT = 3
const CORE_LIMIT = 4
const ADDRESS_LIMIT = 9
const CPU_TIMER = 2

fn capacity(resource: int32, amount: int64, limits: ptr[int64]) -> bool:
    unsafe:
        if getrlimit(resource, limits) != 0:
            return false
        let current = limits.read()
        if current < 0 or current > amount:
            limits.write(amount)
        return setrlimit(resource, limits) == 0

# The compiler recurses once per level of the tree, up to the depth that E0415 allows, at some KiB each. The
# kernel lets the main stack grow to the soft limit, so raising it here is enough.
const COMPILER_STACK: int64 = 67108864

export fn raise_stack_limit() -> bool:
    unsafe:
        let limits = ptr[int64](calloc(2, 8))
        if limits.is_null():
            return false
        let raised = getrlimit(STACK_LIMIT, limits) == 0
        if raised:
            let current = limits.read()
            let maximum = limits.offset(1).read()
            # A negative value is RLIM_INFINITY.
            if current >= 0 and current < COMPILER_STACK:
                limits.write(maximum >= 0 and maximum < COMPILER_STACK ? maximum : COMPILER_STACK)
                raised := setrlimit(STACK_LIMIT, limits) == 0
        free(ptr[byte](limits))
        return raised

fn address_space() -> int64:
    unsafe:
        let descriptor = open('/proc/self/statm', 0)
        if descriptor < 0:
            return 0
        let pages: int64 = 0
        let data = calloc(32, 1)
        if not data.is_null():
            let size = read(descriptor, data, 32)
            for index in 0..size:
                let digit = int64(data.offset(index).read())
                if digit < 48 or digit > 57:
                    break
                pages := pages * 10 + digit - 48
            free(data)
        let _ = close(descriptor)
        return pages * int64(getpagesize())

export fn evaluation_timer(ticks: int64) -> bool:
    unsafe:
        let timer = ptr[int64](calloc(4, 8))
        if timer.is_null():
            return false
        timer.offset(2).write(ticks // 1000000)
        timer.offset(3).write(ticks % 1000000)
        let status = setitimer(CPU_TIMER, timer, ptr[int64]())
        free(ptr[byte](timer))
        return status == 0

export fn evaluation_stream() -> ptr[byte]:
    unsafe:
        return tmpfile()

export fn begin_evaluation(stream: ptr[byte], ticks: int64) -> int32:
    unsafe:
        if stream.is_null():
            return -1
        let pid = fork()
        if pid < 0:
            let _ = fclose(stream)
        if pid == 0:
            # Only the parent emits diagnostics. The allocator may abort
            # before control returns to the evaluator on exhaustion.
            let sink = open('/dev/null', 1)
            if sink < 0 or dup2(sink, 2) < 0:
                _exit(125)
            if sink != 2:
                let _ = close(sink)
            let _ = alarm(600)
            let base = address_space()
            let limits = ptr[int64](calloc(2, 8))
            if (base <= 0 or limits.is_null() or not capacity(CORE_LIMIT, 0, limits) or
                not capacity(STACK_LIMIT, 8388608, limits) or not capacity(ADDRESS_LIMIT, base + 268435456, limits)):
                _exit(125)
            free(ptr[byte](limits))
            # clock() checks the exact module budget during evaluation and
            # again before accepting a value. Give the evaluator time to
            # unwind with its source trace before the OS kills a stuck call.
            if not evaluation_timer(ticks + 100000):
                _exit(125)
        return pid

# Fixed-width scalars preserve negative zero, NaNs and the full int64 range.
# The stream is private to this execution and both processes share an ABI.
fn put_number(stream: ptr[byte], scratch: ptr[byte], value: int64) -> None:
    unsafe:
        ptr[int64](scratch).write(value)
        if fwrite(scratch, 8, 1, stream) != 1:
            _exit(125)

fn put_text(stream: ptr[byte], scratch: ptr[byte], text: string) -> None:
    let bytes = encoding.utf8(text)
    put_number(stream, scratch, bytes.len())
    unsafe:
        for item in bytes:
            if fputc(int32(item), stream) < 0:
                _exit(125)

fn put_value(stream: ptr[byte], scratch: ptr[byte], value: ConstantValue) -> None:
    put_text(stream, scratch, value.kind)
    put_number(stream, scratch, value.number)
    unsafe:
        ptr[float64](scratch).write(value.real)
        if fwrite(scratch, 8, 1, stream) != 1:
            _exit(125)
    put_text(stream, scratch, value.text)
    put_text(stream, scratch, value.variant)
    put_text(stream, scratch, value.proven_refinement)
    put_number(stream, scratch, value.frozen ? 1 : 0)
    put_number(stream, scratch, value.fields.len())
    for field in value.fields:
        put_text(stream, scratch, field)
    put_number(stream, scratch, value.dimensions.len())
    for dimension in value.dimensions:
        put_number(stream, scratch, dimension)
    put_number(stream, scratch, value.items.len())
    let index: int64 = 0
    loop index < value.items.len():
        let item = value.items.get(index)
        let start = index
        index += 1
        # Repeated immutable literals need one payload even at the 1 MiB boundary.
        if item.kind in ['int8', 'byte', 'bool', 'int32', 'int64']:
            loop index < value.items.len():
                let other = value.items.get(index)
                if other.kind != item.kind or other.number != item.number or other.frozen != item.frozen:
                    break
                index += 1
        put_number(stream, scratch, index - start)
        put_value(stream, scratch, item)

export fn send_evaluation(stream: ptr[byte], remaining: int64, result: Result[ConstantValue, ConstantProblem]) -> None:
    unsafe:
        let scratch = calloc(1, 8)
        if scratch.is_null():
            _exit(125)
        put_number(stream, scratch, remaining)
        match result:
            Ok(value) => send_value(stream, scratch, value)
            Err(problem) => send_problem(stream, scratch, problem)
        _exit(fflush(stream) == 0 ? 0 : 125)

fn unavailable() -> ConstantProblem:
    return ConstantProblem { code: 'E0408', message: 'could not complete the isolated comptime evaluation' }

fn get_number(stream: ptr[byte], scratch: ptr[byte]) -> Result[int64, ConstantProblem]:
    unsafe:
        if fread(scratch, 8, 1, stream) != 1:
            return Err(unavailable())
        return Ok(ptr[int64](scratch).read())

fn get_text(stream: ptr[byte], scratch: ptr[byte]) -> Result[string, ConstantProblem]:
    let count = try get_number(stream, scratch)
    let bytes: list[byte] = []
    unsafe:
        for _ in 0..count:
            let item = fgetc(stream)
            if item < 0:
                return Err(unavailable())
            bytes.append(byte(item))
    return Ok(encoding.from_utf8_lossy(bytes))

fn get_value(stream: ptr[byte], scratch: ptr[byte]) -> Result[ConstantValue, ConstantProblem]:
    let kind = try get_text(stream, scratch)
    let number = try get_number(stream, scratch)
    let real: float64 = 0.0
    unsafe:
        if fread(scratch, 8, 1, stream) != 1:
            return Err(unavailable())
        real := ptr[float64](scratch).read()
    let text = try get_text(stream, scratch)
    let variant = try get_text(stream, scratch)
    let proof = try get_text(stream, scratch)
    let frozen = try get_number(stream, scratch)
    let fields: list[string] = []
    let field_count = try get_number(stream, scratch)
    for _ in 0..field_count:
        fields.append(try get_text(stream, scratch))
    let value = ConstantValue(kind, number, real, text, [], fields, variant, frozen == 1)
    value.proven_refinement := proof
    let rank = try get_number(stream, scratch)
    for _ in 0..rank:
        value.dimensions.append(try get_number(stream, scratch))
    let count = try get_number(stream, scratch)
    loop value.items.len() < count:
        let copies = try get_number(stream, scratch)
        if copies < 1 or copies > count - value.items.len():
            return Err(unavailable())
        let item = try get_value(stream, scratch)
        for _ in 0..copies:
            value.items.append(item)
    return Ok(value)

fn send_value(stream: ptr[byte], scratch: ptr[byte], value: ConstantValue) -> None:
    put_number(stream, scratch, 1)
    put_value(stream, scratch, value)

fn send_problem(stream: ptr[byte], scratch: ptr[byte], problem: ConstantProblem) -> None:
    put_number(stream, scratch, 0)
    put_text(stream, scratch, problem.code)
    put_text(stream, scratch, problem.message)
    put_text(stream, scratch, problem.note)

fn receive(stream: ptr[byte], scratch: ptr[byte]) -> Result[ConstantValue, ConstantProblem]:
    let success = try get_number(stream, scratch)
    if success == 1:
        return get_value(stream, scratch)
    let code = try get_text(stream, scratch)
    let message = try get_text(stream, scratch)
    let note = try get_text(stream, scratch)
    return Err(ConstantProblem { code: code, message: message, note: note })

fn call_group(name: string, count: int64) -> string:
    let label = `'{name}'`
    return count == 1 ? label : `{label} ({count} calls)`

export fn traced_failure(calls: list[string], problem: ConstantProblem) -> ConstantProblem:
    if problem.stack_noted or problem.code not in ['E0408', 'E0409'] or calls.len() == 0:
        return problem
    let names: list[string] = []
    let index = calls.len() - 1
    let current = calls.get(index)
    let count: int64 = 0
    loop index >= 0:
        let name = calls.get(index)
        if name != current:
            names.append(call_group(current, count))
            current := name
            count := 0
        count += 1
        index -= 1
    names.append(call_group(current, count))
    let shown: list[string] = []
    if names.len() > 8:
        for group in 0..7:
            shown.append(names.get(group))
        shown.append('...')
        shown.append(names.get(names.len() - 1))
    else:
        shown := names
    let trace = ''.join(['in ', ', called by '.join(shown)])
    return ConstantProblem { ...problem, stack_noted: true,
                             note: problem.note == '' ? trace : `{problem.note}, {trace}` }

# A process killed at its stack limit cannot unwind to send a diagnostic.
# Journal active source names in the private stream. Positional writes do
# not advance the stream, so normal results replace the journal at byte 0.
const TRACE_BYTES: int64 = 65536

export fn trace_descriptor(stream: ptr[byte]) -> int32:
    unsafe:
        return fileno(stream)

export fn push_frame(descriptor: int32, offsets: list[int64], name: string) -> None:
    let position = offsets.get(offsets.len() - 1)
    let frame = `\n{name}`
    unsafe:
        let count = strlen(frame)
        # Include the terminating NUL. A pop writes one at the prior end.
        if (position >= 0 and position + count < TRACE_BYTES and
            pwrite(descriptor, frame, count + 1, position) == count + 1):
            offsets.append(position + count)
        else:
            offsets.append(-1)

export fn pop_frame(descriptor: int32, offsets: list[int64]) -> None:
    let _ = offsets.pop()
    let position = offsets.get(offsets.len() - 1)
    if position >= 0:
        unsafe:
            let _ = pwrite(descriptor, '', 1, position)

fn interrupted(stream: ptr[byte], problem: ConstantProblem) -> ConstantProblem:
    let bytes: list[byte] = []
    unsafe:
        if fseek(stream, 0, 0) != 0 or fgetc(stream) != 10:
            return problem
        for _ in 1..TRACE_BYTES:
            let item = fgetc(stream)
            if item < 0:
                return problem
            if item == 0:
                let text = encoding.from_utf8_lossy(bytes)
                return text == '' ? problem : traced_failure(text.split('\n'), problem)
            bytes.append(byte(item))
    return problem

fn child_failure(status: int32) -> ConstantProblem:
    let signal_number = status & 127
    let message = match signal_number:
        27 => 'the evaluation takes longer than 10 seconds of processor time'
        14 => 'the evaluation did not end after 600 seconds'
        7 or 11 => 'the calls are too deep for the 8 MiB of stack that an evaluation has'
        6 or 9 => 'the evaluation needs more than 256 MiB of memory'
        _ => ''
    if message == '':
        return unavailable()
    return ConstantProblem { code: 'E0409', message: message }

export fn receive_evaluation(stream: ptr[byte], pid: int32, ticks: list[int64]) -> Result[ConstantValue, ConstantProblem]:
    if pid < 0:
        return Err(unavailable())
    unsafe:
        let scratch = calloc(1, 8)
        let waited = waitpid(pid, ptr[int32](scratch), 0)
        loop waited < 0 and platform_errno_interrupted() != 0:
            waited := waitpid(pid, ptr[int32](scratch), 0)
        if waited != pid or scratch.is_null():
            free(scratch)
            let _ = fclose(stream)
            return Err(unavailable())
        let status = ptr[int32](scratch).read()
        if status != 0 or fseek(stream, 0, 0) != 0:
            let failure = interrupted(stream, child_failure(status))
            free(scratch)
            let _ = fclose(stream)
            if (status & 127) == 27:
                ticks.set(0, 0)
            return Err(failure)
        let remaining = get_number(stream, scratch)
        let result = match remaining:
            Ok(_) => receive(stream, scratch)
            Err(problem) => Err(problem)
        let left = match remaining:
            Ok(value) => value
            Err(_) => int64(0)
        ticks.set(0, left)
        free(scratch)
        let _ = fclose(stream)
        return result
