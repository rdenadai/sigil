module std.collections.cache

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
            value: V => self.used(key, value)

    # The compiler calls it for `get(key, fallback)`.
    fn get_or(self, key: K, fallback: V) -> V:
        return key in self.entries ? self.used(key, self.entries.get(key, fallback)) : fallback

    pub fn set(self, key: K, value: V) -> None:
        self.used(key, value)
        if self.entries.len() > self.limit:
            self.drop_first()

    pub fn remove(self, key: K) -> Option[V]:
        return self.entries.remove(key)

    pub fn clear(self) -> None:
        self.entries.clear()

    pub fn equals(self, other: LruCache[K, V]) -> bool:
        return self.entries == other.entries

    pub fn to_map(self) -> map[K, V]:
        let values = self.entries.values()
        let entries: map[K, V] = {}
        for index, key in self.entries.keys():
            entries.set(key, values.get(index))
        return entries

    # From the one that was not used for longest to the last one used
    pub fn iter(self) -> Iterator[Entry[K, V]]:
        for entry in iter(self.entries):
            yield entry

    fn used(self, key: K, value: V) -> V:
        self.entries.remove(key)
        self.entries.set(key, value)
        return value

    fn drop_first(self) -> Result[None, PipelineError]:
        for entry in iter(self.entries):
            self.entries.remove(entry.key)
            break
        return Ok(None)
