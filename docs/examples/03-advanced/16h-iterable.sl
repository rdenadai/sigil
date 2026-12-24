# A class works in `for`, in pipelines, in `[...values]`, in `reversed`, and in `in` through one method each.

class Playlist:
    songs: list[string]

    pub fn new(songs: list[string]):
        self.songs = songs

    # `for`, `iter`, every pipeline stage, and `...` pull from this iterator.
    pub fn iter(self) -> Iterator[string]:
        yield from self.songs

    pub fn reversed(self) -> Iterator[string]:
        return reversed(self.songs)

    pub fn contains(self, value: string) -> bool:
        return value in self.songs

    pub fn len(self) -> int64:
        return self.songs.len()

# The bound gives `E`: the call does not name it. A list, a set, an array, and a string fit too.
fn first[E, T: Iterable[E]](values: T, missing: E) -> Result[E, PipelineError]:
    for value in values:
        return Ok(value)
    return Ok(missing)

# `Collection` joins `Sized`, `Iterable`, and `Container`.
fn describe[T: Collection[string]](values: T, wanted: string) -> string:
    let found = wanted in values ? 'with' : 'without'
    return `{len(values)} songs, {found} {wanted}`

fn main() -> Result[None, PipelineError]:
    let playlist = Playlist(['Aurora', 'Brisa', 'Chuva'])

    # The loop can fail, because the list can change while it runs. So the function returns a Result.
    for index, song in playlist:
        print(`{index} {song}`)

    print(try (playlist |> filter(lambda song => song != 'Brisa') |> to_list()))
    print(['Intro', ...playlist, 'Fim'])
    print([...reversed(playlist)])

    print('Brisa' in playlist)
    print('Dia' not in playlist)

    print(describe(playlist, 'Chuva'))
    print(describe(['Aurora'], 'Chuva'))

    print(try first(playlist, 'nothing'))
    print(try first({7, 8}, 0))

    # Every type with an order of positions can be read from its end.
    print([...reversed('abc')])
    print([...reversed(range(0, 10, 3))])
    return Ok(None)
