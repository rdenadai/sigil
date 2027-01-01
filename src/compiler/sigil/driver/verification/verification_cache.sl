import std.files.fs as fs
import std.files.io as io
from std.formats.json import Json, parse
from compiler_diagnostics import json_string
from package_git_tree import package_sha256
from verification_solver import SolverAnswer

# The answers of the solver that a build saved, so that unchanged code is not
# proven again. There is one file per program in the build folder. It has the
# answers that the last run used, so it does not grow. The key of an answer is
# the digest of the whole question and the solver with its version. An answer
# that hit the clock is not saved. Port of src/verification/cache.py.

extern 'C' fn rename(source: string, destination: string) -> int32
extern 'C' fn unlink(filename: string) -> int32
extern 'C' fn getpid() -> int32

const FORMAT: int64 = 1
# Larger than the answers of any program that a person wrote.
const MOST_BYTES: int64 = 67108864

record SavedAnswer:
    state: string
    values: map[string, int64]
    resources: int64

fn digest_of(text: string) -> string:
    return match package_sha256(text):
        Ok(found) => found
        Err(_) => ''

fn sorted_keys(names: list[string]) -> list[string]:
    let found = names.clone()
    found.sort()
    return found

# The text that the digest is of, with the keys in order.
fn written(answers: map[string, SavedAnswer]) -> string:
    let names: list[string] = []
    for name in answers.keys():
        names.append(name)
    let entries: list[string] = []
    for name in sorted_keys(names):
        let answer = answers.get(name)
        if answer is not SavedAnswer:
            continue
        let asked: list[string] = []
        for value in answer.values.keys():
            asked.append(value)
        let values: list[string] = []
        for value in sorted_keys(asked):
            values.append(`{json_string(value)}: {answer.values.get(value, 0)}`)
        entries.append(''.join([
            json_string(name), ': {"resources": ', string(answer.resources), ', "state": ', json_string(answer.state),
            ', "values": {', ', '.join(values), '}}',
        ]))
    return ''.join(['{', ', '.join(entries), '}'])

fn saved_answer(entry: Json) -> Option[SavedAnswer]:
    if entry is not map[string, Json]:
        return None
    let absent: Json = None
    let state = entry.get('state', absent)
    let values = entry.get('values', absent)
    let resources = entry.get('resources', absent)
    if state is not string or values is not map[string, Json] or resources is not int64:
        return None
    let numbers: map[string, int64] = {}
    for name, value in values:
        if value is not int64:
            return None
        numbers.set(name, value)
    return SavedAnswer { state: state, values: numbers, resources: resources }

# The text of the saved answers. It is read before the solver runs, outside of async code.
export fn saved_text(filename: string) -> string:
    let usable = match fs.info(filename, follow=false):
        Ok(info) => info.kind == 'file' and info.size <= MOST_BYTES
        Err(_) => false
    if not usable:
        return ''
    return match fs.read_text(filename):
        Ok(value) => value
        Err(_) => ''

fn read_answers(text: string) -> map[string, SavedAnswer]:
    let found: map[string, SavedAnswer] = {}
    let document = match parse(text):
        Ok(value) => value
        Err(_) => {}
    let absent: Json = None
    let format = document.get('format', absent)
    let answers = document.get('answers', absent)
    let digest = document.get('digest', absent)
    if format is not int64 or format != FORMAT or answers is not map[string, Json] or digest is not string:
        return found
    for name, entry in answers:
        let answer = saved_answer(entry)
        if answer is not SavedAnswer:
            return {}
        found.set(name, answer)
    if digest != digest_of(written(found)):
        return {}
    return found

# The saved answers of one program. Without a path nothing is read or written.
export class AnswerCache:
    filename: string
    version: string
    writes: bool
    saved: map[string, SavedAnswer] = {}
    used: map[string, SavedAnswer] = {}

    fn new(filename: string, text: string, version: string, writes: bool):
        self.filename = filename
        self.version = version
        self.writes = writes
        if text != '':
            self.saved := read_answers(text)

    pub fn key(self, question: string) -> string:
        return digest_of(`{self.version}\n{question}`)

    # One that ran out of resources counts only for those that are no larger.
    pub fn load(self, key: string, resources: int64) -> Option[SolverAnswer]:
        let entry = self.used.get(key)
        if entry is None:
            entry := self.saved.get(key)
        if key == '' or entry is not SavedAnswer:
            return None
        if entry.state != 'unsat' and entry.state != 'sat' and (entry.state != 'unknown' or entry.resources < resources):
            return None
        self.used.set(key, entry)
        return SolverAnswer { state: entry.state, values: entry.values }

    pub fn store(self, key: string, answer: SolverAnswer, resources: int64) -> None:
        if not answer.timed_out and key != '':
            self.used.set(key, SavedAnswer { state: answer.state, values: answer.values, resources: resources })

    # Write the answers of this run. A failure only costs the next run its shortcut.
    pub async fn save(self) -> None:
        if not self.writes or self.filename == '':
            return
        let answers = written(self.used)
        if answers == written(self.saved):
            return
        let contents = ''.join([
            '{"format": ', string(FORMAT), ', "digest": ', json_string(digest_of(answers)), ', "answers": ', answers, '}',
        ])
        # A rename replaces the file, or a link at its place, in one step.
        let process_id = self.process_id()
        let staged = `{self.filename}.new-{process_id}`
        let wrote = match await io.write_text(staged, contents):
            Ok(_) => true
            Err(_) => false
        self.publish(staged, wrote)

    fn process_id(self) -> int32:
        unsafe:
            return getpid()

    fn publish(self, staged: string, wrote: bool) -> None:
        unsafe:
            if not wrote or rename(staged, self.filename) != 0:
                let _ = unlink(staged)
