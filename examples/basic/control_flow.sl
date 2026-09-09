fn main() -> none:
    let x: int32 = 3
    # A loop condition is checked before each iteration.
    loop x > 0:
        if x == 2:
            x -= 1
            # Continue skips the rest of the current iteration.
            continue
        if x == 1:
            # Break exits the nearest loop.
            break
        x -= 1
