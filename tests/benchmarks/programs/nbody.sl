# The planets of the N-body problem in arrays of `float64`, one for each coordinate.

import std.system.env as env
import std.numbers.math as math

const BODIES = 5

fn energy(
    x: array[float64, 5], y: array[float64, 5], z: array[float64, 5],
    vx: array[float64, 5], vy: array[float64, 5], vz: array[float64, 5], mass: array[float64, 5]
) -> float64:
    let total: float64 = 0.0
    for i in 0..BODIES:
        let speed = vx.get(i) * vx.get(i) + vy.get(i) * vy.get(i) + vz.get(i) * vz.get(i)
        total += 0.5 * mass.get(i) * speed
        for j in i + 1..BODIES:
            let dx = x.get(i) - x.get(j)
            let dy = y.get(i) - y.get(j)
            let dz = z.get(i) - z.get(j)
            total -= mass.get(i) * mass.get(j) / math.sqrt(dx * dx + dy * dy + dz * dz)
    return total

fn main() -> None:
    let steps = int32(env.args().get(0))
    let x: array[float64, 5] = ![0.0, 4.841431, 8.343366, 12.894369, 15.379697]
    let y: array[float64, 5] = ![0.0, -1.160320, 4.124798, -15.111151, -25.919314]
    let z: array[float64, 5] = ![0.0, -0.103622, -0.403523, -0.223307, 0.179258]
    let vx: array[float64, 5] = ![0.0, 0.606326, -1.010774, 1.082791, 0.979090]
    let vy: array[float64, 5] = ![0.0, 2.811986, 1.825662, 0.868713, 0.594698]
    let vz: array[float64, 5] = ![0.0, -0.025218, 0.008415, -0.010832, -0.034755]
    let mass: array[float64, 5] = ![39.478417, 0.037693, 0.011286, 0.001723, 0.002033]
    for step in 0..steps:
        for i in 0..BODIES:
            for j in i + 1..BODIES:
                let dx = x.get(i) - x.get(j)
                let dy = y.get(i) - y.get(j)
                let dz = z.get(i) - z.get(j)
                let square = dx * dx + dy * dy + dz * dz
                let force = 0.01 / (square * math.sqrt(square))
                vx.set(i, vx.get(i) - dx * mass.get(j) * force)
                vy.set(i, vy.get(i) - dy * mass.get(j) * force)
                vz.set(i, vz.get(i) - dz * mass.get(j) * force)
                vx.set(j, vx.get(j) + dx * mass.get(i) * force)
                vy.set(j, vy.get(j) + dy * mass.get(i) * force)
                vz.set(j, vz.get(j) + dz * mass.get(i) * force)
        for i in 0..BODIES:
            x.set(i, x.get(i) + 0.01 * vx.get(i))
            y.set(i, y.get(i) + 0.01 * vy.get(i))
            z.set(i, z.get(i) + 0.01 * vz.get(i))
    print(energy(x, y, z, vx, vy, vz, mass))
