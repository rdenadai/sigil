module std.matrix

export record MatrixError:
    code: string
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

export fn add[T](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[T], MatrixError]:
    return combine[T, T]('matrix.add', 0, a, b)

export fn subtract[T](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[T], MatrixError]:
    return combine[T, T]('matrix.subtract', 1, a, b)

export fn multiply[T](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[T], MatrixError]:
    return combine[T, T]('matrix.multiply', 2, a, b)

# Q is T for floats, and float64 for integers. The compiler fills it in.
export fn divide[T, Q](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[Q], MatrixError]:
    return combine[Q, T]('matrix.divide', 3, a, b)

export fn matmul[T](a: Matrix[T], b: Matrix[T]) -> Result[Matrix[T], MatrixError]:
    return product[T]('matrix.matmul', a, b)
