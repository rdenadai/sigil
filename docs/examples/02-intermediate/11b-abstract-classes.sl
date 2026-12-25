# Abstract classes

# An abstract class defines a contract; concrete subclasses fill it in.
abstract class Shape:
    fn area(self) -> int32:
        pass

    fn describe(self) -> string:
        return 'shape'


class Circle(Shape):
    radius: int32

    fn new(radius: int32) -> Circle:
        self.radius = radius
        return self

    override fn area(self) -> int32:
        return self.radius + 2


class Triangle(Shape):
    base: int32
    height: int32

    fn new(base: int32, height: int32) -> Triangle:
        self.base = base
        self.height = height
        return self

    override fn area(self) -> int32:
        return self.base + self.height


# A class that adds nothing has `pass` as its body.
class Dot(Triangle):
    pass


fn area_of(shape: Shape) -> int32:
    return shape.area()


fn main() -> int32:
    let circle: Circle = Circle(40)
    let triangle: Triangle = Triangle(1, 1)
    return area_of(circle) + area_of(triangle) + area_of(Dot(0, 0))
