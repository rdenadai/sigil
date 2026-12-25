# A folder knows its children, and each child knows its folder. With two ordinary references, neither is ever freed.
from std.language.weak import Weak

class Folder:
    pub name: string
    pub parent: Weak[Folder] = Weak[Folder]()
    pub children: list[Folder] = []

    fn new(name: string):
        self.name = name

    pub fn add(self, child: Folder) -> None:
        child.parent := Weak(self)
        self.children.append(child)

    # `get` gives an Option: the folder can be gone.
    pub fn path(self) -> string:
        return match self.parent.get():
            parent: Folder => `{parent.path()}/{self.name}`
            None => self.name

class Button:
    pub label: string
    pub on_press: Callable[string, None] = lambda text => print(text)

    fn new(label: string):
        self.label = label
        # A lambda cannot capture `self`, which would keep the button alive for ever. It can capture a Weak.
        let me = Weak(self)
        self.on_press := lambda text => rename(me, text)

fn rename(button: Weak[Button], label: string) -> None:
    match button.get():
        found: Button => found.label := label
        None => print('the button is gone')

fn photos_of_home() -> Folder:
    let home = Folder('home')
    let photos = Folder('photos')
    home.add(photos)
    print(photos.path())
    return photos

fn main() -> None:
    # Nothing holds `home` after the call, so it is freed, although `photos` still refers to it.
    let photos = photos_of_home()
    print(photos.path())
    print(photos.parent.get() is None)

    let button = Button('Save')
    let press = button.on_press
    press('Saved')
    print(button.label)

    # Two are equal when they refer to the same object, so a set or a map can hold them.
    let seen: set[Weak[Button]] = {Weak(button)}
    print(Weak(button) in seen)
