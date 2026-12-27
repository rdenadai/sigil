from analyzer_symbols import Signature

export fn callable_effects(kind: string) -> list[string]:
    let bracket = kind.find('[') ?? kind.len()
    let family = kind.slice(0, bracket)
    let suffix = family.find('!')
    return suffix is int64 ? family.slice(suffix + 1, bracket).split('|') : []

export fn callable_effect_family(family: string, required: list[string]) -> string:
    if required.len() == 0:
        return family
    let ordered = required.clone()
    ordered.sort()
    return `{family}!{'|'.join(ordered)}`

export class EffectOperations:
    pub name: string
    pub canonical: string
    pub operations: map[string, Signature] = {}

    fn new(name: string, canonical: string):
        self.name = name
        self.canonical = canonical

export class HandlerCoverage:
    pub operations: map[string, set[string]] = {}

    pub fn add(self, effect_name: string, operation: string) -> bool:
        let previous = self.operations.get(effect_name)
        let names: set[string] = {}
        if previous is not None:
            for name in previous ?? {}:
                names.add(name)
        if names.contains(operation):
            return false
        names.add(operation)
        self.operations.set(effect_name, names)
        return true
