# Implicit self, positional super, and `Self` return type

# Base class with a constructor. The field `count` must have a parameter of
# the same name in `new`.
class Animal:
    count: int32

    fn new(count: int32):
        self.count = count

    # Method with no parameter list: the compiler injects `self`.
    fn size() -> int32:
        return self.count

# Single inheritance: positional `super(args)` is allowed because there is
# only one parent. The parent constructor parameter `count` is filled in.
class Herd(Animal):
    extras: int32

    fn new(count: int32, extras: int32):
        super(count)  # positional -> Animal.new(count)
        self.extras = extras

    # `override` is required when a method redeclares an inherited name.
    # `self` is supplied by the compiler; no explicit parameter list needed.
    override fn size() -> int32:
        return self.count + self.extras

# A class that adds nothing has the constructor and the methods of its base.
class Flock(Animal):
    pass

fn main() -> int32:
    let h: Herd = Herd(3, 5)
    return h.size() + Flock(2).size()
