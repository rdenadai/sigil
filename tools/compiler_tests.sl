# Prepare the compiler sources as one folder, with the tests of tests/compiler,
# so that `sigil test` can check the internals of the compiler.
# usage, from the repository root: sigil run tools/compiler_tests.sl -- NEW_DIR
import std.system.env as env
import std.system.process as process

const PREPARER = 'src/compiler/bootstrap/prepare_sources.sl'

async fn prepared(destination: string) -> bool:
    let args = ['run', '--build-dir', `{destination}.tools`, PREPARER, '--', '.', destination, 'tests/compiler']
    return match await process.run('bin/sigil', args):
        Ok(finished) => process.success(finished.status)
        Err(_) => false

async fn main() -> int32:
    let args = env.args()
    if args.len() != 1:
        print('usage: compiler_tests NEW_DIR')
        return 2
    let destination = args.get(0)
    if not await prepared(destination):
        print(`could not prepare the sources in '{destination}'`)
        return 1
    print(`run: sigil test {destination} --link-lib crypto --link-lib uv`)
    return 0
