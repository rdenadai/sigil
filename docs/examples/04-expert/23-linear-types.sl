# Linear and affine types

record File:
    name: string

fn consume(file: File) -> None:
    print(file.name)

fn main() -> None:
    linear let file: File = File { name: 'data.txt' }
    consume(file)
    # `file` cannot be used again after `consume`.
    print(file.name)  # Error
