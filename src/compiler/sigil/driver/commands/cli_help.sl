# The `--help` texts of the reference command, at a width of 80 columns.
# tests/frontend/test_native_cli_parity.py compares them.

fn help_sigil() -> string:
    return '\n'.join([
        'usage: sigil [-h] <command> ...',
        '',
        'Compile, run, check, test, format, and lint Sigil programs.',
        '',
        'positional arguments:',
        '  <command>',
        '    run       Compile a file and run it',
        '    build     Compile a file to a native executable',
        '    check     Stop after semantic analysis; write nothing',
        '    test      Run the tests of a file or of every test file under a directory',
        '    fmt       Format source files in place',
        '    lint      Report lint findings in files and directories',
        '    new       Create a project folder with sigil.toml and main.sl',
        '    fetch     Fetch the locked dependencies; resolve the ones not locked yet',
        '    add       Add a dependency to sigil.toml and fetch it; without --path or',
        '              --git, from a registry index',
        '    remove    Remove a dependency from sigil.toml',
        '    update    Resolve dependencies again, ignoring the locked versions',
        '    tree      Print the dependency tree',
        '    publish   Add the tagged version of a project to a registry index clone',
        '',
        'options:',
        '  -h, --help  show this help message and exit',
    ])

fn help_run() -> string:
    return '\n'.join([
        'usage: sigil run [-h] [--optimize] [--build-dir BUILD_DIR] [--link-lib NAME]',
        '                 [--link-search DIR] [--link-arg ARG] [--target TRIPLE]',
        '                 [--verbose]',
        '                 file ...',
        '',
        'positional arguments:',
        '  file                  Program to run',
        '  program_args          Arguments passed to the program',
        '',
        'options:',
        '  -h, --help            show this help message and exit',
        '  --optimize            Optimize the generated LLVM IR',
        '  --build-dir BUILD_DIR',
        '                        Directory for build artifacts',
        '  --link-lib NAME       Link the library NAME',
        '  --link-search DIR     Search DIR for link libraries',
        '  --link-arg ARG        Pass ARG to the linker (write --link-arg=-x)',
        '  --target TRIPLE       Build for another target (for example aarch64-linux-',
        '                        gnu)',
        '  --verbose             Print tokens, AST, analyzer result, and LLVM IR',
    ])

fn help_build() -> string:
    return '\n'.join([
        'usage: sigil build [-h] [--optimize] [--build-dir BUILD_DIR] [--link-lib NAME]',
        '                   [--link-search DIR] [--link-arg ARG] [--target TRIPLE]',
        '                   [--verbose] [--emit {exe,staticlib,shared,header}]',
        '                   [--verify] [--verify=remove]',
        '                   file',
        '',
        'positional arguments:',
        '  file                  Program to compile',
        '',
        'options:',
        '  -h, --help            show this help message and exit',
        '  --optimize            Optimize the generated LLVM IR',
        '  --build-dir BUILD_DIR',
        '                        Directory for build artifacts',
        '  --link-lib NAME       Link the library NAME',
        '  --link-search DIR     Search DIR for link libraries',
        '  --link-arg ARG        Pass ARG to the linker (write --link-arg=-x)',
        '  --target TRIPLE       Build for another target (for example aarch64-linux-',
        '                        gnu)',
        '  --verbose             Print tokens, AST, analyzer result, and LLVM IR',
        '  --emit {exe,staticlib,shared,header}',
        '                        Output to write: exe (default), staticlib (lib<name>.a',
        '                        with the runtime), shared (lib<name>.so or .dylib), or',
        '                        header (<name>.h)',
        '  --verify              Prove contracts and refinements with a solver; warn',
        '                        otherwise',
        '  --verify=remove       As --verify, and leave out the checks that are proven',
    ])

fn help_check() -> string:
    return '\n'.join([
        'usage: sigil check [-h] [--verify] [--format {text,json}] file',
        '',
        'positional arguments:',
        '  file                  Program to check',
        '',
        'options:',
        '  -h, --help            show this help message and exit',
        '  --verify              Prove contracts and refinements with a solver; warn',
        '                        otherwise',
        '  --format {text,json}  Diagnostic output format',
    ])

fn help_test() -> string:
    return '\n'.join([
        'usage: sigil test [-h] [--optimize] [--build-dir BUILD_DIR] [--link-lib NAME]',
        '                  [--link-search DIR] [--link-arg ARG] [--filter FILTER]',
        '                  [--no-capture] [--fail-fast] [--cases N] [--seed S]',
        '                  [--max-shrinks N] [--sanitize {address}] [--verify]',
        '                  [--format {text,json}] [--jobs N] [--profile NAME]',
        '                  [--replay] [--no-replay] [--random-seed]',
        '                  [--cov[=PATH]] [--cov-branch] [--no-cov]',
        '                  [--cov-report REPORT] [--cov-fail-under P]',
        '                  [--cov-branch-fail-under P]',
        '                  file',
        '',
        'positional arguments:',
        '  file                  Test file or directory',
        '',
        'options:',
        '  -h, --help            show this help message and exit',
        '  --optimize            Optimize the generated LLVM IR',
        '  --build-dir BUILD_DIR',
        '                        Directory for build artifacts',
        '  --link-lib NAME       Link the library NAME',
        '  --link-search DIR     Search DIR for link libraries',
        '  --link-arg ARG        Pass ARG to the linker (write --link-arg=-x)',
        '  --filter FILTER       Run only the tests whose name contains this text',
        '  --no-capture          Show the output of passing tests',
        '  --fail-fast           Stop after the first failing test',
        '  --jobs N              Run up to N test cases at a time; 0 for one for each',
        '                        CPU (default: 1)',
        '  --profile NAME        Use the settings of [test.profile.NAME] in sigil.toml',
        '  --replay              Run saved failures first, also with a seed of the',
        '                        settings',
        '  --no-replay           Do not run saved failures',
        '  --random-seed         Ignore the seed of the settings',
        '  --cases N             Cases for each test with parameters (default: 100)',
        '  --seed S              Seed of the generated values (default: random)',
        '  --max-shrinks N       Attempts to make a counterexample simpler (default:',
        '                        1000)',
        '  --sanitize {address}  Report invalid memory accesses and leaks, also of the',
        '                        C code (Linux)',
        '  --verify              Also let the solver look for arguments that make a',
        '                        test with parameters fail',
        '  --format {text,json}  Test result output format',
        '  --cov[=PATH]          Report the lines that the tests run, of the project or',
        '                        of the file or folder PATH (may be repeated)',
        '  --cov-branch          Also report the outcomes of each decision',
        '  --cov-report REPORT   term, term-missing, html[:DIR], json[:FILE] or',
        '                        lcov[:FILE] (may be repeated; default: term)',
        '  --cov-fail-under P    Fail below P percent of the lines',
        '  --cov-branch-fail-under P',
        '                        Fail below P percent of the branches',
        '  --no-cov              Turn off the coverage of the settings',
    ])

fn help_fmt() -> string:
    return '\n'.join([
        'usage: sigil fmt [-h] [--check | --diff | --stdin] [--format {text,json}]',
        '                 [paths ...]',
        '',
        'positional arguments:',
        '  paths                 Files or directories (default: the current directory)',
        '',
        'options:',
        '  -h, --help            show this help message and exit',
        '  --check               List the files that would change; write nothing',
        '  --diff                Print the changes as a unified diff; write nothing',
        '  --stdin               Format standard input to standard output',
        '  --format {text,json}  Error output format with --stdin',
    ])

fn help_lint() -> string:
    return '\n'.join([
        'usage: sigil lint [-h] [--format {text,json}] [--fix] [paths ...]',
        '',
        'positional arguments:',
        '  paths                 Files or directories (default: the current directory)',
        '',
        'options:',
        '  -h, --help            show this help message and exit',
        '  --format {text,json}  Diagnostic output format',
        '  --fix                 Remove unused names from `from` imports',
    ])

fn help_new() -> string:
    return '\n'.join([
        'usage: sigil new [-h] folder',
        '',
        'positional arguments:',
        '  folder      Folder to create; its name is the package name',
        '',
        'options:',
        '  -h, --help  show this help message and exit',
    ])

fn help_fetch() -> string:
    return '\n'.join([
        'usage: sigil fetch [-h] [--locked] [target]',
        '',
        'positional arguments:',
        '  target      Project folder or script (default: the current folder)',
        '',
        'options:',
        '  -h, --help  show this help message and exit',
        '  --locked    Fail when the lock file is missing or needs a change (for CI)',
    ])

fn help_add() -> string:
    return '\n'.join([
        'usage: sigil add [-h] [--path PATH | --git GIT | --registry REGISTRY]',
        '                 [--tag TAG | --rev REV | --version VERSION] [--folder FOLDER]',
        '                 name',
        '',
        'positional arguments:',
        '  name                 Dependency key; it must match the package name',
        '',
        'options:',
        '  -h, --help           show this help message and exit',
        '  --path PATH          Folder of a local package',
        '  --git GIT            URL of a git repository',
        '  --registry REGISTRY  Name of a registry in [registries] (default: the',
        '                       default index)',
        '  --tag TAG            With --git, use this tag',
        '  --rev REV            With --git, use this revision',
        '  --version VERSION    A version range; with --git, matched against vX.Y.Z',
        '                       tags',
        '  --folder FOLDER      With --git, the folder of the package in the repository',
    ])

fn help_remove() -> string:
    return '\n'.join([
        'usage: sigil remove [-h] name',
        '',
        'positional arguments:',
        '  name        Dependency key',
        '',
        'options:',
        '  -h, --help  show this help message and exit',
    ])

fn help_update() -> string:
    return '\n'.join([
        'usage: sigil update [-h] [--target TARGET] [packages ...]',
        '',
        'positional arguments:',
        '  packages         Update only these packages',
        '',
        'options:',
        '  -h, --help       show this help message and exit',
        '  --target TARGET  Project folder or script (default: the current folder)',
    ])

fn help_tree() -> string:
    return '\n'.join([
        'usage: sigil tree [-h] [target]',
        '',
        'positional arguments:',
        '  target      Project folder or script (default: the current folder)',
        '',
        'options:',
        '  -h, --help  show this help message and exit',
    ])

fn help_publish() -> string:
    return '\n'.join([
        'usage: sigil publish [-h] [--index INDEX] [--git GIT] [--test]',
        '                     [--yank VERSION | --unyank VERSION]',
        '                     [target]',
        '',
        'positional arguments:',
        '  target            Project folder (default: .)',
        '',
        'options:',
        '  -h, --help        show this help message and exit',
        '  --index INDEX     Path of an index clone, or a registry name (default: the',
        '                    default index)',
        '  --git GIT         Package URL written in the index (default: the origin',
        '                    remote)',
        '  --test            Run the package\'s tests first',
        '  --yank VERSION    Withdraw a published version instead',
        '  --unyank VERSION  Offer a withdrawn version again',
    ])

fn help_sigilc() -> string:
    return '\n'.join([
        'usage: sigilc [-h] [--run] [--optimize] [--check] [--verify] [--verify=remove]',
        '              [--format {text,json}] [--verbose] [--build-dir BUILD_DIR]',
        '              [--test] [--filter FILTER] [--no-capture] [--fail-fast]',
        '              [--cases N] [--seed S] [--max-shrinks N] [--sanitize {address}]',
        '              [--link-lib NAME] [--link-search DIR] [--link-arg ARG]',
        '              [--emit {exe,staticlib,shared,header}]',
        '              file',
        '',
        'positional arguments:',
        '  file                  File to be processed',
        '',
        'options:',
        '  -h, --help            show this help message and exit',
        '  --run                 Run the generated executable',
        '  --optimize, --optm    Optimize the generated LLVM IR',
        '  --check               Stop after semantic analysis; do not codegen',
        '  --verify              Prove contracts and refinements with a solver; warn',
        '                        otherwise',
        '  --verify=remove       As --verify, and leave out the checks that are proven',
        '  --format {text,json}  Output format. json requires --check or --test.',
        '  --verbose             Print tokens, AST, analyzer result, and LLVM IR to',
        '                        stdout',
        '  --build-dir BUILD_DIR',
        '                        Directory for build artifacts',
        '  --test                Run the tests of the file, or of every test file under',
        '                        the directory',
        '  --filter FILTER       With --test, run only the tests whose name contains',
        '                        this text',
        '  --no-capture          With --test, show the output of passing tests',
        '  --fail-fast           With --test, stop after the first failing test',
        '  --cases N             Cases for each test with parameters (default: 100)',
        '  --seed S              Seed of the generated values (default: random)',
        '  --max-shrinks N       Attempts to make a counterexample simpler (default:',
        '                        1000)',
        '  --sanitize {address}  With --test, report invalid memory accesses and leaks,',
        '                        also of the C code (Linux)',
        '  --link-lib NAME       Link the library NAME',
        '  --link-search DIR     Search DIR for link libraries',
        '  --link-arg ARG        Pass ARG to the linker (write --link-arg=-x)',
        '  --emit {exe,staticlib,shared,header}',
        '                        Output to write: exe (default), staticlib (lib<name>.a',
        '                        with the runtime), shared (lib<name>.so or .dylib), or',
        '                        header (<name>.h)',
    ])

export fn help_text(command: string) -> string:
    return match command:
        'run' => help_run()
        'build' => help_build()
        'check' => help_check()
        'test' => help_test()
        'fmt' => help_fmt()
        'lint' => help_lint()
        'new' => help_new()
        'fetch' => help_fetch()
        'add' => help_add()
        'remove' => help_remove()
        'update' => help_update()
        'tree' => help_tree()
        'publish' => help_publish()
        'sigilc' => help_sigilc()
        _ => help_sigil()
