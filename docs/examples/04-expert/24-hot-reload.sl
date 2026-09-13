# Hot reload

# `live` variables survive function reloads.
live const cache: map[string, int32] = {}

# `reloadable` functions can be replaced without restarting the process.
reloadable fn lookup(key: string) -> int32:
    let next: int32 = cache.get(key, 0) + 1
    cache.set(key, next)
    return next

fn main() -> None:
    let count: int32 = lookup('users')
    print(count)
    print(lookup('users'))  # 2: live state survived the first call
