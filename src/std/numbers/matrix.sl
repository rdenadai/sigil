module std.numbers.matrix

export enum MatrixReason:
    Ragged
    Conversion
    Overflow
    Rank
    Length
    Shape
    Size
    Memory

export record MatrixError:
    reason: MatrixReason
    message: string

export fn from_nested[T, V](values: V) -> Result[Matrix[T], MatrixError]:
    return nest[T, V]('matrix.from_nested', values)

export fn from_rows[T, V](rows: V) -> Result[Matrix[T], MatrixError]:
    return nest[T, V]('matrix.from_rows', rows)

export fn from_list[T, V](values: V) -> Result[Matrix[T], MatrixError]:
    return nest[T, V]('matrix.from_list', values)

export fn from_array[T, V](values: V) -> Result[Matrix[T], MatrixError]:
    return nest[T, V]('matrix.from_array', values)

export fn from_flat[T, V](values: V, shape: list[int64]) -> Result[Matrix[T], MatrixError]:
    return flat[T, V]('matrix.from_flat', values, shape)

export fn scalar[T](value: T) -> Matrix[T]:
    return fill[T]('matrix.scalar', [], value)

export fn zeros[T](shape: list[int64]) -> Matrix[T]:
    return create[T]('matrix.zeros', shape, 0)

export fn ones[T](shape: list[int64]) -> Matrix[T]:
    return create[T]('matrix.ones', shape, 1)

export fn full[T](shape: list[int64], value: T) -> Matrix[T]:
    return fill[T]('matrix.full', shape, value)

export fn zeros_like[T](m: Matrix[T]) -> Matrix[T]:
    return create[T]('matrix.zeros_like', m.shape(), 0)

export fn ones_like[T](m: Matrix[T]) -> Matrix[T]:
    return create[T]('matrix.ones_like', m.shape(), 1)

export fn full_like[T](m: Matrix[T], value: T) -> Matrix[T]:
    return fill[T]('matrix.full_like', m.shape(), value)

# For as long as the elements are before stop, which can be below start when step is negative.
export fn arange[T](start: T, stop: T, step: T) -> Matrix[T]:
    return sequence[T](start, stop, step)

export fn linspace[T](start: T, stop: T, count: int64) -> Matrix[T]:
    return spaced[T](start, stop, count)

export fn eye[T](size: int64) -> Matrix[T]:
    return identity[T](size)

export fn concatenate[T](matrices: list[Matrix[T]], axis: int64) -> Matrix[T]:
    return join[T]('matrix.concatenate', matrices, axis, 0)

export fn stack[T](matrices: list[Matrix[T]], axis: int64) -> Matrix[T]:
    return join[T]('matrix.stack', matrices, axis, 1)

export fn add[T](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[T], MatrixError]:
    return combine[T, T]('matrix.add', 0, a, b)

export fn subtract[T](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[T], MatrixError]:
    return combine[T, T]('matrix.subtract', 1, a, b)

export fn multiply[T](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[T], MatrixError]:
    return combine[T, T]('matrix.multiply', 2, a, b)

# Q is T for floats, and float64 for integers. The compiler fills it in.
export fn divide[T, Q](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[Q], MatrixError]:
    return combine[Q, T]('matrix.divide', 3, a, b)

# Q is int32 for bytes, and T for the rest. The compiler fills it in.
export fn matmul[T, Q](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[Q], MatrixError]:
    return product[Q, T]('matrix.matmul', a, b)

# In these functions a number stands for a matrix without an axis, so it goes with every element.
export fn minimum[T](a: Matrix[T], b: Matrix[T]) -> Matrix[T]:
    return pair[T]('matrix.minimum', 4, a, b)

export fn maximum[T](a: Matrix[T], b: Matrix[T]) -> Matrix[T]:
    return pair[T]('matrix.maximum', 5, a, b)

export fn atan2[T](y: Matrix[T], x: Matrix[T]) -> Matrix[T]:
    return pair[T]('matrix.atan2', 6, y, x)

export fn equal[T](a: Matrix[T], b: Matrix[T]) -> Matrix[bool]:
    return compare[T]('matrix.equal', 7, a, b)

export fn not_equal[T](a: Matrix[T], b: Matrix[T]) -> Matrix[bool]:
    return compare[T]('matrix.not_equal', 8, a, b)

export fn less[T](a: Matrix[T], b: Matrix[T]) -> Matrix[bool]:
    return compare[T]('matrix.less', 9, a, b)

export fn less_equal[T](a: Matrix[T], b: Matrix[T]) -> Matrix[bool]:
    return compare[T]('matrix.less_equal', 10, a, b)

export fn greater[T](a: Matrix[T], b: Matrix[T]) -> Matrix[bool]:
    return compare[T]('matrix.greater', 11, a, b)

export fn greater_equal[T](a: Matrix[T], b: Matrix[T]) -> Matrix[bool]:
    return compare[T]('matrix.greater_equal', 12, a, b)

export fn where[T](mask: Matrix[bool], when_true: Matrix[T], when_false: Matrix[T]) -> Matrix[T]:
    return choose[T](mask, when_true, when_false)

export fn isclose[T](a: Matrix[T], b: Matrix[T], rtol: float64 = 1e-5, atol: float64 = 1e-8) -> Matrix[bool]:
    return close[T](a, b, rtol, atol)

export fn is_nan[T](m: Matrix[T]) -> Matrix[bool]:
    return test[T]('matrix.is_nan', false, m)

export fn is_finite[T](m: Matrix[T]) -> Matrix[bool]:
    return test[T]('matrix.is_finite', true, m)
