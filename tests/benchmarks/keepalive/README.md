# Keep-alive server workload

An opt-in load test of `std.network.http` on keep-alive connections. It compares Sigil with Sigil: two commits, or two
sets of flags. No CI job fails because of a time. Linux only, since it reads `/proc`.

```sh
uv run python tests/benchmarks/keepalive/measure.py --flag=--optimize --output new.json
uv run python tests/benchmarks/keepalive/measure.py json --flag=--optimize --old-compiler ../main --pairs 10
uv run python tests/benchmarks/keepalive/measure.py --flag=--optimize --old-flags ""
```

## Servers

`server.sl` has one server for each mode, so that their costs stay apart. A run compiles it with `router.sl` of
[`34-web-service`](../../../docs/examples/04-expert/34-web-service/router.sl), the router of the example web service.

| Mode | What it adds | Cycle of requests |
|---|---|---|
| `http` | nothing: a handler that compares the path | 8 `GET /plain` (14 bytes), 1 `GET /large` (16 KiB), 1 `POST /echo` (511 bytes) |
| `routing` | the router: routes with `:name` parts, a time limit of 30 seconds, and a log line that the level drops | 4 `GET /health`, 3 `GET /users/42`, 2 `GET /users/7/posts/9`, 1 `GET /nowhere` (404) |
| `json` | `http.json` and `request.json_as`, without the router | 6 `GET /users/1` (1 record), 2 `GET /users` (50 records), 2 `POST /users` (201) |

## Client

`load.py` uses only the standard library. Each connection has one request on the way, a closed loop, and the requests
of all connections are taken in turns from the cycle. It checks the status line, `content-type`, `content-length`, the
form of `date`, that nothing closes the connection, and every byte of the body. A wrong or missing answer is an error:
the client opens a new connection, goes on, and the run ends with a failure status.

The server listens on a free port of 127.0.0.1. When the machine has enough CPUs, the server has one of its own and the
client has the others, without the sibling thread of that core. `--no-pin` turns this off.

## A sample

Each sample starts a new server, opens `--connections` (16), sends `--warmup` (2000) requests that are not counted, and
then `--requests` (20000). Each round takes a sample of each mode and side in a random order, and the two sides of a
pair follow each other. There are `--pairs` (10) rounds.

| Number | Meaning |
|---|---|
| `errors` | failed requests / sent ones |
| `server CPU us/request` | CPU time of all threads of the server, from `schedstat`, per successful request |
| `wall us/request`, `req/s` | time of the run per successful request, and its inverse |
| `p50`, `p95`, `p99` | nearest-rank percentiles, from the send of a request to the last byte of its answer |
| `RSS`, `peak RSS` | `VmRSS` and `VmHWM` of the server after the run |
| `server_busy`, `client_busy` | CPU time / run time of each process |

With two sides, `new / old` is the median of the ratios of the pairs, with the rule of [`run.py`](../README.md): less
is better in every column, and it says `noise` unless nine of ten pairs agree on a difference of at least 3%.

The client is Python. When `client_busy` is near 100%, it is the limit: then throughput and latency say little, while
the server CPU per request stays usable. A server that waits for requests also wakes more often, and that costs CPU,
so compare the two sides of one run only.

The JSON file has every sample, the commit, the compiler flags, the flags of the C runtime, the tools, the load, the
connections, requests and warm-up, the CPUs of each process and the mix.

`tests/e2e/test_keepalive_benchmark.py` runs all modes with a few requests and checks every answer, without a time
limit on the numbers.

## First run

`764636832`, `--optimize`, llvmlite 0.45.1 with `opt` and `llc` 21.1.8, i7-8750H, 10 samples of each mode, 16
connections, 20,000 requests, server on CPU 11. No request failed. Other programs ran, at a load of 17 to 24: the CPU
time of one mode went from about 110 to 390 us per request between samples. These are a first look at the output, not
a baseline. Compare only the two sides of one paired run, and on a quiet machine.

| Mode | server CPU us/request | p50 ms | p95 ms | p99 ms | req/s | RSS MiB |
|---|---:|---:|---:|---:|---:|---:|
| `http` | 211 | 3.12 | 7.67 | 10.5 | 4167 | 4.1 |
| `routing` | 110 | 1.86 | 4.58 | 6.15 | 7935 | 4.0 |
| `json` | 326 | 4.83 | 8.31 | 9.97 | 3869 | 4.1 |

The modes have different mixes, so their rows are not a cost of the router or of JSON over `http` alone.
