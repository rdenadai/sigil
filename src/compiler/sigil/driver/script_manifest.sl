import std.files.path as path
from compiler_diagnostics import SourceFailure
from project_paths import canonical_path
from project_manifest import ProjectManifest, manifest_failure, parse_script_manifest

const START = '# /// sigil'
const END = '# ///'

record ScriptBlock:
    toml: string
    offset: int64

fn end_block(lines: list[string], filename: string, start: int64) -> Result[ScriptBlock, SourceFailure]:
    let body: list[string] = []
    for index in (start + 1)..lines.len():
        let line = lines.get(index)
        if line.trim_end() == END:
            for trailing in (index + 1)..lines.len():
                if lines.get(trailing).trim_end() == START:
                    let message = `a script can have only one '{START}' block`
                    return Err(manifest_failure(filename, message, line=trailing + 1, code='E0343'))
            return Ok(ScriptBlock { toml: `{'\n'.join(body)}\n`, offset: start + 1 })
        if line != '#' and not line.starts_with('# '):
            break
        body.append(line == '#' ? '' : line.slice(2, line.len()))
    return Err(manifest_failure(filename, `'{START}' block has no closing '{END}' line`, line=start + 1, code='E0343'))

fn script_block(lines: list[string], filename: string) -> Result[Option[ScriptBlock], SourceFailure]:
    for index in 0..lines.len():
        let line = lines.get(index)
        if line.trim_end() == START:
            return Ok(try end_block(lines, filename, index))
        let trimmed = line.trim_start()
        if trimmed != '' and not trimmed.starts_with('#'):
            break
    return Ok(None)

fn script_result(folder: string, filename: string, lines: list[string],
                 block: ScriptBlock) -> Result[Option[ProjectManifest], SourceFailure]:
    return match parse_script_manifest(folder, filename, block.toml, block.offset):
        Ok(project) => Ok(ProjectManifest { ...project, lines: lines, lock_root: folder, lock_name: `{filename}.lock` })
        Err(problem) => Err(SourceFailure { ...problem, lines: lines })

export fn source_manifest(folder: string, filename: string, lines: list[string],
                          project: Option[ProjectManifest]) -> Result[Option[ProjectManifest], SourceFailure]:
    let block = try script_block(lines, filename)
    if block is not ScriptBlock:
        return Ok(project)
    if project is ProjectManifest:
        let message = `a file in a project cannot have a '{START}' block; declare dependencies in sigil.toml`
        return Err(manifest_failure(filename, message, line=block.offset, code='E0343'))
    # Resolve the script directory before interpreting '..' in a local dependency.
    return script_result(canonical_path(folder) ?? path.normalize(folder), filename, lines, block)
