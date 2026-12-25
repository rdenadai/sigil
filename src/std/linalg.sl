module std.linalg

import std.matrix as matrix
from std.matrix.numbers import columns, numbers_of, rows, shape_of

# The matrix is singular, or so close to it that no digit of an answer would be right.
export record LinalgError:
    message: string

# The distance from 1 to the next number of each type
const FINE: float64 = 2.220446049250313e-16
const COARSE: float64 = 1.1920928955078125e-07

# The `x` with a x = b. `b` has one dimension, or a column for each question. The compiler gives a call the member of the
# result that belongs to its arguments: a Matrix[float32] when every one of them is one.
export fn solve(
    a: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    b: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
) -> Result[Union[Matrix[float64], Matrix[float32]], LinalgError]:
    requires is_square(a)
    requires is_answer(b) and rows(a) == rows(b)
    return match solved(numbers_of(a), numbers_of(b), precision(a)):
        None => Err(LinalgError { message: 'linalg.solve: the matrix is singular, so there is no single answer' })
        x: Matrix[float64] => Ok(as_given(x, is_narrow(a) and is_narrow(b)))

# The `x` that brings a x closest to b: the squares of what is left have the smallest sum.
export fn least_squares(
    a: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    b: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
) -> Result[Union[Matrix[float64], Matrix[float32]], LinalgError]:
    requires is_table(a) and rows(a) >= columns(a)
    requires is_answer(b) and rows(a) == rows(b)
    return match closest(numbers_of(a), numbers_of(b), precision(a)):
        None => Err(LinalgError { message: 'linalg.least_squares: a column is a sum of others, so there is no single answer' })
        x: Matrix[float64] => Ok(as_given(x, is_narrow(a) and is_narrow(b)))

export fn inverse(
    a: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
) -> Result[Union[Matrix[float64], Matrix[float32]], LinalgError]:
    requires is_square(a)
    return match solved(numbers_of(a), matrix.eye(rows(a)), precision(a)):
        None => Err(LinalgError { message: 'linalg.inverse: the matrix is singular, so it has no inverse' })
        x: Matrix[float64] => Ok(as_given(x, is_narrow(a)))

export fn determinant(a: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> float64:
    requires is_square(a)
    return product_of(numbers_of(a))

# How many rows are no sum of the others
export fn rank(a: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> int64:
    requires is_table(a)
    requires is_finite(a)
    return rows_of(numbers_of(a), precision(a))

# The square root of the sum of the squares
export fn norm(a: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> float64:
    return length_of(numbers_of(a))

fn is_table(a: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> bool:
    return shape_of(a).len() == 2

fn is_square(a: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> bool:
    return is_table(a) and rows(a) == columns(a)

fn is_answer(b: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> bool:
    return 1 <= shape_of(b).len() <= 2

fn is_finite(a: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> bool:
    return matrix.is_finite(numbers_of(a)).all()

fn is_narrow(a: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> bool:
    return a is Matrix[float32]

fn precision(a: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> float64:
    return is_narrow(a) ? COARSE : FINE

fn as_given(x: Matrix[float64], as_float32: bool) -> Union[Matrix[float64], Matrix[float32]]:
    if as_float32:
        return narrowed(x)
    return x
