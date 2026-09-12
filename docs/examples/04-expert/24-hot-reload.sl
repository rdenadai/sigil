# Hot reload

# `live` variables survive function reloads.
live var cache: map[string, int32] = {}

# `reloadable` functions can be replaced without restarting the process.
reloadable fn lookup(key: string) -> int32:
    return cache.get(key).unwrap_or(0) + 1

fn main() -> none:
    let count: int32 = lookup('users')
    print(count)
