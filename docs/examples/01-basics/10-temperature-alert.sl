# Stage 1: Check one temperature reading against an alert limit.

fn report_alert(temperature: int32, limit: int32) -> None:
    if temperature > limit:
        print(`Alert: {temperature} C exceeds {limit} C`)
    return None

fn main() -> None:
    const limit: int32 = 28
    report_alert(28, limit)
    report_alert(29, limit)
