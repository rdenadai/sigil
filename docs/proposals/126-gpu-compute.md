---
sep: 126
status: proposed
proposed: 2027-01-01
approved:
implemented:
superseded-by:
categories: [numerical-computing]
depends-on: [059, 094, 125]
related: [061, 087]
---

# GPU Compute for Matrix Operations

> **Status:** proposed. Tracks [#884](https://git.rdenadai.dev/rdenadai/sigil/issues/884). To be implemented well after v1.0.0.

## Motivation

The matrix and numerical functions of the standard library run on the CPU. Large products and
reductions are much faster on a GPU, which many machines have. A program should be able to use it
without being rewritten: the same `matrix.matmul` call, with a setting that says where it runs.

## Proposed interfaces

No new mathematical function. A project setting chooses the device:

```toml
[compute]
device = "auto"    # "cpu" (default), "gpu" or "auto"
```

The environment variable `SIGIL_COMPUTE` takes the same values and wins over the file. A program
can also choose, with a new module `std.numbers.compute`:

```
enum Device:
    Cpu
    Gpu
    Auto

fn use(device: Device, gpu: int64 = 0) -> Result[None, ComputeError]
fn current() -> Device    # the device in use
```

`use` is optional and applies to the operations that start after it in the whole program. `gpu`
selects one entry of `gpus()`, and is ignored for `cpu`.

| Device | Behavior |
|---|---|
| `cpu` | Every operation runs on the CPU, as today. |
| `gpu` | The operations of the list below run on the GPU. Nothing falls back in silence. |
| `auto` | An operation runs on the GPU when the device supports its element type and it is expected to be faster. Otherwise it runs on the CPU. |

The operations that can run on a GPU are the matrix products, the elementwise arithmetic and math
functions, and the reductions. The guide lists them. Every other operation runs on the CPU.

### Hardware queries

The same module reports the GPUs of the machine. The CPU and the memory of the machine are in
[SEP-125](125-machine-resources.md). The queries do not change the device in use.

```
enum Vendor:
    Nvidia
    Amd
    Intel
    Other

enum Kind:
    Discrete
    Integrated
    Software

record Gpu:
    index: int64
    name: string
    vendor: Vendor
    kind: Kind
    memory: int64              # bytes of memory of the device
    float64: bool
    driver: string             # version of the installed driver
    vulkan: Option[string]     # version of the Vulkan API of the device
    cuda: Option[string]       # highest CUDA version that the NVIDIA driver accepts

fn gpus() -> Result[list[Gpu], ComputeError]

enum ComputeReason:
    Unavailable
    InvalidArgument
    Unsupported
    Memory
    Other { code: int32 }

record ComputeError:
    reason: ComputeReason
    message: string
```

The error follows [SEP-061](061-errors-of-the-standard-library.md).

- `gpus` returns an empty list on a machine with no GPU and on a machine with no Vulkan or CUDA
  library. It returns `Err` when a library is there and the query fails.
- A value that the machine does not report is `None`. No version is guessed.
- The list has a stable order for the same machine and drivers.

## Complete examples

The matrix code is the same on every device. Only the choice of the device is new.

```sigil
import std.numbers.matrix as matrix
import std.numbers.compute as compute

fn run(a: Matrix[float32], b: Matrix[float32]) -> Result[None, Error]:
    for gpu in try compute.gpus():
        print(`{gpu.index}: {gpu.name}, {gpu.memory} bytes`)
    try compute.use(compute.Device.Gpu)    # Err when there is no usable GPU
    let c = try matrix.matmul(a, b)
    print(c)
    return Ok(None)
```

A failure case: on a machine without a GPU, `compute.use(compute.Device.Gpu)` returns `Err` with the
reason `Unavailable` and the message `compute.use: no usable GPU`.

## Semantics

- A matrix that does not fit in the memory of the device runs on the CPU under `auto` and is a
  failure of the device under `gpu`.
- Values and value semantics do not change. The runtime may keep the copy of a matrix in the memory
  of the device between operations, and copies it back when the program reads it. A change of the
  matrix discards the copy of the device. The device memory is released with the matrix.
- The element type never changes because of the device. A `float64` matrix is never computed as
  `float32`.
- Support of `float64` on a GPU is optional and often slow. `auto` uses the CPU when it would not
  help. `float32` is the usual case on a GPU.
- Integer results are the same on both devices. Floating point results may differ in the last
  digits, because the order of the sums differs.
- `SIGIL_COMPUTE_TRACE=1` writes on standard error where each listed operation ran.

## Error handling

`compute.use` returns `Err` with a reason when no usable device exists. With `gpu` from the file or
the environment, the program stops at its start with that reason. A listed operation that the device
cannot run under `gpu`, or a device failure during an operation, reports what failed and why and
stops, because most of these functions cannot return a `Result`. `auto` does not stop for a missing
capability.

## Implementation notes

- The backend is Vulkan compute, which covers NVIDIA, AMD and Intel. The runtime keeps an internal
  interface for the backend, which is not part of the language.
- The kernels of these operations ship already compiled with the toolchain. The compiler does
  not generate GPU code in this proposal.
- The Vulkan library is loaded when the program runs, by the first query or the first use of a GPU,
  and never at build time. The same executable runs with and without a GPU, and a change of the
  setting needs no new build. A missing library is reported as a missing GPU. This is an optional
  library of the run, beside the link dependencies of [SEP-094](094-native-dependencies.md).
- The hardware queries ask the libraries of the machine, Vulkan and the NVIDIA libraries, and load
  them when the program runs. A program that only asks builds and runs on a machine that has none of
  them. Tools such as `nvidia-smi` are not run: their text changes and they may not be in the path.
- Tests run on the CPU everywhere, and on a software Vulkan device in CI when one is available.

## Performance and memory

Measurements start with the GPUs of the maintainers, an NVIDIA GTX 1060 Mobile and an Intel UHD
630. Other vendors are measured later, and the guide says which were tested.
Measure each operation by element type and size on the CPU and on the GPU, including the copies, on
at least one machine of each vendor that is available. The sizes where `auto` changes device come
from these measurements. Acceptance: `auto` is never slower than `cpu` by more than 10 percent in the
measured cases, and large `float32` products are faster than on the CPU.

## Alternatives considered

- A separate API with explicit upload and download. It gives control over the copies, and doubles the
  functions and makes programs choose a device in their code.
- Moving to the GPU with no setting. A program would change its rounding and its requirements without
  being asked.
- CUDA first. It is often faster on NVIDIA and serves no other vendor.

## Decisions

- The existing matrix functions run on both devices, chosen by a setting. There is no second set of
  functions, which gives less control over the copies.
- The backend is Vulkan, for NVIDIA, AMD and Intel.
- The default device is `cpu`: not every machine has a GPU, and no program changes by being built
  again.
- `compute.use` chooses a device in the code, so that a program can handle a missing GPU, and
  `compute.current` reports the device in use.
- Under `gpu` a missing GPU stops the program with the reason. Only `auto` uses the CPU.
- The operations block in async code, as on the CPU. There are no async forms.
- Measurements and tests use the machines of the maintainers and a software device in CI.

## Validation

Check the queries on a machine with no GPU library, with a software device and with real devices.
Compare each operation on both devices against the CPU result, exactly for integers and within a
stated tolerance for floating point. Cover empty and one element matrices, shape errors, every element
type, a missing device, a device without `float64`, a failure of device memory, writes after an
operation, and the release of device memory.

## Not included

User functions that run on a GPU, which need a code generator and a proposal of their own. Backends
other than Vulkan. Training libraries,
several GPUs at once, and Apple Metal.

## Delivery and references

Related: [SEP-059](059-numeric-matrices.md), [SEP-061](061-errors-of-the-standard-library.md), [SEP-087](087-statistics.md) and
[SEP-094](094-native-dependencies.md).

## Revision history

### Update — 2027-01-01

- Written as SEP-125 and renumbered to SEP-126 before the merge, because SEP-125 is now the resources
  of the machine, which also holds the query of the CPU. Added the query of the GPUs, made the GPU
  library load at run time, and described the whole feature without steps. Nothing is implemented, so
  no caller changes.
- Chosen in review: `compute.current()`, added to the module, and operations that block in async
  code. Nothing is implemented, so no caller changes.
- Stated the decisions as text. The interfaces and the example were checked with the compiler
  against empty bodies.
