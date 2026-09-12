# Variables and constants

fn main() -> none:
    # `let` introduces a mutable binding; `const` introduces a fixed one.
    let counter: int32 = 0
    const limit: int32 = 100

    # `:=` reassigns a mutable binding.
    counter := counter + 1

    # The right-hand side can be another binding.
    let next: int32 = counter
    print(next)
    print(limit)
