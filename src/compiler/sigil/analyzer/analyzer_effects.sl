from analyzer_symbols import Signature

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
