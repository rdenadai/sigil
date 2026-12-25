import std.files.fs as fs
import std.system.log as log
from std.system.log import Format, Level
from std.system.settings import Secret

fn main() -> Result[None, Error]:
    # Without `setup`, lines go to the standard error output, from the level Info on.
    print(log.enabled(Level.Debug))

    let path = '/tmp/sigil-logging-example.log'
    log.setup(level=Level.Debug, format=Format.Json, file=path)
    log.info('listening', {'port': 8080})
    log.warn('disk almost full', {'free_mb': 120})

    # The same fields in several lines
    let request = log.with_fields({'request': 'a81f'})
    request.debug('started', {'password': Secret('abc').to_json()})
    request.error('payment failed', {'reason': 'time\nout'})

    # What follows the time in each line
    for line in (try fs.read_text(path)).trim().split('\n'):
        print(line.split('","level":').get(1))
    try fs.remove(path)
    return Ok(None)
