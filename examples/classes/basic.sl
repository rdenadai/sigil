class Point:
    x: int32 = 0
    y: int32 = 0

    pub fn move(new_x: int32, new_y: int32) -> none:
        self.x = new_x
        self.y = new_y

    pub fn origin() -> Point:
        return Point(0, 0)


fn main() -> none:
    const p: Point = Point(10, 20)
    p.move(15, 25)