# Variants that fix the type parameter: an order rule that can only be built with matching types

enum Rule[T]:
    Total -> Rule[float64]
    Country -> Rule[string]
    Number { value: float64 } -> Rule[float64]
    Text { value: string } -> Rule[string]
    Over { left: Rule[float64], right: Rule[float64] } -> Rule[bool]
    Same { left: Rule[string], right: Rule[string] } -> Rule[bool]
    Both { left: Rule[bool], right: Rule[bool] } -> Rule[bool]
    Pick { test: Rule[bool], then: Rule[T], other: Rule[T] }
    Each { rules: list[Rule[T]] } -> Rule[list[T]]

record Order:
    total: float64
    country: string

# Each arm returns its own type: `T` is float64 for `Total`, and bool for `Over`.
pure fn eval[T](rule: Rule[T], order: Order) -> T:
    return match rule:
        Total => order.total
        Country => order.country
        Number { value } => value
        Text { value } => value
        Over { left, right } => eval(left, order) > eval(right, order)
        Same { left, right } => eval(left, order) == eval(right, order)
        Both { left, right } => eval(left, order) and eval(right, order)
        Pick { test, then, other } => eval(test, order) ? eval(then, order) : eval(other, order)
        Each { rules } => eval_all(rules, order)

# In the arm of `Each`, `T` is a list. Here its element has a name.
pure fn eval_all[T](rules: list[Rule[T]], order: Order) -> list[T]:
    let values: list[T] = []
    for rule in rules:
        values.append(eval(rule, order))
    return values

# The result keeps the type of the rule, so a rule for a number is still one after the change.
pure fn simplify[T](rule: Rule[T]) -> Rule[T]:
    return match rule:
        Over { left: Number { value: a }, right: Number { value: b } } if a > b => Rule.Same {
            left: Rule.Country,
            right: Rule.Country,
        }
        Both { left, right } => Rule.Both { left: simplify(left), right: simplify(right) }
        Pick { test, then, other } => Rule.Pick {
            test: simplify(test),
            then: simplify(then),
            other: simplify(other),
        }
        _ => rule

# A Rule[bool] can hold four of the variants, and the match needs no arm for the others.
fn explain(rule: Rule[bool]) -> string:
    return match rule:
        Over => 'compares two numbers'
        Same => 'compares two texts'
        Both { left, right } => `{explain(left)} and {explain(right)}`
        Pick { then } => `chooses a rule that {explain(then)}`

fn main() -> None:
    let large = Rule.Over { left: Rule.Total, right: Rule.Number { value: 100.0 } }
    let domestic = Rule.Same { left: Rule.Country, right: Rule.Text { value: 'BR' } }
    let shipping = Rule.Pick {
        test: Rule.Both { left: large, right: domestic },
        then: Rule.Number { value: 0.0 },
        other: Rule.Number { value: 12.5 },
    }

    for order in [Order { total: 250.0, country: 'BR' }, Order { total: 250.0, country: 'PT' }]:
        print(`{order.country}: {eval(shipping, order)}`)
        print(eval(domestic, order))
        print(eval(Rule.Each { rules: [Rule.Total, shipping] }, order))

    print(explain(Rule.Both { left: large, right: domestic }))
    print(simplify(Rule.Over { left: Rule.Number { value: 2.0 }, right: Rule.Number { value: 1.0 } }))
