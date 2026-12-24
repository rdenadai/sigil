# Contracts: what a function asks from its caller, what it promises back, and what every value of a record satisfies.

record Account:
    owner: string
    balance: int64 = 0
    invariant owner != ''
    invariant balance >= 0, 'an account has no debt'

# `requires` is about the arguments, and `ensures` is about `result`, the value that the function returns.
fn withdraw(account: Account, amount: int64) -> Account:
    requires amount > 0
    requires amount <= account.balance, 'the account has the money'
    ensures result.balance == account.balance - amount
    return Account { ...account, balance: account.balance - amount }

pure fn clamp(x: int32, low: int32, high: int32) -> int32:
    requires low <= high
    ensures low <= result <= high
    return min(max(x, low), high)

# An early return is a return too, so `ensures` also sees an `Err`.
fn transfer(source: Account, amount: int64) -> Result[Account, string]:
    ensures kept(source, result)
    if amount > source.balance:
        return Err(`{source.owner} has only {source.balance}`)
    return Ok(withdraw(source, amount))

# A clause can call any pure function.
pure fn kept(before: Account, after: Result[Account, string]) -> bool:
    return match after:
        Ok(account) => account.owner == before.owner
        Err(_) => true

abstract class Queue:
    items: list[string] = []

    pub fn size(self) -> int64:
        return len(self.items)

    # Every class that overrides `push` keeps this contract.
    pub fn push(self, item: string) -> int64:
        requires item != ''
        ensures result == self.size()
        pass

class Unique(Queue):
    # The override can promise more, but not ask for more.
    pub override fn push(self, item: string) -> int64:
        ensures self.items.contains(item)
        if not self.items.contains(item):
            self.items.append(item)
        return self.size()

fn main() -> None:
    let account = Account { owner: 'ana', balance: 100 }
    print(withdraw(account, 30))
    print(transfer(account, 40))
    print(transfer(account, 400))
    print(clamp(12, 0, 9))
    let queue: Queue = Unique()
    queue.push('first')
    print(queue.push('first'))
