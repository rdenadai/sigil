# Text file I/O (#699)

Use this opt-in benchmark to separate building rows, file access, and
processing text. Each of 100,000 rows has a decimal index, a space,
`café`, a NUL, a fox emoji and LF. The Python driver checks the bytes
after every write and a rolling Unicode scalar checksum after every read.
For a last line without LF the checksum still folds one LF per record.
The main input has 1,688,890 bytes and checksum 659453546.

## Reproduce

Run from the repository root with Bash, Linux, GNU time, and both LLVM
toolchains. Set TMPDIR to a writable directory on the filesystem to
measure. Select an available CPU. The glibc allocation probe and strace
are optional. For basic timings omit the cc command and the two options
`--probe "$out/count.so" --trace`.

```sh
set -eu
bench=tests/benchmarks/file_text
out=$(mktemp -d)
findmnt -T "$out" -no FSTYPE
uv run python -c 'import llvmlite; print(llvmlite.__version__)'
cc -Wall -Wextra -O2 -shared -fPIC "$bench/count.c" -o "$out/count.so"
for v in 20 21; do (
    export PATH="/usr/lib/llvm-$v/bin:$PATH"
    opt --version
    llc --version | head -1
    uv run python -m src.main "$bench/text.sl" --optimize --build-dir "$out/$v"
); done
taskset -c 5 uv run python "$bench/measure.py" "$out/20/text" "$out/21/text" \
    --size 100000 --pairs 10 --probe "$out/count.so" --trace > "$out/results.jsonl"
echo "$out"
```

The driver uses a temporary directory for inputs, traces and output and
cleans it up on exit, including failures. Keep the builds and JSONL in
`$out` for inspection. Controls cover zero rows, a single terminated line,
no final LF, UTF-8 and embedded NUL, invalid UTF-8, missing files, and a
short three-byte read followed by a failing read_exact at EOF. On Linux
with /dev/full the write and buffered close paths must report NoSpace.

## Interpreting the samples

Each case gets one warm-up and ten trials with shuffled build order.
CPU and wall times cover a complete invocation including GNU time,
startup, output and cleanup. RSS is GNU time's peak for the child.
The two internal wall intervals in milliseconds come from monotonic
clock readings in the Sigil program.

| Mode | first_ms | second_ms |
| --- | --- | --- |
| write | build rows and join | fs.write_text |
| stream-write | build the same rows | create, write per row and close |
| read | fs.read_text | split into lines and checksum |
| stream-read | zero | open, read_line interleaved with checksum and close |

Both writers hold all generated rows to isolate the write API. Writes
overwrite the same regular file without an explicit sync. Warm reads
follow a full read by the driver. For a colder observation the driver
syncs the file and requests POSIX_FADV_DONTNEED before launching each
child. Eviction is advisory, so device and page caches can still affect
these samples. No global cache settings change.

## Sample at 5da31351

Local ext4, i7-8750H on a shared host, llvmlite 0.45.1. Each column is
a median. The clock intervals exclude some process overhead and their
medians do not necessarily add up to the wall median.

| LLVM | Mode | Cache | CPU ms | Wall ms | Peak KiB | First ms | Second ms |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| 20.1.8 | write | overwrite | 21.36 | 21.55 | 13952 | 15.12 | 0.51 |
| 21.1.8 | write | overwrite | 21.17 | 21.32 | 13944 | 15.03 | 0.51 |
| 20.1.8 | stream-write | overwrite | 22.86 | 22.99 | 10882 | 11.87 | 5.61 |
| 21.1.8 | stream-write | overwrite | 22.53 | 22.66 | 10880 | 11.65 | 5.56 |
| 20.1.8 | read | warm | 24.77 | 24.90 | 10824 | 3.00 | 20.00 |
| 21.1.8 | read | warm | 23.45 | 23.58 | 10866 | 3.01 | 18.73 |
| 20.1.8 | stream-read | warm | 19.62 | 19.76 | 2362 | 0.00 | 18.20 |
| 21.1.8 | stream-read | warm | 18.53 | 18.68 | 2362 | 0.00 | 17.06 |
| 20.1.8 | read | eviction-requested | 27.78 | 30.74 | 10868 | 6.62 | 22.05 |
| 21.1.8 | read | eviction-requested | 25.54 | 28.42 | 10866 | 6.55 | 19.91 |
| 20.1.8 | stream-read | eviction-requested | 23.93 | 24.60 | 2382 | 0.00 | 22.65 |
| 21.1.8 | stream-read | eviction-requested | 21.23 | 21.95 | 2360 | 0.00 | 20.07 |

Separate untimed probes gave matching counts for LLVM 20 and 21.
Allocation calls include malloc, calloc and realloc visible to the glibc
interposer, including startup. The tracer counts process calls including
stdout and loader activity. Each row also had four openat and four close
calls.

| Mode | Allocation calls | read calls | write calls |
| --- | ---: | ---: | ---: |
| write | 300040 | 2 | 2 |
| stream-write | 300041 | 2 | 414 |
| read | 100039 | 4 | 1 |
| stream-read | 200023 | 416 | 1 |

On this dataset warm whole-file reading took about 3 ms. Splitting and
checksumming it took another 19–20 ms. Incremental reading reduced peak
RSS by roughly 78% despite more allocation calls. The incremental writer
spent more time issuing writes but avoided joining the text. These
observations warrant measuring line materialization separately before
changing the runtime. They cannot establish the bottleneck on a network
filesystem. Timings stay outside CI.
