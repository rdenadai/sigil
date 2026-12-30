effect LabelSource:
    fn read() -> string:
        ...
effect Configure:
    fn number() -> int32:
        ...

class Label:
    text: string = perform LabelSource.read()

    fn new():
        print(self.text)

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

test 'a suspended field default initializes the same object on each resume':
    let label = handle Label():
        effect LabelSource.read():
            let a = resume 'old'
            let b = resume 'new'
            assert_eq(a.text, 'new')
            return b
    assert_eq(label.text, 'new')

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

effect Guard:
    fn start() -> int32:
        ...
    fn text() -> string:
        ...

fn begin() -> int32 & {Guard}:
    return perform Guard.start()

fn checked(flags: list[bool]) -> int32 & {Guard}:
    return handle begin():
        effect Guard.start():
            for flag in flags:
                if flag:
                    let value = perform Guard.text()
                    print(value)
                    resume 1
                if flag:
                    let value = perform Guard.text()
                    print(value)
                    resume 2
                if flag:
                    break
                print('skip')
            return 9

test 'branch locals and the cursor stay independent across repeated answers':
    let calls: int32 = 0
    let flags: list[bool] = [false, true, true]
    let result = handle checked(flags):
        effect Guard.start() => resume 0
        effect Guard.text():
            calls += 1
            resume 'a'
            return resume 'b'
    assert_eq(result, 9)
    assert_eq(calls, 3)
