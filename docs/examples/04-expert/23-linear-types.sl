# Linear and affine types

# `linear` values must be consumed exactly once.
linear File:
    name: string

# `affine` values may be consumed at most once.
affine Resource:
    handle: int32

fn consume(file: linear File) -> none:
    print(file.name)

fn main() -> none:
    let f: linear File = File { name: 'data.txt' }
    consume(f)
    # `f` cannot be used again after `consume`.
