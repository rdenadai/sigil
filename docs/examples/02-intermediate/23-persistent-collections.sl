# An undo history: every edit makes a new version of the text, and no version is ever copied or changed.
from std.collections import PersistentVector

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

fn main() -> None:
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
