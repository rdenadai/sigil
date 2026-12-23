# Linear and affine variables: the compiler checks how a value is used up

import std.fs as fs
from std.io import IoError

record BankError:
    message: string

class Bank:
    pub balances: map[string, int64]

    fn new(balances: map[string, int64]):
        self.balances = balances

    pub fn begin(self) -> Transaction:
        return Transaction(self)

# An ordinary class. It only says which methods end a transaction.
class Transaction:
    bank: Bank
    changes: map[string, int64] = {}

    fn new(bank: Bank):
        self.bank = bank

    pub fn add(self, name: string, amount: int64) -> Result[None, BankError]:
        let balance = self.bank.balances.get(name, 0) + self.changes.get(name, 0)
        if balance + amount < 0:
            return Err(BankError { message: `{name} has only {balance}` })
        self.changes.set(name, self.changes.get(name, 0) + amount)
        return Ok(None)

    @finishes
    pub fn commit(self) -> string:
        for name in self.changes.keys():
            let balance = self.bank.balances.get(name, 0)
            self.bank.balances.set(name, balance + self.changes.get(name, 0))
        return 'done'

    @finishes
    pub fn rollback(self, reason: BankError) -> string:
        return `cancelled: {reason.message}`

# Uses the transaction. `try` is free here: this function does not have to end it.
fn move_money(tx: Transaction, source: string, target: string, amount: int64) -> Result[None, BankError]:
    try tx.add(source, -amount)
    try tx.add(target, amount)
    return Ok(None)

# `linear`: every path ends the transaction, once. Without the call to `rollback`,
# or with a `try` before the `match`, this function does not compile.
fn transfer(bank: Bank, source: string, target: string, amount: int64) -> string:
    linear let tx = bank.begin()
    return match move_money(tx, source, target, amount):
        Ok(_) => tx.commit()
        Err(reason) => tx.rollback(reason)

# `affine`: the file may be forgotten, since it closes itself, but not used after `close`.
fn save(path: string, lines: list[string]) -> Result[None, IoError]:
    affine let file = try fs.create(path)
    for line in lines:
        try file.write_line(line)
    return file.close()

# A function names the parameter that it finishes.
@finishes(names)
fn announce(names: list[string]) -> None:
    print(`{names.len()} names`)

fn main() -> Result[None, IoError]:
    let bank = Bank({'ana': 100, 'bia': 20})
    let report = [transfer(bank, 'ana', 'bia', 70), transfer(bank, 'ana', 'bia', 70)]
    print(report)
    print(bank.balances)

    let path = 'example-report.txt'
    try save(path, report)
    print(try fs.read_text(path))
    try fs.remove(path)

    linear let names = ['ana', 'bia']
    names.append('caio')
    announce(names)
    return Ok(None)
