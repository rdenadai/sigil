fn main() -> None:
    let matrix: Matrix[int32] = m![[1]]
    let a = sum(matrix)
    let b = some(matrix)
    let c = sum(['a'])
    let d = some([1])
    let e = min({1: 2})
    let f = min(1)
    let g = sum([1], 2)
    let h = every([1], x=1)
    let i = some([1], lambda value => 1)
    let j = sum[int32]([1])
    let k = min()
