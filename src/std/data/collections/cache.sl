module std.data.collections.cache

# The map keeps its entries in the order in which they came. A use puts an entry at the end, so the first one is the
# one that was not used for longest.
@derive(Cloneable)
export class LruCache[K, V]:
    limit: int64
    entries: map[K, V] = {}

    fn new(limit: int64 = 1000):
        requires limit > 0
        self.limit = limit

    pub static fn default() -> LruCache[K, V]:
        return LruCache[K, V]()

    pub fn len(self) -> int64:
        return self.entries.len()

    # Not a use of the entry
    pub fn contains(self, key: K) -> bool:
        return key in self.entries

    pub fn get(self, key: K) -> Option[V]:
        return match self.entries.remove(key):
            None => None
            value: V => self.put_last(key, value)

    # The compiler calls it for `get(key, fallback)`.
    fn get_or(self, key: K, fallback: V) -> V:
        return match self.entries.remove(key):
            None => fallback
            value: V => self.put_last(key, value)

    pub fn set(self, key: K, value: V) -> None:
        self.used(key, value)
        if self.entries.len() > self.limit:
            let _ = self.drop_first()

    pub fn remove(self, key: K) -> Option[V]:
        return self.entries.remove(key)

    pub fn clear(self) -> None:
        self.entries.clear()

    pub fn equals(self, other: LruCache[K, V]) -> bool:
        return self.entries == other.entries

    pub fn to_map(self) -> map[K, V]:
        let entries: map[K, V] = {}
        for key, value in self.entries:
            entries.set(key, value)
        return entries

    # The text of the entries, from the one that was not used for longest. Not a use of an entry.
    pub fn to_string(self) -> string:
        return `{self.entries}`

    # From the one that was not used for longest to the last one used
    pub fn iter(self) -> Iterator[Entry[K, V]]:
        for entry in iter(self.entries):
            yield entry

    fn used(self, key: K, value: V) -> V:
        self.entries.remove(key)
        return self.put_last(key, value)

    # The key is not in the map: put it at the end, after the entries used before it.
    fn put_last(self, key: K, value: V) -> V:
        self.entries.set(key, value)
        return value

    fn drop_first(self) -> Result[None, PipelineError]:
        for key, _ in self.entries:
            self.entries.remove(key)
            break
        return Ok(None)
