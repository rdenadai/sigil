# `A | B` in a type is `Union[A, B]`. Both spellings stay valid and can meet in one type.
# Only the compiler written in Sigil reads the bar.
import std.files.fs as fs
from std.files.io import IoError

record ConfigError:
    message: string

fn show(value: int32 | string) -> string:
    return match value:
        n: int32 => `{n}`
        s: string => s

fn parse(text: string) -> Result[string, ConfigError]:
    if text == '':
        return Err(ConfigError { message: 'empty' })
    return Ok(text)

fn load(path: string) -> Result[string, IoError | ConfigError]:
    let text = try fs.read_text(path)
    let value = try parse(text)
    return Ok(value)

# The bracket form of the same set.
fn report(result: Result[string, Union[IoError, ConfigError]]) -> None:
    match result:
        Ok(value) => print(value)
        Err(error) => print(match error:
            io: IoError => 'io'
            config: ConfigError => config.message
        )

fn main() -> Result[None, Error]:
    let values: list[Union[int32, string]] = [int32(7), 'offline']
    for value in values:
        print(show(value))
    let folder = try fs.temp_dir()
    try fs.write_text(`{folder}/valid.txt`, 'abc')
    try fs.write_text(`{folder}/empty.txt`, '')
    report(load(`{folder}/valid.txt`))
    report(load(`{folder}/empty.txt`))
    report(load(`{folder}/missing.txt`))
    return Ok(try fs.remove_dir(folder, recursive=true))
