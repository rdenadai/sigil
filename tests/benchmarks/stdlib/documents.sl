# JSON, CSV and TOML: parsing, writing and rejecting, apart. Arguments: operation, count.

import std.system.env as env
import std.formats.csv as csv
import std.formats.json as json
import std.formats.toml as toml
from std.formats.json import FromJson, Json, ToJson

@derive(FromJson, ToJson)
record Item:
    id: int64
    name: string
    tags: list[string]
    price: float64
    active: bool

class Inputs:
    pub texts: list[string]
    pub values: list[map[string, Json]] = []
    pub rows: list[list[map[string, Json]]] = []

    fn new(self, texts: list[string]):
        self.texts = texts

fn texts_of(operation: string) -> list[string]:
    if operation == 'json_malformed':
        return ['{"a": 1,}', '{"a" 1}', '{\n  "a": tru\n}', '{"a": 1, "a": 2}', '{"a": "é', '[1, 2]']
    if operation == 'csv_malformed':
        return ['a,b\n1\n', 'a,b\n"1,2\n', 'a,b\n1,"2"x\n', 'a,a\n1,2\n', 'a,b\n1,2"\n']
    if operation == 'toml_malformed':
        return ['a = ', 'a = 1\na = 2', '[t]\n[t]', 'd = 2026-02-30', 'a = "é']
    if operation.starts_with('json'):
        return [
            '{"id":1,"name":"Ana","tags":["new","gift"],"price":9.5,"active":true}',
            '{"id":2,"name":"Maçã \\"doce\\"\\n","tags":[],"price":0.25,"active":false}',
            '{"id":9007199254740993,"name":"\\u00e9\\ud83e\\udd8a","tags":["a","b","c","d"],"price":-3.5,"active":true}'
        ]
    if operation.starts_with('csv'):
        return [
            'id,name,note\n1,Ana,ok\n2,"Souza, Bia","said ""hi"""\n3,,\n',
            'id,name,note\r\n4,Maçã,"two\nlines"\r\n5, spaced ,🦊\r\n'
        ]
    return [
        'title = "Shop"\nport = 8080\nratio = 0.5\n\n[owner]\nname = "Ana"\nactive = true\n',
        'name = "Maçã"\nsizes = [1, 2, 3]\n\n[[user]]\nid = 1\n\n[[user]]\nid = 2\n'
    ]

fn prepared(operation: string) -> Result[Inputs, Error]:
    let inputs = Inputs(texts_of(operation))
    if operation == 'json_dump':
        for text in inputs.texts:
            inputs.values.append(try json.parse(text))
    if operation == 'toml_dump':
        for text in inputs.texts:
            inputs.values.append(try toml.parse(text))
    if operation == 'csv_dump':
        for text in inputs.texts:
            let rows: list[map[string, Json]] = []
            for row in try csv.parse(text):
                let found: map[string, Json] = {}
                for name in row:
                    found.set(name, row.get(name, ''))
                rows.append(found)
            inputs.rows.append(rows)
    return Ok(inputs)

fn emit(text: string, show: bool) -> int64:
    if show:
        print(`[{text}]`)
    return int64(len(text))

fn rejected(line: int64, column: int64, show: bool) -> int64:
    if show:
        print(`{line}:{column}`)
    return line * 1000 + column

fn step(operation: string, inputs: Inputs, i: int64, show: bool) -> Result[int64, Error]:
    let text = inputs.texts.get(i)
    if operation == 'json_parse':
        let found = try json.parse(text)
        if show:
            print(try json.dump(found))
        return Ok(int64(len(found)))
    if operation == 'json_record':
        let item = try json.parse_as[Item](text)
        if show:
            print(try json.dump(item))
        return Ok(int64(len(item.tags)) + int64(len(item.name)))
    if operation == 'json_dump':
        return Ok(emit(try json.dump(inputs.values.get(i)), show))
    if operation == 'json_malformed':
        let found = match json.parse(text):
            Ok(_) => emit('accepted', show)
            Err(error) => rejected(error.line, error.column, show)
        return Ok(found)
    if operation == 'csv_parse':
        let rows = try csv.parse(text)
        if show:
            print(try json.dump(rows))
        return Ok(int64(len(rows)))
    if operation == 'csv_dump':
        return Ok(emit(try csv.dump(inputs.rows.get(i)), show))
    if operation == 'csv_malformed':
        let found = match csv.parse(text):
            Ok(_) => emit('accepted', show)
            Err(error) => rejected(error.line, error.column, show)
        return Ok(found)
    if operation == 'toml_parse':
        let found = try toml.parse(text)
        if show:
            print(try json.dump(found))
        return Ok(int64(len(found)))
    if operation == 'toml_dump':
        return Ok(emit(try toml.dump(inputs.values.get(i)), show))
    let found = match toml.parse(text):
        Ok(_) => emit('accepted', show)
        Err(error) => rejected(error.line, error.column, show)
    return Ok(found)

fn main() -> Result[None, Error]:
    let args = env.args()
    let operation = args.get(0)
    let count = int64(args.get(1))
    let inputs = try prepared(operation)
    let size = int64(len(inputs.texts))
    let total: int64 = 0
    for i in 0..count:
        total += try step(operation, inputs, i % size, false)
    for i in 0..size:
        try step(operation, inputs, i, true)
    print(total)
    return Ok(None)
