# A local that starts as None holds the Option of the value assigned later (#889).
fn main() -> None:
    let number = None
    number := 4
    print(number)
    let text = None
    text := `text {1}`
    print(text)
