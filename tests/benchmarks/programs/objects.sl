# Objects in a list: method calls that write to fields, and an object that is made and dropped in each step.

import std.system.env as env

class Account:
    pub balance: int64
    pub moves: int64 = 0

    fn new(balance: int64):
        self.balance = balance

    pub fn move(self, step: Step) -> None:
        self.balance := (self.balance + step.amount) % 1000003
        self.moves += 1

class Step:
    pub amount: int64

    fn new(amount: int64):
        self.amount = amount

fn main() -> None:
    let rounds = int32(env.args().get(0))
    let accounts: list[Account] = []
    for i in 0..1000:
        accounts.append(Account(int64(i)))
    for round in 0..rounds:
        for account in accounts:
            account.move(Step(int64(round) + account.moves))
    let checksum: int64 = 0
    for account in accounts:
        checksum := (checksum * 31 + account.balance + account.moves) % 1000000007
    print(checksum)
