# A closed set of errors: Result[T, Union[A, B]] names every failure that a caller has to handle.
# `try` passes a failure on to a set that has its type, whatever its place in that set.
import std.files.fs as fs
from std.files.io import IoError

record ConfigError:
    message: string

record PolicyError:
    message: string

fn parse(text: string) -> Result[string, ConfigError]:
    if text == '':
        return Err(ConfigError { message: 'empty' })
    return Ok(text)

fn load(path: string) -> Result[string, Union[IoError, ConfigError]]:
    let text = try fs.read_text(path)
    let value = try parse(text)
    return Ok(value)

# A wider set: the two failures of `load` and one of its own.
fn checked(path: string) -> Result[string, Union[ConfigError, PolicyError, IoError]]:
    let text = try load(path)
    if text == 'blocked':
        return Err(PolicyError { message: 'denied' })
    return Ok(text)

# The match has an arm for every member. A new member stops the compilation here.
fn report(path: string) -> None:
    match checked(path):
        Ok(value) => print(value)
        Err(error) => print(match error:
            io: IoError => 'io'
            config: ConfigError => config.message
            policy: PolicyError => policy.message
        )

fn main() -> Result[None, Error]:
    let folder = try fs.temp_dir()
    try fs.write_text(`{folder}/valid.txt`, 'abc')
    try fs.write_text(`{folder}/empty.txt`, '')
    try fs.write_text(`{folder}/blocked.txt`, 'blocked')
    report(`{folder}/valid.txt`)
    report(`{folder}/empty.txt`)
    report(`{folder}/missing.txt`)
    report(`{folder}/blocked.txt`)
    return Ok(try fs.remove_dir(folder, recursive=true))
