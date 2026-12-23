# Workspaces
# `app` and `text` are members of one workspace: each has a sigil.toml of its own, and
# both share the sigil.lock of the root. A member uses another one by its path.
import text.title

fn main() -> None:
    print(text.title.framed('workspace'))
