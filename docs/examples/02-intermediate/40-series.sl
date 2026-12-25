# std.numbers.series: values between measurements, the area below them, and a smoother line.
import std.numbers.series as series
from std.numbers.series import Outside, Overlap

fn main() -> None:
    # What a solar panel gave at three times of the day
    let hours = [8.0, 12.0, 18.0]
    let watts = [100.0, 500.0, 200.0]
    print(series.interpolate(hours, watts, 9.0))
    print(series.interpolate(hours, watts, [10.0, 15.0]))
    # Beside the first and the last point there is no line. The nearest point can stand in.
    print(series.interpolate(hours, watts, 20.0, outside=Outside.Nearest))
    print(`{series.integrate(watts, hours)} watt hours`)

    # One value a minute: no list of times is needed.
    let litres = [2.0, 4.0, 3.0]
    print(series.integrate(litres, step=60.0))

    # What each day added to a meter
    let meter = [120.0, 123.0, 131.0, 132.0]
    print(series.differences(meter))

    # A line without the noise
    let noisy = [1.0, 9.0, 2.0, 8.0, 3.0]
    print(series.moving_average(noisy, 2))
    print(series.convolve(noisy, [0.25, 0.5, 0.25], overlap=Overlap.Same))

    # Where the beat is in the sound: `Valid` compares it with each place where it fits.
    let sound = m![0, 0, 1, 3, 1, 0]
    print(series.correlate(sound, [1, 3, 1], Overlap.Valid).argmax())
