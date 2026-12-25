module std.language.weak

# Refers to an object and does not keep it alive. A Weak never changes, so its copies are the same object.
export class Weak[T]:
    cell: Option[Cell] = None

    fn new(target: Option[T] = None):
        self.cell := match target:
            found: T => cell_of(found)
            None => None

    pub fn get(self) -> Option[T]:
        return match self.cell:
            cell: Cell => object_of[T](cell)
            None => None

    pub fn equals(self, other: Weak[T]) -> bool:
        return self.hash() == other.hash()

    # The number of the object, and 0 for no object
    pub fn hash(self) -> int64:
        return match self.cell:
            cell: Cell => identity_of(cell)
            None => 0
