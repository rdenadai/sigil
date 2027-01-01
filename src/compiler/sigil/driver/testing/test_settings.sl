# The `[test]` table of `sigil.toml` and its profiles (SEP-122). The layers, from the weakest: the
# file that `config` names, the manifest, the profile of that file and the profile of the manifest.
import std.files.fs as fs
import std.files.path as path
import std.formats.toml as toml
from std.formats.json import Json
from compiler_diagnostics import SourceFailure
from coverage_values import Percent, read_percent, report_format
from project_manifest import ProjectManifest, find_manifest, manifest_failure, read_metadata, section_lines
from property_cache import is_decimal

const MAXIMUM: int64 = 1000000000

# What the files say. A setting that no file gives is None, 0 or empty.
export class TestSettings:
    pub fail_fast: Option[bool] = None
    pub capture: Option[bool] = None
    pub timeout: int64 = 0
    pub cases: Option[int64] = None
    pub max_shrinks: Option[int64] = None
    pub replay: Option[bool] = None
    pub seed: string = ''
    # `[test.coverage]`; the paths are relative to `root`.
    pub cov_enabled: Option[bool] = None
    pub cov_branch: Option[bool] = None
    pub cov_source: Option[list[string]] = None
    pub cov_exclude: Option[list[string]] = None
    pub cov_fail_under: string = ''
    pub cov_branch_fail_under: string = ''
    pub cov_reports: Option[list[string]] = None
    # The folder of the manifest, when there is one.
    pub root: string = ''

# One table of one file: `[test]` of the manifest, the whole external file, or a profile.
class Layer:
    pub table: map[string, Json]
    pub filename: string
    pub text: string
    # The name of the table in the file, empty for the top of the external file.
    pub name: string

    fn new(table: map[string, Json], filename: string, text: string, name: string):
        self.table = table
        self.filename = filename
        self.text = text
        self.name = name

    fn nested(self, key: string) -> string:
        return self.name == '' ? key : `{self.name}.{key}`

    fn invalid(self, key: string, message: string) -> SourceFailure:
        let line = section_lines(self.text, self.name).get(key, 0)
        return manifest_failure(self.filename, message, self.text, line=line)

fn child(layer: Layer, key: string) -> Result[Option[Layer], SourceFailure]:
    let absent: Json = None
    if not layer.table.contains(key):
        return Ok(None)
    let value = layer.table.get(key, absent)
    if value is not map[string, Json]:
        return Err(layer.invalid(key, `[{layer.nested(key)}] must be a table`))
    return Ok(Layer(value, layer.filename, layer.text, layer.nested(key)))

fn flag(layer: Layer, key: string, value: Json) -> Result[bool, SourceFailure]:
    if value is bool:
        return Ok(value)
    return Err(layer.invalid(key, `'{key}' must be true or false`))

fn whole(layer: Layer, key: string, value: Json, minimum: int64) -> Result[int64, SourceFailure]:
    if value is int64:
        if value >= minimum and value <= MAXIMUM:
            return Ok(value)
    return Err(layer.invalid(key, `'{key}' must be a whole number from {minimum} to {MAXIMUM}`))

fn seed(layer: Layer, value: Json) -> Result[string, SourceFailure]:
    if value is int64:
        if value >= 0:
            return Ok(string(value))
    if value is string:
        if is_decimal(value, '18446744073709551615'):
            return Ok(value)
    return Err(layer.invalid('seed', '\'seed\' must be a whole number from 0 to 18446744073709551615'))

fn apply_property(layer: Layer, settings: TestSettings) -> Result[None, SourceFailure]:
    try known(layer, ['cases', 'max_shrinks', 'replay', 'seed'])
    let absent: Json = None
    for key in layer.table.keys():
        let value = layer.table.get(key, absent)
        if key == 'cases':
            settings.cases := try whole(layer, key, value, 1)
        else if key == 'max_shrinks':
            settings.max_shrinks := try whole(layer, key, value, 0)
        else if key == 'replay':
            settings.replay := try flag(layer, key, value)
        else:
            settings.seed := try seed(layer, value)
    return Ok(None)

fn names(layer: Layer, key: string, value: Json) -> Result[list[string], SourceFailure]:
    let found: list[string] = []
    if value is list[Json]:
        for item in value:
            if item is string and item != '':
                found.append(item)
        if found.len() == value.len():
            return Ok(found)
    return Err(layer.invalid(key, `'{key}' must be a list of names`))

fn minimum(layer: Layer, key: string, value: Json) -> Result[string, SourceFailure]:
    let text = ''
    if value is int64:
        text := value.to_string()
    else if value is float64:
        text := value.to_string()
    if read_percent(text) is Percent:
        return Ok(text)
    return Err(layer.invalid(key, `'{key}' must be a number from 0 to 100`))

fn apply_coverage(layer: Layer, settings: TestSettings) -> Result[None, SourceFailure]:
    try known(layer, ['enabled', 'branch', 'source', 'exclude', 'fail_under', 'branch_fail_under', 'reports'])
    let absent: Json = None
    for key in layer.table.keys():
        let value = layer.table.get(key, absent)
        if key == 'enabled':
            settings.cov_enabled := try flag(layer, key, value)
        else if key == 'branch':
            settings.cov_branch := try flag(layer, key, value)
        else if key == 'source':
            settings.cov_source := try names(layer, key, value)
        else if key == 'exclude':
            settings.cov_exclude := try names(layer, key, value)
        else if key == 'fail_under':
            settings.cov_fail_under := try minimum(layer, key, value)
        else if key == 'branch_fail_under':
            settings.cov_branch_fail_under := try minimum(layer, key, value)
        else:
            let reports = try names(layer, key, value)
            for report in reports:
                if report_format(report) is not string:
                    return Err(layer.invalid(key, `invalid report '{report}' (use term, term-missing, html[:DIR], json[:FILE] or lcov[:FILE])`))
            settings.cov_reports := reports
    return Ok(None)

fn known(layer: Layer, keys: list[string]) -> Result[None, SourceFailure]:
    let names = layer.table.keys()
    names.sort()
    for key in names:
        if key not in keys:
            let shown = layer.name == '' ? 'the test settings' : `[{layer.name}]`
            return Err(layer.invalid(key, `unknown key '{key}' in {shown}`))
    return Ok(None)

fn apply(layer: Layer, settings: TestSettings, keys: list[string]) -> Result[None, SourceFailure]:
    try known(layer, keys)
    let absent: Json = None
    for key in layer.table.keys():
        let value = layer.table.get(key, absent)
        if key == 'fail_fast':
            settings.fail_fast := try flag(layer, key, value)
        else if key == 'capture':
            settings.capture := try flag(layer, key, value)
        else if key == 'timeout':
            settings.timeout := try whole(layer, key, value, 1)
    let property = try child(layer, 'property')
    if property is Layer:
        try apply_property(property, settings)
    let coverage = try child(layer, 'coverage')
    if coverage is Layer:
        try apply_coverage(coverage, settings)
    return Ok(None)

# The profiles of one file. Every one is checked; the chosen one is returned.
fn profiles(base: Layer, chosen: string) -> Result[Option[Layer], SourceFailure]:
    let found: Option[Layer] = None
    let table = try child(base, 'profile')
    if table is not Layer:
        return Ok(found)
    let names = table.table.keys()
    names.sort()
    for name in names:
        let profile = try child(table, name)
        if profile is Layer:
            try apply(profile, TestSettings(), ['fail_fast', 'capture', 'timeout', 'property', 'coverage'])
            if name == chosen:
                found := profile
    return Ok(found)

# The file that `config` names: one file below the project, and no link.
fn external(manifest: ProjectManifest, project: Layer) -> Result[Option[Layer], SourceFailure]:
    let absent: Json = None
    if not project.table.contains('config'):
        return Ok(None)
    let named = project.table.get('config', absent)
    if named is not string or named == '':
        return Err(project.invalid('config', '\'config\' must be the path of a file'))
    if path.is_absolute(named) or '..' in path.parts(named):
        return Err(project.invalid('config', `'config' must be a file of the project, not '{named}'`))
    let filename = path.join(manifest.root, named)
    let regular = match fs.info(filename, follow=false):
        Ok(info) => info.kind == 'file'
        Err(_) => false
    if not regular:
        return Err(project.invalid('config', `cannot read the test settings '{named}': it is not a regular file`))
    let text = try read_metadata(filename, filename, false)
    if text is not string:
        return Err(project.invalid('config', `cannot read the test settings '{named}'`))
    return match toml.parse(text):
        Ok(table) => Ok(Layer(table, filename, text, ''))
        Err(issue) => Err(manifest_failure(filename, `cannot read the test settings: {issue.message}`, text,
                                           line=issue.line, column=issue.column))

fn missing_profile(filename: string, profile: string) -> SourceFailure:
    return manifest_failure(filename, `unknown test profile '{profile}'`)

# The settings of the nearest manifest of a test target, with the chosen profile.
export fn load_test_settings(folder: string, profile: string) -> Result[TestSettings, SourceFailure]:
    let settings = TestSettings()
    let manifest = try find_manifest(folder)
    if manifest is not ProjectManifest:
        if profile != '':
            return Err(missing_profile(folder, profile))
        return Ok(settings)
    settings.root := manifest.root
    let text = '\n'.join(manifest.lines)
    let tables = match toml.parse(text):
        Ok(parsed) => parsed
        Err(_) => {}
    let root = Layer(tables, manifest.filename, text, '')
    let project = try child(root, 'test')
    if project is not Layer:
        if profile != '':
            return Err(missing_profile(manifest.filename, profile))
        return Ok(settings)
    let outer = try external(manifest, project)
    let chosen: list[Layer] = []
    if outer is Layer:
        try apply(outer, settings, ['fail_fast', 'capture', 'timeout', 'property', 'profile', 'coverage'])
        let found = try profiles(outer, profile)
        if found is Layer:
            chosen.append(found)
    try apply(project, settings, ['config', 'fail_fast', 'capture', 'timeout', 'property', 'profile', 'coverage'])
    let found = try profiles(project, profile)
    if found is Layer:
        chosen.append(found)
    if profile != '' and chosen.len() == 0:
        return Err(missing_profile(manifest.filename, profile))
    for layer in chosen:
        try apply(layer, settings, ['fail_fast', 'capture', 'timeout', 'property', 'coverage'])
    return Ok(settings)
