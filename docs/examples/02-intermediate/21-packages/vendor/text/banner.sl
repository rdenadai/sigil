# A module of the `text` package imports its siblings through the package name.
module text.banner

import text.frame

export fn banner(title: string) -> string:
    return text.frame.wrap(`** {title} **`)
