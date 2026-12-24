module std.matrix

export record MatrixError:
    code: string
    message: string

export fn from_nested[T, V](values: V) -> Result[Matrix[T], MatrixError]:
    return nest[T, V]('matrix.from_nested', values)

export fn from_rows[T, V](rows: list[list[V]]) -> Result[Matrix[T], MatrixError]:
    return nest[T, list[list[V]]]('matrix.from_rows', rows)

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
