"""Programs that the tests of builtin methods share."""

PRELUDE = """record Entry:
    text: string
    count: int32

class Node:
    text: string

    fn new(text: string):
        self.text = text

fn text(n: int32) -> string:
    return `t{n}`

fn maybe(n: int32) -> Option[string]:
    return text(n)

fn entry(n: int32) -> Entry:
    return Entry { text: text(n), count: n }

"""


def main_program(*lines: str) -> str:
    return f"{PRELUDE}fn main() -> None:\n" + "".join(f"    {line}\n" for line in lines)


def iterating_program(declarations: list[str], line: str) -> str:
    """Run a line for each element of the collection that the line changes."""
    body = "".join(f"    {declaration}\n" for declaration in declarations)
    return f"""fn main() -> Result[None, PipelineError]:
{body}    let source = {line.split(".")[0]}
    for value in iter(source):
        {line}
    return Ok(None)
"""
