# An undo history: every edit makes a new version of the text, and no version is ever copied or changed.
from std.collections import PersistentMap, PersistentSet, PersistentVector

class Editor:
    lines: PersistentVector[string]
    history: PersistentVector[PersistentVector[string]]

    fn new(lines: PersistentVector[string], history: PersistentVector[PersistentVector[string]]):
        self.lines = lines
        self.history = history

    fn change(self, lines: PersistentVector[string]) -> None:
        self.history := self.history.append(self.lines)
        self.lines := lines

    fn undo(self) -> None:
        self.lines := self.history.last() ?? self.lines
        self.history := self.history.pop()

    fn show(self, title: string) -> None:
        print(`{title}: {', '.join(self.lines.to_list())}`)

# The state of a shop. A sale makes a new state, which shares with the old one everything that did not change.
record Shop:
    stock: PersistentMap[string, int32]
    sales: PersistentVector[string] = PersistentVector[string]([])

fn sell(shop: Shop, name: string) -> Shop:
    let left = shop.stock.get(name, 0) - 1
    return Shop { stock: shop.stock.set(name, left), sales: shop.sales.append(name) }

fn main() -> Result[None, PipelineError]:
    let start = PersistentVector[string](['milk', 'bread'])
    let editor = Editor(start, PersistentVector[PersistentVector[string]]([]))
    editor.change(editor.lines.append('coffee'))
    editor.change(editor.lines.set(0, 'oat milk'))
    editor.show('edited')
    editor.undo()
    editor.show('undo')
    editor.undo()
    editor.show('undo again')
    print(editor.lines.equals(start))

    # A map and a set of what is in stock, before and after a sale.
    let before = PersistentMap[string, int32]({'milk': 1, 'tea': 5})
    let after = before.set('tea', 4).remove('milk')
    print(`tea: {before.get('tea', 0)}, then {after.get('tea', 0)}`)
    print(`milk: {before.contains('milk')}, then {after.contains('milk')}`)
    for entry in after.iter():
        print(`{entry.key} x {entry.value}`)
    let sold = PersistentSet[string]({'tea'})
    print(sold.add('milk').to_set())
    print(sold.to_set())

    let morning = Shop { stock: PersistentMap({'tea': 3, 'milk': 1}) }
    let noon = sell(sell(morning, 'tea'), 'milk')
    print(`tea: {morning.stock.get('tea', 0)}, then {noon.stock.get('tea', 0)}`)
    print(noon.sales.to_list())
    print(noon == morning)
    # Equal content is equal, so a state can be a map key.
    let seen = {morning: 'morning', noon: 'noon'}
    print(seen.get(sell(sell(morning, 'tea'), 'milk'), 'never'))
    return Ok(None)
