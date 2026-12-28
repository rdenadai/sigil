---
sep: 086
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [type-system]
depends-on: [007, 012]
related: [017, 021]
---

# Methods as Values

> **Status:** implemented. Answers #507.

**Guide:** [Methods as values](../lang/01-basics/07-functions.md#methods-as-values). **Example:** [`35-methods-as-values.sl`](../examples/02-intermediate/35-methods-as-values.sl).

## Motivation

A function is a value: `serve(answer)`. A method is not, and the message does not help:

```sigil
router.add('/users', users.show)      # E0362: Unknown member 'show' on 'Users'
```

The way around it, `lambda request: Request => users.show(request)`, repeats what is known.

## Proposal

**A method without parentheses is a function that remembers its object.**

```sigil
class Users:
    names: list[string]

    fn new(names: list[string]):
        self.names = names

    pub async fn show(self, request: Request) -> Result[Response, Error]:
        return Ok(http.text(', '.join(self.names)))

let users = Users(['Ana'])
router.add('/users', users.show)      # Callable[Request, Task[Result[Response, Error]]]
```

- The object is looked up once, where the value is made. It stays alive as long as the value does.
- A static method is a value too, `User.parse`, and so is a method of a type of the language:
  `words |> transform(','.join)`.
- For an object in a protocol type or a parent class, the method of its real class runs, as in a
  call.
- It has the type of the method without `self`. Default values are not part of a function type, as
  for functions today.
- A method with its own type parameters needs them written, `box.pair[bool]`, as a generic function
  does, or a place with a declared type.
- A private method is a value only where it could be called.
- Effects, `requires`, and `pure` stay with it.
- Each use makes a new function, so `users.show == users.show` is `false`.
- A method that consumes its object ([SEP-025](025-linear-types.md)) is no value: it could be
  called twice.
- `self.show` is an error inside of the class, as a lambda with `self` is: an object that keeps the
  function would keep itself, and never be freed. `self.names.append` is fine, because the list
  cannot hold the object.

A forgotten `()` stays an error in nearly all places: `if user.is_ready:` needs a `bool`, and gets
a function. The message then says `did you mean user.is_ready()?`. `print(user.name)` for a method
`name` gets the same message. A line with only `user.save` is an error too.

### Two names

- `unit` is no longer reserved. Nothing in the language uses it.
- `handle` starts an effect handler, so it is still no variable. It can be the name of a method
  and of a field, as every reserved word ([SEP-073](073-regular-expressions.md)):
  `app.handle(request)`. A field is one where a colon follows its name: `type: string` in a class,
  a record, an enum, or a protocol, `Event { type: 'push' }`, and the pattern `{ type: kind }`.
  Parameters are variables, so a class with `new` needs a value for such a field.

## Implementation notes

- The analyzer turns `users.show` into `match users: object => lambda request => object.show(request)`,
  where the program cannot write the name `object`. Closures, ownership, and effects need nothing
  new.
- Tests: each kind of method, a changed variable after the value was made, cycles, ASan, and the
  messages for a forgotten `()`.

## Alternatives considered

- **Only a better message.** Frameworks and callbacks need this in each second line.
- **A sign for it**, `users::show`. One more thing to learn, to prevent a mistake that the types
  already find.

## Decisions

| Question | Decision |
|---|---|
| `handle` as the name of a variable as well? | no: `handle(x)` would mean two things |

## Revision history

### Update — 2026-12-28

- Recorded function and class prerequisites and linked protocols and generics.
