fn main():
    let values: any[int32] = any(1, 2)
    fn previous() -> any[int32]:
        return values--
    print(previous())
