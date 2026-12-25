# Linear and Affine Variables

**Status: implemented.**

Some values have to end: a transaction is committed or cancelled, a file is closed.
`linear` and `affine` before `let` or `const` ask the compiler to check that:

| Write | The compiler checks | Good for |
|---|---|---|
| `affine let` | it ends at most once, and nobody uses it after that | a file, a socket |
| `linear let` | the same, and it ends on every path | a transaction, a reply, memory from C |

A plain `let` is not checked. The check happens when you compile, and the program
that runs has no extra code.

## Say what ends a value

The author of a class marks the methods that end the object with `@finishes`:

```sigil
class Transaction:
    pub fn add(self, name: string, amount: int64) -> Result[None, BankError]:
        ...

    @finishes
    pub fn commit(self) -> string:
        ...

    @finishes
    pub fn rollback(self, reason: BankError) -> string:
        ...
```

A function names the parameter that it ends:

```sigil
@finishes(buffer)
fn release(buffer: Buffer) -> None:
    ...
```

In `std`, the `close` of files, connections, and pipes already has the mark.

`return` and storing the value in a field, a list, a map, a tuple, or a record also
end the variable: someone else has the value now. Everything else only uses it.

A constructor only uses it too. When your class keeps the value, make the object in a
function that says so:

```sigil
@finishes(file)
fn logged(file: File) -> Log:
    return Log(file)

linear let file = try fs.create('out.txt')
let log = logged(file)     # `file` ends here, and `log` has the value
```

## When a plain `let` fits

- **An `Option` or a `Union`.** Keep it in a plain `let`, and pass its value to a
  function that declares it `linear`. An `Option` can also end with `value?.close()`.

  ```sigil
  fn finish(given: Transaction) -> None:
      linear let tx = given
      print(tx.commit())

  match found:
      None => print('nothing to do')
      tx: Transaction => finish(tx)
  ```

- **A type that nothing ends**, such as `string`, `Task`, or the `Child` of
  [`std.system.process`](../std/system/process.md). There is no method to remind you of.

## End it on every path

```sigil
linear let tx = bank.begin()
if ready:
    tx.commit()
print('next')
# error[E0394]: `tx` is not finished when `ready` is false
```

`try` can leave the function, so it is an error while a `linear` variable is open:

```sigil
linear let tx = bank.begin()
try tx.add('ana', -70)
# error[E0394]: `tx` is not finished when this `try` leaves the function
```

Put the steps that can fail in a function of their own, and end the transaction in
the one that owns it:

```sigil
fn move_money(tx: Transaction) -> Result[None, BankError]:
    try tx.add('ana', -70)
    try tx.add('bia', 70)
    return Ok(None)

fn transfer(bank: Bank) -> string:
    linear let tx = bank.begin()
    return match move_money(tx):
        Ok(_) => tx.commit()
        Err(reason) => tx.rollback(reason)
```

A `finally` that ends the variable works too: it runs on every path out of its `try`.

## Do not use it after the end

```sigil
affine let file = try fs.create('out.txt')
try file.write('text')
try file.close()
return file.write('more')
# error[E0395]: `file` was finished by `close` above
```

`affine` allows `try`, and it allows a path that never closes: the file then closes
itself.

## What such a variable cannot do

- Have a copy: `clone(tx)` is an error.
- Have a second name: `let other = tx` is an error, and so is a pattern that names it,
  as in `match (tx, 1)`.
- End while a call waits for it: `work(tx, tx.commit())`.
- End in a call that runs once for each member of a
  [junction](../03-advanced/04-junctions.md): `tx.commit(any(1, 2))`. Evaluate the
  junction first, or loop over its values, and then end the variable once.
- Get another value: no `:=` or `+=`.
- End inside a loop that can run again, when it was declared outside the loop.
- Be used in a lambda, a local function, or a handler.
- Be a module variable, a parameter, or a field. The words go only on `let` and
  `const`.
- Be used after a call that performs an [effect](01-effects.md): a handler may run
  the rest of the function twice. A handler that performs an effect itself counts too,
  and so does a parameter default that performs, when the call leaves it out.
- End in an `async` call that has no `await` or `spawn`, since that call has not run.

The check follows the variable inside one function. It does not see other names that
the value already had, or what an ordinary function does with it.

[Previous: Pure functions](12-pure-functions.md) | [Expert](README.md) | Next: [Contracts](14-contracts.md)

Designed in: [SEP-025: Linear and Affine Values](../../proposals/025-linear-types.md).
