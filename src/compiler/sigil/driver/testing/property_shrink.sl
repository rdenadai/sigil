# The search for a smaller counterexample: candidates are replayed in the test program.
import std.chrono.time as time
import std.files.path as path
import std.files.io as io
from package_git_tree import sha256_bytes
from build_workspace import temporary_directory
from test_record import blocks_retry
from property_process import MAX_CHOICES, NO_VALUE, PropertyArgument, PropertyRun, interrupted, read_bytes, status_word, shown_arguments
from property_process import remove_temporary, execute, used_choices, encode_choices, failure_key

extern 'C' fn rmdir(directory: string) -> int32

const SHRINK_NEIGHBORS: int64 = 8

export class ShrinkSearch:
    # Count attempts on distinct candidates. Storing the vectors themselves
    # can cost hundreds of MiB for large generated cases.
    pub seen: set[string] = {}
    pub best: list[int64]
    pub remaining: int64
    pub shrinks: int64 = 0
    pub started: time.Instant = time.monotonic()
    pub program: string
    pub index: string
    pub owner: string
    pub status_file: string = ''
    pub shown_file: string = ''
    pub failure: string
    pub environment: map[string, string]
    # An attempt that must not be repeated ends the search.
    pub blocked: bool = false

    fn new(program: string, index: string, owner: string, best: list[int64], remaining: int64, failure: string,
           environment: map[string, string]):
        self.program = program
        self.index = index
        self.owner = owner
        self.best = best
        self.remaining = remaining
        self.failure = failure
        self.environment = environment
        let folder = path.parent(program)
        let slot = environment.get('SIGIL_TEST_SLOT', index)
        self.status_file := path.join(folder, `property-status.{slot}`)
        self.shown_file := path.join(folder, `property-values.{slot}`)

record PropertyReplay:
    execution: PropertyRun
    used: list[int64] = []
    shown: list[PropertyArgument] = []
    failed: bool = false

fn unsigned_less(left: int64, right: int64) -> bool:
    let bias = int64.lowest()
    return (left ^ bias) < (right ^ bias)

fn simpler(left: list[int64], right: list[int64]) -> bool:
    if left.len() != right.len():
        return left.len() < right.len()
    for index in 0..left.len():
        let a = left.get(index)
        let b = right.get(index)
        if a != b:
            return unsigned_less(a, b)
    return false

fn can_try(search: ShrinkSearch) -> bool:
    return not interrupted() and search.remaining > 0 and search.started.elapsed().seconds() < 60.0

fn clear_replay(folder: string, filename: string) -> None:
    remove_temporary(filename)
    unsafe:
        let _ = rmdir(folder)

export async fn replay_property(search: ShrinkSearch, choices: list[int64], show: bool, mode: string = 'replay') -> PropertyReplay:
    if interrupted() or search.blocked:
        return PropertyReplay { execution: PropertyRun {} }
    # One private directory per attempt prevents overwriting a file left
    # by an earlier child. Only the saved failure needs a durable write.
    let folder = match temporary_directory(path.parent(search.program)):
        Ok(directory) => directory
        Err(_) => ''
    if folder == '':
        return PropertyReplay { execution: PropertyRun {} }
    let input_file = path.join(folder, 'choices')
    let ready = match await io.write_bytes(input_file, encode_choices(choices)):
        Ok(_) => true
        Err(_) => false
    if not ready:
        clear_replay(folder, input_file)
        return PropertyReplay { execution: PropertyRun {} }
    let shown_file = show ? search.shown_file : ''
    let args = [search.index, mode, search.owner, shown_file, search.status_file, input_file]
    let execution = await execute(search.program, args, show ? 10 : 1, true, extra=search.environment)
    let words = read_bytes(search.status_file, (MAX_CHOICES + 1) * 8)
    let position = status_word(words, 0) ?? NO_VALUE
    let values = show ? shown_arguments(search.shown_file) : []
    let result_key = failure_key(execution)
    search.blocked := blocks_retry(execution.observed)
    remove_temporary(search.status_file)
    remove_temporary(search.shown_file)
    clear_replay(folder, input_file)
    return PropertyReplay {
        execution: execution, used: used_choices(words), shown: values,
        failed: not search.blocked and position >= 0 and result_key != '' and (search.failure == '' or result_key == search.failure),
    }

async fn try_smaller(search: ShrinkSearch, choices: list[int64]) -> bool:
    if not can_try(search) or not simpler(choices, search.best):
        return false
    let fingerprint = match sha256_bytes(encode_choices(choices)):
        Ok(digest) => digest
        Err(_) => ''
    if fingerprint != '' and not search.seen.add(fingerprint):
        return false
    search.remaining -= 1
    let replay = await replay_property(search, choices, false)
    if replay.failed and simpler(replay.used, search.best):
        search.best := replay.used
        search.shrinks += 1
        return true
    return false

async fn replace_choices(search: ShrinkSearch, indices: list[int64], value: int64) -> bool:
    let candidate = search.best.clone()
    for index in indices:
        if index >= candidate.len():
            return false
        candidate.set(index, value)
    return await try_smaller(search, candidate)

fn previous_word(word: int64) -> int64:
    return word == int64.lowest() ? int64.highest() : word - 1

async fn lower_choices(search: ShrinkSearch, indices: list[int64]) -> None:
    let index = indices.get(0)
    let original = search.best.get(index)
    if original == 0:
        return
    for small in [int64(0), int64(1), int64(2)]:
        if await replace_choices(search, indices, small):
            return
    # The top bit of an unsigned choice does not belong to its sign. Keep
    # arithmetic on its upper 63 bits in range and preserve its low bit.
    let parity = original & 1
    let low: int64 = 0
    let high = (original >> 1) & int64.highest()
    loop high - low > 1 and can_try(search):
        let middle = low + ((high - low) // 2)
        if await replace_choices(search, indices, (middle << 1) | parity):
            high := middle
        else:
            low := middle
    let last = (high << 1) | parity
    if last != 0:
        let _ = await replace_choices(search, indices, previous_word(last))

fn without_block(choices: list[int64], start: int64, size: int64) -> list[int64]:
    let remaining: list[int64] = []
    for index in 0..choices.len():
        if index < start or index >= start + size:
            remaining.append(choices.get(index))
    return remaining

async fn remove_blocks(search: ShrinkSearch) -> None:
    let size = search.best.len() // 2
    loop size > 0 and can_try(search):
        let start = search.best.len() - size
        loop start >= 0 and can_try(search):
            let candidate = without_block(search.best, start, size)
            if not await try_smaller(search, candidate):
                if start > 0 and candidate.get(start - 1) != 0:
                    candidate.set(start - 1, previous_word(candidate.get(start - 1)))
                    let _ = await try_smaller(search, candidate)
                start -= size <= SHRINK_NEIGHBORS ? 1 : size // 2
            start := min(start, search.best.len() - size)
        size := size <= SHRINK_NEIGHBORS ? size - 1 : size // 2

async fn clear_blocks(search: ShrinkSearch) -> None:
    for size in [SHRINK_NEIGHBORS, int64(4), int64(2)]:
        let start = search.best.len() - size
        loop start >= 0 and can_try(search):
            let indices: list[int64] = []
            for index in start..(start + size):
                indices.append(index)
            let _ = await replace_choices(search, indices, 0)
            start -= size

async fn lower_equal_choices(search: ShrinkSearch) -> None:
    let counts: map[int64, int64] = {}
    for choice in search.best:
        if choice != 0:
            counts.set(choice, counts.get(choice, 0) + 1)
    let repeated: list[int64] = []
    for choice, count in counts:
        if count > 1:
            repeated.append(choice ^ int64.lowest())
    repeated.sort()
    let next = repeated.len()
    loop next > 0 and can_try(search):
        next -= 1
        let value = repeated.get(next) ^ int64.lowest()
        let indices: list[int64] = []
        for index in 0..search.best.len():
            if search.best.get(index) == value:
                indices.append(index)
        if indices.len() > 1:
            await lower_choices(search, indices)

async fn exchange_choices(search: ShrinkSearch) -> None:
    let first: int64 = 0
    loop first < search.best.len() and can_try(search):
        let second = first + 1
        loop second < search.best.len() and second <= first + SHRINK_NEIGHBORS and can_try(search):
            let left = search.best.get(first)
            let right = search.best.get(second)
            if unsigned_less(right, left):
                let candidate = search.best.clone()
                candidate.set(first, right)
                candidate.set(second, left)
                let _ = await try_smaller(search, candidate)
            second += 1
        first += 1

async fn move_between_choices(search: ShrinkSearch) -> None:
    let first: int64 = 0
    loop first < search.best.len() and can_try(search):
        let second = first + 1
        loop second < search.best.len() and second <= first + SHRINK_NEIGHBORS and can_try(search):
            let step = search.best.get(first)
            loop step > 0 and second < search.best.len() and can_try(search):
                let left = search.best.get(first)
                let right = search.best.get(second)
                if step <= left and right > 0 and step <= int64.highest() - right:
                    let candidate = search.best.clone()
                    candidate.set(first, left - step)
                    candidate.set(second, right + step)
                    if await try_smaller(search, candidate):
                        continue
                step := step // 2
            second += 1
        first += 1

async fn remove_elements(search: ShrinkSearch) -> None:
    let index: int64 = 0
    loop index < search.best.len() and can_try(search):
        for size in int64(1)..int64(5):
            let start = index + 1 + size
            loop index < search.best.len() and start + size <= search.best.len() and can_try(search):
                let count = search.best.get(index)
                if count <= 0:
                    break
                let remaining = without_block(search.best, start, size)
                remaining.set(index, count - 1)
                if not await try_smaller(search, remaining):
                    start += size
        index += 1

export async fn shrink_property(search: ShrinkSearch) -> PropertyReplay:
    let original = search.best
    let previous: int64 = -1
    loop can_try(search) and previous != search.shrinks:
        previous := search.shrinks
        await remove_blocks(search)
        await clear_blocks(search)
        let count = search.best.len()
        loop count > 0 and can_try(search):
            count -= 1
            if count < search.best.len():
                await lower_choices(search, [count])
        await lower_equal_choices(search)
        await exchange_choices(search)
        await move_between_choices(search)
        if previous == search.shrinks:
            await remove_elements(search)
    let reduced = await replay_property(search, search.best, true)
    if reduced.failed or interrupted():
        return reduced
    # The reduced case stopped reproducing the failure. Only persist an
    # original case that still fails the same way when replayed on its own.
    search.shrinks := 0
    search.best := original
    return await replay_property(search, original, true)
