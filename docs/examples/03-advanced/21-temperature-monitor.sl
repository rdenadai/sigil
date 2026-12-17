# Stage 3: Validate readings and identify the sensors that need attention.

record Reading:
    sensor: string
    temperature: int32

fn validate(reading: Reading) -> Result[Reading, string]:
    if reading.temperature < -40 or reading.temperature > 85:
        return Err(`Rejected: {reading.sensor} at {reading.temperature} C is out of range`)
    return Ok(reading)

fn report_alert(reading: Reading) -> None:
    if reading.temperature > 28:
        print(`Alert: {reading.sensor} at {reading.temperature} C`)
    return None

fn main() -> None:
    let hall = Reading { sensor: 'hall', temperature: 22 }
    let roof = Reading { sensor: 'roof', temperature: 29 }
    let desk = Reading { sensor: 'desk', temperature: 28 }
    let freezer = Reading { sensor: 'freezer', temperature: 120 }
    let greenhouse = Reading { sensor: 'greenhouse', temperature: 34 }
    let cold_room = Reading { sensor: 'cold-room', temperature: -41 }
    let cold_limit = Reading { sensor: 'cold-limit', temperature: -40 }
    let hot_limit = Reading { sensor: 'hot-limit', temperature: 85 }
    let too_hot = Reading { sensor: 'too-hot', temperature: 86 }
    let readings: list[Reading] = [hall, roof, desk, freezer, greenhouse, cold_room, cold_limit, hot_limit, too_hot]
    for reading in readings:
        match validate(reading):
            Ok(valid) => report_alert(valid)
            Err(reason) => print(reason)
            _ => print('Unexpected validation result')
