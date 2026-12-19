# Packages
# sigil.toml declares the path dependency `text`; the first part of an
# import names it, and its folder is searched like a second module root.
import text.banner

fn main() -> None:
    print(text.banner.banner('sigil'))
