# Regions and defer

fn process(path: string) -> string:
    region scratch:
        # `defer` runs cleanup on scope exit.
        defer log('releasing scratch')
        # `errdefer` runs only on failure paths.
        errdefer log('processing failed: {path}')
        let buffer: string = load(path)
        return transform(buffer)

fn transform(buffer: string) -> string:
    return buffer

fn load(path: string) -> string:
    return path

fn log(message: string) -> none:
    return

fn main() -> none:
    let out: string = process('input.txt')
    print(out)
