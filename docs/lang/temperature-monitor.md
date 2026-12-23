# Build a Temperature Monitor

**Status: implemented.** See the proposals for
[pipes](../proposals/011-pipe.md), [records](../proposals/016-records.md), and
[`Result`](../proposals/018-result-and-try.md).

Start with one reading, then build a monitor that reports hot sensors and
keeps going when a sensor sends bad data. Each stage uses fixed inputs, so you
can run them independently in any order.

[Install Sigil](getting-started.md#install) first, and run the commands from the
root of its repository. The examples do not read files, prompt for input, or need
access to real sensors.

## 1. Check One Reading

First, decide whether one reading crosses the alert limit. Put the check and
message in a function so the caller can pass a reading and choose the limit.

```sigil
fn report_alert(temperature: int32, limit: int32) -> None:
    if temperature > limit:
        print(`Alert: {temperature} C exceeds {limit} C`)
    return None

fn main() -> None:
    const limit: int32 = 28
    report_alert(28, limit)
    report_alert(29, limit)
```

`main` calls `report_alert` once at the limit and once just above it.
The condition `temperature > limit` is false at `28`, so the first call
prints nothing. At `29` the branch runs, and the backtick template inserts
both numbers into the message.

Run [the complete program](../examples/01-basics/10-temperature-alert.sl):

```sh
sigil run docs/examples/01-basics/10-temperature-alert.sl
```

```text
Alert: 29 C exceeds 28 C
```

See [functions](01-basics/07-functions.md),
[control flow](01-basics/06-control-flow.md), and
[interpolation](01-basics/04-strings.md).

## 2. Filter a Series

Now there are four readings and the report needs a list of just the hot ones.
Give the filtering rule a function that takes one reading. `filter` calls that
function for each value it needs to check.

```sigil
fn is_hot(temperature: int32) -> bool:
    return temperature > 28

fn main() -> Result[None, PipelineError]:
    let temperatures: list[int32] = [22, 29, 28, 34]
    let alerts = try temperatures |> filter(is_hot) |> to_list()
    print('Alerts:')
    print(alerts)
    return Ok(None)
```

Read the pipeline left to right: start with `temperatures`, keep the readings
for which `is_hot` is true, then collect them with `to_list()`. `filter` sets up
the rule; `to_list()` drives the work and preserves the order. Both `22` and
`28` are rejected by the predicate, leaving `29` and `34`.

`to_list()` returns a `Result` because pulling from a pipeline can fail. `try`
extracts the finished list on success or returns the `PipelineError` from
`main` before the `print` calls. The fixed list here finishes successfully.

Run [the complete program](../examples/02-intermediate/19-temperature-series.sl):

```sh
sigil run docs/examples/02-intermediate/19-temperature-series.sl
```

```text
Alerts:
[29, 34]
```

See [collections](02-intermediate/01-collections.md),
[pipes](02-intermediate/03-pipes.md), and
[lazy pipelines](04-expert/07-iterators.md).

## 3. Validate Each Sensor Reading

A number alone cannot tell you which sensor triggered the alert. Store the
sensor name and its temperature in a `Reading` record. This example accepts
the inclusive range from `-40` to `85` C. That validity rule comes before the
alert rule: `120` is above 28, but it is invalid data, so it must not trigger
a heat alert.

```sigil
record Reading:
    sensor: string
    temperature: int32

fn validate(reading: Reading) -> Result[Reading, string]:
    if reading.temperature < -40 or reading.temperature > 85:
        return Err(`Rejected: {reading.sensor} at {reading.temperature} C is out of range`)
    return Ok(reading)
```

In `main`, handle each result separately so one bad reading does not end the
report. This excerpt uses `readings` and `report_alert` from the full program:

```sigil
    for reading in readings:
        match validate(reading):
            Ok(valid) => report_alert(valid)
            Err(reason) => print(reason)
```

The `Ok` arm gives `report_alert` a valid `Reading`. That helper keeps the
strict `> 28` rule, so `hall` at 22 and `desk` at 28 stay quiet. The `Err` arm
logs only the rejected reading. The loop then reaches `greenhouse`, so its
alert still appears after the error from `freezer`.

The last four inputs exercise the validity limits. `-41` and `86` are just
outside the accepted range and produce rejections. `-40` is valid and below
the alert threshold, so it prints nothing. `85` is valid and above the
threshold, so it prints an alert.

Run [the complete program](../examples/03-advanced/21-temperature-monitor.sl):

```sh
sigil run docs/examples/03-advanced/21-temperature-monitor.sl
```

```text
Alert: roof at 29 C
Rejected: freezer at 120 C is out of range
Alert: greenhouse at 34 C
Rejected: cold-room at -41 C is out of range
Alert: hot-limit at 85 C
Rejected: too-hot at 86 C is out of range
```

See [records](03-advanced/01-records.md),
[`Result` and `try`](03-advanced/03-result.md), and
[pattern matching](02-intermediate/07-match.md).

[Back to the language guide](README.md)

Designed in: [SEP-011: Pipe Operator](../proposals/011-pipe.md), [SEP-016: Records](../proposals/016-records.md), [SEP-018: Result and Try](../proposals/018-result-and-try.md), [SEP-029: Lazy Pipeline Operations](../proposals/029-lazy-pipeline-operations.md).
