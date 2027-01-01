effect Read:
    fn get(key: string) -> string:
        ...

class Cell:
    value: int32

    fn new(value: int32) -> Cell:
        self.value = value
        return self

fn read(cell: Cell) -> int32 & {Read}:
    perform Read.get('value')
    return cell.value

fn update(cell: Cell) -> int32 & {Read}:
    cell.value += read(cell)
    cell.value := cell.value + read(cell)
    return cell.value

test 'a suspended field assignment saves its left operand before entering the helper':
    let cell = Cell(2)
    let value: int32 = handle update(cell):
        effect Read.get(key):
            cell.value += 1
            let result: int32 = resume 'ok'
            return result
    assert_eq(value, 11)

fn read_result(key: string) -> Result[string, string] & {Read}:
    let marks: list[string] = []
    fn mark(value: string) -> int64:
        marks.append(value)
        return marks.len()
    try:
        fn checked(value: string) -> Result[string, string]:
            return value.contains('a') ? Err(value) : Ok(value)
        print(try checked(perform Read.get(key)))
    catch error:
        fn show(value: string) -> string:
            return `{value}{error}`
        print(show(perform Read.get('e')))
    finally:
        fn cleanup() -> int64:
            return mark('done')
        print(cleanup())
    return Ok(`{mark('end')}`)

test 'a suspended catch keeps its local function and cleans up every abandoned original':
    let value: Result[string, string] = handle read_result('k'):
        effect Read.get(key):
            resume `{key}a`
            return resume `{key}b`
    match value:
        Ok(text) => assert_eq(text, '7')
        Err(reason) => assert_eq(reason, '')
