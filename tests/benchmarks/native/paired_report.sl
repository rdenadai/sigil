import std.numbers.math as math

record Sample:
    cpu: float64
    wall: float64
    peak: float64

record ReportError:
    message: string

fn number(text: string, line: int64) -> Result[float64, ReportError]:
    let value = match float64.parse(text):
        Ok(parsed) => parsed
        Err(_) => -1.0
    if math.is_finite(value) and value >= 0.0:
        return Ok(value)
    return Err(ReportError { message: `Invalid measurement on line {line}: '{text}'` })

fn verdict(ratios: list[float64]) -> string:
    ratios.sort()
    let middle = ratios.len() // 2
    let ratio = ratios.len() % 2 == 0 ? ratios.get(middle - 1) / 2.0 + ratios.get(middle) / 2.0 : ratios.get(middle)
    let agrees: int64 = 0
    for value in ratios:
        if (value > 1.0) == (ratio > 1.0):
            agrees += 1
    let difference = ratio > 1.0 ? ratio - 1.0 : 1.0 - ratio
    let outcome = (agrees * 10 < ratios.len() * 9 or difference < 0.03 ? 'noise' :
                   ratio > 1.0 ? 'worse' : 'better')
    return `{ratio},{outcome}`

fn add_ratio(ratios: list[float64], before: float64, after: float64) -> None:
    if before > 0.0 and after > 0.0:
        let ratio = after / before
        if math.is_finite(ratio):
            ratios.append(ratio)

fn print_metric(name: string, ratios: list[float64], pairs: int64) -> None:
    let detail = ratios.len() != pairs ? ',unmeasurable' : verdict(ratios)
    print(`{name},{detail}`)

export fn summarize_pairs(text: string) -> Result[None, ReportError]:
    let lines = text.lines()
    if lines.get(0, '') != 'variant,trial,user_s,system_s,wall_s,peak_kib':
        return Err(ReportError { message: 'Expected samples from the paired benchmark runner' })
    let old: map[int64, Sample] = {}
    let new: map[int64, Sample] = {}
    for index in 1..lines.len():
        let row = lines.get(index).split(',')
        let line = index + 1
        let variant = row.get(0, '')
        let trial = match int64.parse(row.get(1, '')):
            Ok(pair) => pair
            Err(_) => 0
        if row.len() != 6 or variant not in ['old', 'new'] or trial < 1:
            return Err(ReportError { message: `Invalid sample on line {line}` })
        let samples = variant == 'old' ? old : new
        if samples.contains(trial):
            return Err(ReportError { message: `Duplicate {variant} trial {trial} on line {line}` })
        let cpu = (try number(row.get(2), line)) + (try number(row.get(3), line))
        let wall = try number(row.get(4), line)
        let peak = try number(row.get(5), line)
        samples.set(trial, Sample { cpu: cpu, wall: wall, peak: peak })
    if old.len() == 0 or old.len() != new.len():
        return Err(ReportError { message: 'The report needs matching non-empty sets of old and new trials' })
    let cpu: list[float64] = []
    let wall: list[float64] = []
    let peak: list[float64] = []
    for trial, before in old:
        let after = new.get(trial)
        if after is not Sample:
            return Err(ReportError { message: `The new sample for trial {trial} is missing` })
        add_ratio(cpu, before.cpu, after.cpu)
        add_ratio(wall, before.wall, after.wall)
        add_ratio(peak, before.peak, after.peak)
    print('metric,new_over_old,verdict')
    print_metric('cpu_s', cpu, old.len())
    print_metric('wall_s', wall, old.len())
    print_metric('peak_kib', peak, old.len())
    return Ok(None)
