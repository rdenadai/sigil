export fn framed(title: string) -> string:
    return `== {title} ==`

test 'a title is framed':
    assert_eq(framed('a'), '== a ==')
