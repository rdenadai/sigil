# Settings: a record filled from the environment, a file, and defaults

import std.files.fs as fs
import std.system.settings as settings
from std.system.settings import Secret, Settings

type Port = int32 where value in 1..65536

enum Level:
    Info
    Debug

@derive(Settings)
record AppConfig:
    host: string = '127.0.0.1'
    port: Port = 8080
    level: Level = Level.Info
    hosts: list[string] = []
    timeout: Option[float64]
    database_url: string
    api_token: Secret

fn show(path: string) -> None:
    match settings.load[AppConfig](path, prefix='SHOP_'):
        Ok(config) => print(config)
        Err(error) => print(error.message)

fn main() -> Result[None, Error]:
    let folder = 'build/example-settings'
    let path = `{folder}/shop.env`
    try fs.make_dir(folder, parents=true)

    let lines = [
        '# The settings of the shop',
        'export SHOP_PORT=9000        # a comment',
        'SHOP_HOSTS=a.com, b.com',
        'SHOP_DATABASE_URL="shop #1.db"',
        'SHOP_API_TOKEN=\'a secret\'',
    ]
    try fs.write_text(path, '\n'.join(lines))
    let config = try settings.load[AppConfig](path, prefix='SHOP_')
    print(`{config.host}:{config.port}`)
    print(config.hosts)
    print(config.database_url)
    print(config.api_token)
    print(config.api_token.reveal() == 'a secret')
    show(path)

    # Every mistake at once, and no value, which could be a password
    try fs.write_text(path, 'SHOP_PORT=99999\nSHOP_LEVEL=loud\nSHOP_DATABSE_URL=shop.db\nSHOP_TIMEOUT=soon\n')
    show(path)
    try fs.write_text(path, 'SHOP_PORT 9000\n')
    show(path)

    try fs.remove(path)
    show(path)
    try fs.remove_dir(folder)
    return Ok(None)
