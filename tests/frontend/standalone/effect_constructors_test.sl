effect Configure:
    fn number() -> int32:
        ...

class Base:
    label: string = ''
    value: int32 = 0

    fn new(label: string, value: int32 = int32(len(label)) + perform Configure.number()):
        self.label := label
        self.value := value

class Child(Base):
    fn new() & {Configure}:
        super('hello')

class Marker:
    mark: int32 = 0

    fn new():
        self.mark := 5

class Pending:
    answer: int32 = 0

    fn new() & {Configure}:
        self.answer := perform Configure.number()

class Combined(Marker, Pending):
    fn new() & {Configure}:
        super()

test 'a parent default keeps earlier arguments across copies':
    let child = handle Child():
        effect Configure.number():
            let a = resume 10
            let b = resume 20
            assert_eq(a.value, 25)
            return b
    assert_eq(child.label, 'hello')
    assert_eq(child.value, 25)

test 'cooperative parent calls share the concrete child':
    let both = handle Combined():
        effect Configure.number():
            let a = resume 2
            let b = resume 4
            assert_eq(a.answer, 4)
            return b
    assert_eq(both.mark, 5)
    assert_eq(both.answer, 4)
