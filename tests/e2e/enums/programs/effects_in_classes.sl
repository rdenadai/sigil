enum Tree[T]:
    Leaf
    Node { left: Tree[T], value: T, right: Tree[T] }

enum Cmd:
    Say { text: string }
    Move { by: int32, tags: list[string] }
    Quit

effect Log:
    fn note(c: Cmd) -> None:
        ...
effect Pick:
    fn pick(options: list[Cmd]) -> Cmd:
        ...

fn walk[T](tree: Tree[T]) -> Iterator[T]:
    match tree:
        Leaf => None
        Node { left, value, right } => None
    yield from inorder(tree)

fn inorder[T](tree: Tree[T]) -> list[T]:
    return match tree:
        Leaf => []
        Node { left, value, right } => [...inorder(left), value, ...inorder(right)]

fn run(c: Cmd) -> Cmd & {Log, Pick}:
    perform Log.note(c)
    let next: Cmd = perform Pick.pick([c, Cmd.Quit])
    perform Log.note(next)
    let r = Cmd.Move { by: 1, tags: [text(next), text(perform Pick.pick([Cmd.Quit]))] }
    try:
        perform Log.note(r)
    finally:
        print('cleanup')
    return r

fn text(c: Cmd) -> string:
    return match c:
        Say { text } => text
        Move { by, tags } => `{by}{tags}`
        Quit => 'quit'

class Actor:
    last: Cmd = Cmd.Quit
    log: list[Cmd] = []

    pub fn act(self, c: Cmd = Cmd.Say { text: `def{1}` }) -> Cmd & {Pick}:
        self.last := perform Pick.pick([self.last, c])
        self.log.append(self.last)
        return self.last

    pub fn show(self) -> string:
        return `{self.last} {self.log}`

async fn echo(c: Cmd, n: int32) -> Cmd:
    if n == 0:
        return c
    let r = await echo(c, n - 1)
    return Cmd.Say { text: `{text(r)}.` }

async fn main() -> Result[None, PipelineError]:
    let t = Tree.Node { left: Tree.Node { left: Tree.Leaf, value: `a{1}`, right: Tree.Leaf }, value: 'b', right: Tree.Leaf }
    for v in walk(t):
        print(v)
    let r: list[Cmd] = handle collect():
        effect Log.note(c):
            print(c)
            return resume None
        effect Pick.pick(options):
            let a: list[Cmd] = resume options.get(0)
            let b: list[Cmd] = resume Cmd.Say { text: `alt{2}` }
            return [...a, ...b]
    print(r)
    let actor = Actor()
    let s: string = handle play(actor):
        effect Pick.pick(options) => resume options.get(1)
    print(s)
    let x = spawn(echo(Cmd.Say { text: `e{1}` }, 3))
    let y = spawn(echo(Cmd.Quit, 0))
    let dead = spawn(echo(Cmd.Say { text: `dead{1}` }, 3))
    cancel(dead)
    print(await y)
    print(await x)
    return Ok(None)

fn collect() -> list[Cmd] & {Log, Pick}:
    return [run(Cmd.Say { text: `go{1}` })]

fn play(actor: Actor) -> string & {Pick}:
    actor.act()
    actor.act(Cmd.Move { by: 2, tags: [`m{1}`] })
    return actor.show()
