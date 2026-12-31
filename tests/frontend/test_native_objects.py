"""Exercise class ownership and standard runtime handles in the Sigil backend."""

import os
from pathlib import Path
import subprocess

import pytest

from src import main as compiler
from src.cli.toolchain import LinkOptions
from src.runtime_sources import RuntimeParts
from tests.analyzer.test_field_targets import CLASSES


def build_and_run(
    native_codegen: Path, root: Path, *, files: bool = False, runtime: RuntimeParts | None = None
) -> subprocess.CompletedProcess[str]:
    destination = root / "program.o"
    built = subprocess.run(
        [native_codegen, "compile-object", root / "main.sl", destination],
        text=True,
        capture_output=True,
        timeout=30,
        env={**os.environ, "PATH": ""},
    )
    assert (built.returncode, built.stdout, built.stderr) == (0, "", "")
    executable = root / "program"
    assert compiler.link_program(
        destination, executable, root, LinkOptions(), runtime or RuntimeParts(files=files), sanitize=True
    )
    return subprocess.run(
        [executable],
        text=True,
        capture_output=True,
        timeout=15,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:exitcode=99"},
    )


@pytest.mark.e2e
def test_native_infers_a_base_class_list_in_either_order(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Base:
    pub fn value(self) -> int64:
        return 1

class Derived(Base):
    pub override fn value(self) -> int64:
        return 2

fn first(items: list[Base]) -> int64:
    return items.get(0).value()

fn main():
    let base = Base()
    let derived = Derived()
    let forward = [base, derived]
    let backward = [derived, base]
    print(first(forward))
    print(first(backward))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "1\n2\n", "")


@pytest.mark.e2e
def test_constructor_calls_instance_method_after_initializing_fields(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Queue[T]:
    entries: list[T] = []
    limit: int64
    fn new(items: list[T], limit: int64):
        self.limit = limit
        for item in items:
            self.append(item)
    fn append(self, item: T):
        if self.entries.len() < self.limit:
            self.entries.append(item)
    pub fn first(self) -> T:
        return self.entries.get(0)

class Base:
    pub observed: int32 = 0
    fn new():
        self.observed := self.read()
    pub fn read(self) -> int32:
        return 1

class Child(Base):
    actual: int32 = 42
    fn new():
        super()
    pub override fn read(self) -> int32:
        return self.actual

fn main():
    let word = 'three'.upper()
    let queue = Queue([word], 1)
    print(queue.first())
    let child = Child()
    print(child.observed)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "THREE\n42\n", "")


@pytest.mark.e2e
def test_native_codegen_reads_object_and_protocol_fields_before_the_compound_rhs(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Counted:
    count: int64
class Counter:
    pub count: int64 = 10
    pub factor: float64 = 1.5
fn overwrite(counter: Counter, value: int64) -> int64:
    counter.count := 99
    return value
fn adjust(counter: Counted, original: Counter):
    counter.count += overwrite(original, 3)
    counter.count %= 4
fn main():
    let counter = Counter()
    counter.count += overwrite(counter, 2)
    print(counter.count)
    counter.factor *= 4.0
    print(counter.factor == 6.0)
    adjust(counter, counter)
    print(counter.count)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "12\ntrue\n3\n", "")


@pytest.mark.e2e
def test_native_codegen_holds_nested_field_targets_across_rhs_calls(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Counter:
    pub value: int32
    fn new(value: int32):
        self.value = value
class Box:
    pub child: Counter
    fn new(child: Counter):
        self.child = child
fn swap(box: Box, new_child: Counter) -> int32:
    box.child := new_child
    return 7
fn main():
    let original = Counter(3)
    let replacement = Counter(50)
    let box = Box(original)
    let maybe_box: Option[Box] = box
    if maybe_box is Box:
        maybe_box.child.value += swap(box, replacement)
    print(original.value)
    print(box.child.value)
    box.child.value := 2
    print(replacement.value)
    let maybe_counter: Option[Counter] = replacement
    if maybe_counter is Counter:
        maybe_counter.value := 4
    print(replacement.value)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "10\n50\n2\n4\n", "")


@pytest.mark.e2e
def test_native_codegen_manages_classes_across_modules(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "store.sl").write_text(
        """module store
export class Cell:
    pub name: string
    pub history: list[string] = []
    fn new(self, name: string):
        self.name = name
        if name == 'redirect':
            self := Cell('replacement')
        return self
    pub fn change(self, next_name: string) -> string:
        self.history.append(self.name)
        self.name := next_name
        return self.name
    pub fn equals(self, other: Self) -> bool:
        return self.name == other.name
    pub static fn make(suffix: string) -> Cell:
        return Cell(`cell-{suffix}`)
"""
    )
    (tmp_path / "main.sl").write_text(
        """import store as api
fn change(item: api.Cell) -> string:
    return item.change(`{item.name}!`)
fn main():
    let cell = api.Cell.make('λ')
    let copies = [cell]
    let same = copies.get(0)
    let saved = (cell,)
    let snapshot = match saved:
        (item,) => item
    print(change(same))
    print(cell.name)
    print(cell.history.get(0))
    print(snapshot.name)
    print(snapshot.history.len())
    print(cell is snapshot)
    print(copies.contains(api.Cell.make('λ!')))
    print(cell == api.Cell.make('λ!'))
    let another = api.Cell.make('second')
    print(another.history.len())
    let redirected = api.Cell('redirect')
    print(redirected.name)
"""
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "cell-λ!\ncell-λ!\ncell-λ\ncell-λ\n0\nfalse\ntrue\ntrue\n0\nreplacement\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_rejects_writes_through_frozen_class_aliases(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Cell:
    pub name: string = 'original'
fn main():
    let saved = (Cell(),)
    let frozen = match saved:
        (item,) => item
    frozen.name := 'changed'
"""
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout) == (1, "")
    assert "cannot change a frozen object" in result.stderr
    assert result.stderr.endswith(":7:17\n")


@pytest.mark.e2e
def test_native_codegen_runs_standard_file_buffer(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.files.io as io
fn main():
    let contents = io.buffer('λ')
    print(contents.size())
    print(match contents.text():
        Ok(text) => text
        Err(issue) => issue.message
    )
    contents.clear()
    print(contents.size())
    print(match contents.write_bytes([byte(255)]):
        Ok(_) => true
        Err(_) => false
    )
    print(match contents.text():
        Ok(_) => false
        Err(issue) => issue.reason == io.IoReason.InvalidData
    )
"""
    )

    result = build_and_run(native_codegen, tmp_path, files=True)
    assert (result.returncode, result.stdout, result.stderr) == (0, "2\nλ\n0\ntrue\ntrue\n", "")


@pytest.mark.e2e
def test_native_codegen_accesses_and_rearranges_matrices(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn mark(label: string, value: int64) -> int64:
    print(label)
    return value
fn main():
    let m: Matrix[int64] = m![[1, 2], [3, 4]]
    let at = [1, 0]
    let reversed = [1, 0]
    print(m.rank())
    print(m.size())
    print(m.dtype())
    print(m.shape())
    print(m.get([0, 1]))
    print(m.get(at))
    m.set(value=mark('value', 9), indices=[mark('row', 1), mark('column', 0)])
    print(m.get(at))
    print(m.copy())
    print(m.transpose())
    print(m.reshape([4]))
    print(m.permute_axes(reversed))
    print(m.expand_dims(0).squeeze(0))
    print(m.flip(1))
    print(m.repeat(axis=0, count=2))
    print(m.diagonal())
    let booleans: Matrix[bool] = m![true, false]
    booleans.set([1], true)
    print(booleans.get([1]))
    let f32: Matrix[float32] = m![16777218, 0.25]
    print(f32)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(matrices=True))
    assert (result.returncode, result.stderr) == (0, "")
    assert (
        result.stdout
        == """2
4
int64
[2, 2]
2
3
row
column
value
9
[[1, 2],
 [9, 4]]
[[1, 9],
 [2, 4]]
[1, 2, 9, 4]
[[1, 9],
 [2, 4]]
[[1, 2],
 [9, 4]]
[[2, 1],
 [4, 9]]
[[1, 2],
 [1, 2],
 [9, 4],
 [9, 4]]
[1, 4]
true
[16777218, 0.25]
"""
    )


@pytest.mark.e2e
def test_native_codegen_calls_matrix_standard_kernels(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.numbers.matrix as matrix
fn main():
    let dimensions = [2, 2]
    let a = matrix.ones[int32](dimensions)
    let b = matrix.full_like(a, 4)
    print(matrix.linspace[float32](0.0, 1.0, 5))
    print(matrix.concatenate([a, b], 1))
    print(matrix.add(a, b))
    print(matrix.matmul(a, b))
    print(matrix.where(matrix.equal(a, 1), a, 3))
    let bad: Matrix[int32] = m![1, 2, 3]
    print(matrix.add(a, bad))
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(matrices=True))
    assert (result.returncode, result.stderr) == (0, "")
    assert (
        result.stdout
        == """[0, 0.25, 0.5, 0.75, 1]
[[1, 1, 4, 4],
 [1, 1, 4, 4]]
Ok([[5, 5],
 [5, 5]])
Ok([[8, 8],
 [8, 8]])
[[1, 1],
 [1, 1]]
Err(MatrixError { reason: Shape, message: matrix.add: the shapes [2, 2] and [3] do not fit together: axis 1 of the result would need length 2 and 3 })
"""
    )


@pytest.mark.e2e
def test_native_codegen_reduces_and_converts_matrices(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.numbers.matrix import MatrixError
fn main() -> Result[None, MatrixError]:
    let a: Matrix[int64] = m![[1, 2], [3, 4]]
    let mask: Matrix[bool] = m![[true, false], [false, true]]
    print(a.sum())
    print(a.sum(axis=0))
    print(a.mean())
    print(a.mean(1))
    print(a.argmin(axis=1))
    print(a.cumsum(0))
    print(a.argsort(1))
    print(a.median())
    print(a.var(ddof=1))
    print(a.std(ddof=1, axis=1))
    print(a.quantile(axis=1, part=0.5))
    print(a.matmul(a))
    print(a.clip(upper=3, lower=2))
    print(mask.all(0))
    print(mask.any())
    print(mask.negated())
    print(mask.both(mask.negated()))
    print((try a.convert[float32]()).sqrt().pow(2.0))
    let wide = try a.convert[float64]()
    print(wide.dtype())
    print(try a.to_rows())
    print(try a.to_flat_list())
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(matrices=True))
    assert (result.returncode, result.stderr) == (0, "")
    assert (
        result.stdout
        == """10
[[4, 6]]
2.5
[[1.5],
 [3.5]]
[[0],
 [0]]
[[1, 2],
 [4, 6]]
[[0, 1],
 [0, 1]]
2.5
1.6666666666666667
[[0.7071067811865476],
 [0.7071067811865476]]
[[1.5],
 [3.5]]
[[7, 10],
 [15, 22]]
[[2, 2],
 [3, 3]]
[[false, false]]
true
[[false, true],
 [true, false]]
[[false, false],
 [false, false]]
[[1, 1.9999999],
 [3, 4]]
float64
[[1, 2], [3, 4]]
[1, 2, 3, 4]
"""
    )


@pytest.mark.e2e
def test_native_gzip_streams_keep_shared_handles_and_return_errors(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.files.gzip as gzip
import std.formats.encoding as encoding

fn main() -> Result[None, Error]:
    let compressor = gzip.Compressor(level=4)
    let alias = compressor
    let first = compressor.add(encoding.utf8('hello '))
    let second = alias.add(encoding.utf8('world'))
    let compressed = [...first, ...second, ...compressor.finish()]
    let roundtrip = try gzip.decompress(compressed)
    print(encoding.from_utf8_lossy(roundtrip))
    match gzip.decompress(compressed, limit=4):
        Ok(data) => print(data)
        Err(issue) => print(issue.reason)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(gzip=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "hello world\nTooLarge\n", "")


@pytest.mark.e2e
def test_native_regex_preserves_match_lifetimes_and_parse_errors(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        r"""import std.formats.regex as regex
from std.formats.regex import Match

fn main():
    let pattern = regex.compile(r'(?<word>\p{L}+)')
    let matches = pattern.find_all('Água café')
    print(pattern.match('azul'))
    for place in matches:
        print(place.get('word') ?? 'missing')
    print(pattern.replace('um dois', '${word}!'))
    match regex.parse('a(b'):
        Ok(_) => print('accepted')
        Err(issue) => print(issue.position)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(patterns=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\nÁgua\ncafé\num! dois!\n1\n", "")


@pytest.mark.e2e
def test_native_destructures_inherited_class_fields(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Base:
    pub words: list[string] = ['start']

class Child(Base):
    pub marker: int32 = 9

fn main() -> None:
    const Base { words: first } = Child()
    let other: list[string] = []
    let code = 0
    Child { words: other, marker: code } := Child()
    print(first.get(0))
    print(other.get(0))
    print(code)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "start\nstart\n9\n", "")


@pytest.mark.e2e
def test_object_keeps_class_ownership_across_calls(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Box:
    pub value: int32 = 42

fn keep(value: Object) -> Object:
    return value

fn main() -> None:
    let box = Box()
    let stored: Object = box
    let other = keep(stored)
    print(box.value)
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "42\n", "")


@pytest.mark.e2e
def test_projected_writes_and_postfix_on_method_result(native_codegen: Path, tmp_path: Path) -> None:
    source = CLASSES + """fn main() -> None:
    let outer = Outer()
    let old = outer.get().leaf.n++
    print(old)
    print(outer.inner.leaf.n)
    outer.inner.open.n := 8
    outer.inner.open.n += 2
    print(outer.inner.open.n)
"""
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "1\n2\n10\n", "")


@pytest.mark.e2e
def test_deep_coalesce_preserves_short_circuit_and_string_ownership(native_codegen: Path, tmp_path: Path) -> None:
    chain = "empty ?? " * 1200
    (tmp_path / "main.sl").write_text(
        "fn fallback() -> string:\n"
        "    print('fallback')\n"
        "    return 'last'\n"
        "fn main() -> None:\n"
        "    let empty: Option[string] = None\n"
        "    let held: Option[string] = `kept {42}`\n"
        f"    print({chain}held ?? fallback())\n"
        "    print(empty ?? empty ?? fallback())\n",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "kept 42\nfallback\nlast\n", "")
