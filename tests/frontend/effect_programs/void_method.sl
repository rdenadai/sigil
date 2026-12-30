effect Choice:
    fn pick() -> int32:
        ...

class Sink:
    value: int32 = 0

    fn append(self, amount: int32) -> None & {Choice}:
        self.value := self.value + amount

fn choose(sink: Sink) -> int32 & {Choice}:
    let chosen: int32 = perform Choice.pick()
    sink.append(chosen)
    return chosen

fn main() -> None:
    let sink: Sink = Sink()
    let result: int32 = handle choose(sink):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(sink.value)
