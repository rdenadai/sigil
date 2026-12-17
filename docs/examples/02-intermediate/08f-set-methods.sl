# Methods that change a set. The results report whether the set changed.

fn main() -> None:
    let tags: set[string] = {'sigil', 'parser'}

    print(tags.add('runtime'))
    print(tags.add('sigil'))
    print(tags.remove('parser'))
    print(tags.remove('missing'))
    print(tags)

    tags.clear()
    print(tags.len())
