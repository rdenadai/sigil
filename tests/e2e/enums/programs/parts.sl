enum Why:
    Missing { name: string }
    Broke { codes: list[int32] }

enum Light:
    Red
    Amber { label: string }
    Green

record Pair:
    left: Light
    right: Option[Light]

class Holder:
    pub light: Light
    pub name: string

    fn new(light: Light, name: string):
        self.light = light
        self.name = name

effect Files:
    fn read(name: string) -> Result[string, Why]:
        ...

fn report(result: Result[string, Why]) -> string:
    return match result:
        Ok(text) => `text {text}`
        Err(Missing { name }) => `no {name}`
        Err(Broke { codes }) => `codes {codes}`

fn state(value: Option[Result[Light, Why]]) -> string:
    return match value:
        None => 'none'
        Ok(Red) => 'red'
        Err(Missing) => 'missing'
        Ok(Amber { label }) if label == 'x' => 'x'
        Ok(Amber { label }) => label
        Err(Broke { codes }) => `{len(codes)}`
        Ok(Green) => 'green'

fn pairs(value: Pair) -> string:
    return match value:
        Pair { left: Red } => 'left red'
        Pair { left: Amber { label }, right: None } => `amber {label} alone`
        Pair { left, right: None } => `{left} alone`
        Pair { left: _, right: light: Light } => `right {light}`

fn both(left: Light, right: Light) -> string:
    return match (left, right):
        (Red, _) => 'first'
        (_, Red) => 'second'
        (Amber { label: a }, Amber { label: b }) => `{a}{b}`
        (Green, Green) => 'go'
        (Amber { label }, Green) => label
        (Green, Amber { label }) => label

fn held(holder: Holder) -> string:
    return match holder:
        Holder { light: Red, name } => `{name} red`
        Holder { light: Green, name } => `{name} green`
        Holder { light: Amber { label } } => label

fn first[T](result: Result[T, Option[Why]], other: T) -> T:
    return match result:
        Ok(value) => value
        Err(None) => other
        Err(_: Why) => other

fn load(name: string) -> None & {Files}:
    match perform Files.read(name):
        Ok(text) => print(`got {text}`)
        Err(Missing { name }) => print(`{name} again: {report(perform Files.read('g'))}`)
        Err(Broke { codes }) => print(codes)
    let shown = match perform Files.read('h'):
        Err(Missing { name }) => name
        Err(Broke) => 'broke'
        Ok(text) => text
    print(shown)

fn main() -> None:
    print(report(Ok('a')))
    print(report(Err(Why.Missing { name: 'b' })))
    print(report(Err(Why.Broke { codes: [1, 2] })))
    let amber = Light.Amber { label: 'soon' }
    print(state(None))
    print(state(Ok(Light.Red)))
    print(state(Ok(amber)))
    print(state(Ok(Light.Amber { label: 'x' })))
    print(state(Ok(Light.Green)))
    print(state(Err(Why.Broke { codes: [7] })))
    print(state(Err(Why.Missing { name: 'c' })))
    print(pairs(Pair { left: Light.Red, right: None }))
    print(pairs(Pair { left: amber, right: None }))
    print(pairs(Pair { left: Light.Green, right: None }))
    print(pairs(Pair { left: amber, right: Light.Red }))
    print(both(Light.Green, Light.Red))
    print(both(amber, amber))
    print(both(amber, Light.Green))
    print(both(Light.Green, Light.Green))
    print(held(Holder(Light.Green, 'main')))
    print(held(Holder(amber, 'side')))
    let good: Result[list[int32], Option[Why]] = Ok([1])
    let bad: Result[string, Option[Why]] = Err(None)
    print(first(good, [2]))
    print(first(bad, 'other'))
    handle load('f'):
        effect Files.read(name):
            return resume(name == 'f' ? Err(Why.Missing { name: `{name}{name}` }) : Ok(`{name}.`))
