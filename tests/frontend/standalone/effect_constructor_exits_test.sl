effect Stop:
    fn early() -> bool:
        ...

class Message:
    pub value: string = ''
    fn new(label: string) -> None & {Stop}:
        self.value := `start {label}`
        if perform Stop.early():
            return
        self.value := `{self.value} end`

fn message() -> string & {Stop}:
    let record_value = Message('x')
    return record_value.value

test 'an early constructor return completes only its own resumption':
    let found: string = handle message():
        effect Stop.early():
            let a: string = resume true
            let b: string = resume false
            abort `{a}, {b}`
    assert_eq(found, 'start x, start x end')

effect Request:
    fn get(n: int32) -> int32:
        ...

class Session:
    pub fn read(self, value: int32 = perform Request.get(1), next: int32 = perform Request.get(value)) -> int32:
        return next

fn from_value(s: Option[Session]) -> int32 & {Request}:
    return s?.read() ?? 0

test 'the second optional default sees the answer of its own branch':
    let result: int32 = handle from_value(Session()):
        effect Request.get(n):
            if n == 1:
                let first = resume 2
                let second = resume 3
                return first + second
            return resume n + 10
    assert_eq(result, 25)
