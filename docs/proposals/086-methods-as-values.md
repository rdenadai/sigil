---
sep: 086
status: proposed
proposed: 2026-12-25
approved:
implemented:
superseded-by:
---

# Methods as Values

> **Status:** proposed. Answers #507.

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
  `words.transform(','.join)`.
- For an object in a protocol type or a parent class, the method of its real class runs, as in a
  call.
- It has the type of the method without `self`. Default values are not part of a function type, as
  for functions today.
- A method with its own type parameters needs a place that decides them, as a generic function
  does.
- A private method is a value only where it could be called.
- Effects, `requires`, and `pure` stay with it.
- Two of them cannot be compared, as two functions cannot.
- A method that consumes its object ([SEP-025](025-linear-types.md)) is no value: it could be
  called twice.

A forgotten `()` stays an error in nearly all places: `if user.is_ready:` needs a `bool`, and gets
a function. The message then says `did you mean user.is_ready()?`. `print(user.name)` for a method
`name` gets the same message.

### Two names

- `unit` is no longer reserved. Nothing in the language uses it.
- `handle` starts an effect handler, so it is still no variable. It can be the name of a method
  and of a field, as every reserved word ([SEP-073](073-regular-expressions.md)):
  `app.handle(request)`.

## Implementation notes

- The analyzer turns `users.show` into the lambda above, with the object in a hidden variable.
  Closures, ownership, and effects need nothing new.
- Tests: each kind of method, a changed variable after the value was made, cycles, ASan, and the
  messages for a forgotten `()`.

## Alternatives considered

- **Only a better message.** Frameworks and callbacks need this in each second line.
- **A sign for it**, `users::show`. One more thing to learn, to prevent a mistake that the types
  already find.

## Open questions

| Question | Recommendation |
|---|---|
| `handle` as the name of a variable as well? | no: `handle(x)` would mean two things |
