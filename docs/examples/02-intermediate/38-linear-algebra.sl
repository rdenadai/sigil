# std.numbers.linalg: solve equations, fit a line, and see what a matrix says.
import std.numbers.linalg as linalg

fn main() -> Result[None, Error]:
    # Two coffees and a tea cost 11, and one coffee and three teas cost 13.
    let order = m![[2, 1], [1, 3]]
    let prices = try linalg.solve(order, m![11, 13])
    print(prices)
    print(order.matmul(prices))
    # A column for each question: two bills, solved together
    print((try linalg.solve(order, m![[11, 5], [13, 10]])).shape())

    # No line goes through all four points. This one leaves the least.
    let points = m![[1, 0], [1, 1], [1, 2], [1, 3]]
    let line = try linalg.least_squares(points, m![1.0, 2.5, 5.5, 7.0])
    print(`y = {line.get([0]).to_string(decimals=2)} + {line.get([1]).to_string(decimals=2)} x`)

    print(linalg.determinant(m![[2, 0], [0, 4]]))
    print(try linalg.inverse(m![[2, 0], [0, 4]]))
    print(linalg.norm(m![3, 4]))

    # The second row is twice the first one, so it says nothing new.
    let doubled = m![[1, 2], [2, 4]]
    print(linalg.rank(doubled))
    match linalg.solve(doubled, m![1, 2]):
        Ok(x) => print(x)
        Err(error) => print(error.message)
    return Ok(None)
