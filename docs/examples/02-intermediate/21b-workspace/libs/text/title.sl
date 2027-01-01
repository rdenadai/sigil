export fn framed(title: string) -> string:
    return `== {title} ==`

test 'a title is framed':
    assert framed('a') == '== a =='
