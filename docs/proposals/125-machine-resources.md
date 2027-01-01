---
sep: 125
status: proposed
proposed: 2027-01-01
approved:
implemented:
superseded-by:
categories: [system]
depends-on: [061]
related: [044, 057, 108]
---

# Resources of the Machine

> **Status:** proposed. Tracks [#886](https://git.rdenadai.dev/rdenadai/sigil/issues/886).

## Motivation

A program often needs to know where it runs: how many threads to use, whether there is memory for
the work, what its own process is using, which disks and networks exist. Other languages answer this
with libraries such as psutil. In Sigil a program has to read `/proc` by hand or run another program
and read its text.

## Proposed interfaces

A new module `std.system.info`. Every size is in bytes, every time in seconds and every temperature
in degrees Celsius.

### System, CPU, memory and load

```
record System:
    os: string                  # such as linux
    release: string             # version of the kernel
    arch: string                # such as x86_64
    hostname: string
    uptime: float64

record Cpu:
    name: string
    threads: int64              # logical processors of the machine
    usable_threads: int64       # what this process may use
    features: list[string]      # vector instructions, such as avx2

record CpuUsage:
    total: float64              # 0 to 100, of all processors together
    per_thread: list[float64]

record Memory:
    total: int64
    available: int64
    swap_total: int64
    swap_free: int64
    limit: Option[int64]        # limit of the group of the process, as in a container

record Load:
    one: float64
    five: float64
    fifteen: float64

fn system() -> Result[System, InfoError]
fn cpu() -> Result[Cpu, InfoError]
fn cpu_usage(over: Duration) -> Result[CpuUsage, InfoError]    # waits for `over`
fn memory() -> Result[Memory, InfoError]
fn load() -> Result[Load, InfoError]
```

### Processes

```
enum State:
    Running
    Sleeping
    Stopped
    Zombie
    Other

record Process:
    pid: int64
    parent: int64
    started: float64            # seconds after the start of the machine
    state: State
    name: string
    resident: int64             # memory in use
    cpu_time: float64           # user and system time together
    threads: int64

fn current_process() -> Result[Process, InfoError]
fn process(pid: int64) -> Result[Option[Process], InfoError]
fn processes() -> Result[list[Process], InfoError]
```

### Disks and networks

```
record Disk:
    device: string
    mount: string
    filesystem: string
    read_only: bool

record DiskCounters:            # since the start of the machine
    device: string
    reads: int64
    writes: int64
    read_bytes: int64
    written_bytes: int64

record Interface:
    name: string
    up: bool
    mac: Option[string]
    addresses: list[string]
    mtu: int64
    speed: Option[int64]        # bits per second

record NetworkCounters:         # since the start of the machine
    interface: string
    received_bytes: int64
    sent_bytes: int64
    received_packets: int64
    sent_packets: int64
    errors: int64
    dropped: int64

fn disks() -> Result[list[Disk], InfoError]
fn disk_counters() -> Result[list[DiskCounters], InfoError]
fn interfaces() -> Result[list[Interface], InfoError]
fn network_counters() -> Result[list[NetworkCounters], InfoError]
```

### Sensors

```
record Temperature:
    sensor: string
    celsius: float64
    critical: Option[float64]

record Fan:
    sensor: string
    rpm: int64

record Battery:
    percent: float64
    charging: bool
    remaining: Option[float64]  # seconds

fn temperatures() -> Result[list[Temperature], InfoError]
fn fans() -> Result[list[Fan], InfoError]
fn battery() -> Result[Option[Battery], InfoError]
```

### Errors

An error follows [SEP-061](061-errors-of-the-standard-library.md): a record with a reason and a message.

```
enum InfoReason:
    InvalidArgument
    PermissionDenied
    Unsupported
    Other { errno: int32 }

record InfoError:
    reason: InfoReason
    message: string
```

### Functions

The module exports the records and enums above and these functions. The records have fields only,
with no methods.

| Function | Result | Read from |
|---|---|---|
| `system()` | the operating system and its uptime | `uname`, `/proc/uptime` |
| `cpu()` | the processors | `/proc/cpuinfo`, the affinity of the process |
| `cpu_usage(over)` | the usage during `over` | two readings of `/proc/stat` |
| `memory()` | the memory and the limit of the group | `/proc/meminfo`, `/sys/fs/cgroup` |
| `load()` | the load averages | `/proc/loadavg` |
| `current_process()` | this process | `/proc/self` |
| `process(pid)` | one process, or `None` | `/proc/<pid>` |
| `processes()` | every process, by `pid` | `/proc` |
| `disks()` | the mounted disks | `/proc/self/mounts` |
| `disk_counters()` | reads and writes of each device | `/proc/diskstats` |
| `interfaces()` | the network interfaces | `getifaddrs`, `/sys/class/net` |
| `network_counters()` | traffic of each interface | `/proc/net/dev` |
| `temperatures()` | the temperature sensors | `/sys/class/hwmon` |
| `fans()` | the fans | `/sys/class/hwmon` |
| `battery()` | the battery, or `None` | `/sys/class/power_supply` |

Every function returns a `Result` with `InfoError`.

## Complete examples

```sigil
import std.chrono.time as time
import std.system.info as info

fn report() -> Result[None, info.InfoError]:
    let cpu = try info.cpu()
    let usage = try info.cpu_usage(time.seconds(1.0))
    let memory = try info.memory()
    print(`{cpu.usable_threads} threads at {usage.total} percent, {memory.available} bytes free`)
    let mine = try info.current_process()
    print(`{mine.name} uses {mine.resident} bytes`)
    for disk in try info.disks():
        print(`{disk.mount}: {disk.filesystem}`)
    return Ok(None)
```

A failure case: `info.cpu_usage(time.milliseconds(1.0))` returns `Err` with the reason
`InvalidArgument` and the message `info.cpu_usage: the interval must be at least 100 milliseconds`.

## Semantics

- Each call reads the values of that moment. Nothing is kept between calls.
- `cpu_usage` takes two readings `over` apart, so there is no first value without meaning. `Duration`
  is the one of `std.chrono.time`.
- `available` is the memory that a program can still use, which is more than the free memory.
- `processes` is ordered by `pid`. A process that ends during the read is left out, and `process`
  returns `None` for a `pid` that does not exist.
- The system reuses a `pid`. `pid` together with `started` names one process.
- A process of another user appears with what the system lets the program read.
- No function returns the command line or the environment of a process, which may hold secrets.
- A cumulative counter can go down in rare cases.
- A machine without a kind of device gives an empty list, and `None` for the battery.
- The calls block. They do not change the machine or any process.

## Error handling

`InfoError` says which value could not be read and why. A value that the machine does not have, such
as a limit outside a container, is `None` and not an error. No value is estimated or invented: `remaining` of the battery comes
from the values that the system reports, and is `None` without them.

## Implementation notes

Linux, through `/proc`, `/sys`, the files of the process group and the calls of the C library, with no
new dependency and no other program. The module belongs to the library and the runtime. The compiler
does not change. No existing program changes.

## Performance and memory

The calls about one thing read a few small files. `processes` is proportional to the number of
processes. Measure every function on a machine with a thousand processes, and require no memory kept
after a call.

## Alternatives considered

- Running `ps` or `free` and reading their text. The text changes and the tools may be missing.
- A handle that is refreshed and answers with the difference from the last call, as in the sysinfo
  crate of Rust, or a percentage measured since the last call, as in psutil. The first value means
  nothing and the result depends on earlier calls.
- One record with everything. It reads values that the program does not want.

## Decisions

- The module is `std.system.info`, beside `std.system.process`.
- Only Linux is supported, as the releases.
- There is no percentage of the CPU per process. A program reads `cpu_time` twice.
- No function returns the command line of another process, because it may hold secrets. Tools such
  as `ps` show it.
- `cpu_usage` takes its interval from the caller, and it must be at least 100 milliseconds.

## Validation

Compare each value with the system files in the same run, within a tolerance for the values that
move. Cover a process that ends during the listing, a `pid` that does not exist, a process of another
user, an interval that is too short, a machine without swap, battery or sensors, and a run inside a
container with a memory limit.

## Not included

Open files, sockets and connections of a process. Starting and ending processes, which is
[SEP-044](044-process.md). Disk space, which is [SEP-108](108-filesystem-links-and-space.md). GPUs, which have a proposal of their
own.

## Delivery and references

Related: [SEP-044](044-process.md), [SEP-057](057-program-arguments-and-environment.md) and [SEP-108](108-filesystem-links-and-space.md). Ideas taken from
[psutil](https://psutil.io/api/), the [sysinfo](https://docs.rs/sysinfo/latest/sysinfo/) crate and
[gopsutil](https://github.com/shirou/gopsutil).

## Revision history

### Update — 2027-01-01

- Chosen in review: the module `std.system.info`, Linux only, no percentage per process and no
  command line of other processes. Nothing is implemented, so no caller changes.
- Stated the decisions as text, and added the table of the functions with the source of each value.
  The interfaces and the example were checked with the compiler against empty bodies.
