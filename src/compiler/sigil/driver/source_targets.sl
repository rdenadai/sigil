import std.files.fs as fs
import std.files.path as path

export fn directory_sources(folder: string) -> Result[list[string], Error]:
    let normalized = path.normalize(folder)
    let escaped = normalized.replace('[', '[[]').replace('*', '[*]').replace('?', '[?]')
    let sources: list[string] = []
    for filename in try fs.glob(path.join(escaped, '**/*.sl')):
        let is_source = match fs.info(filename, follow=false):
            Ok(info) => info.kind == 'file'
            Err(_) => false
        if is_source:
            sources.append(path.normalize(filename))
    return Ok(sources)
