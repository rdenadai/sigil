# The parts of an expression run from left to right. Each part gives the value
# that its variable holds at that moment, also when a later part replaces it.
let current: string = 'draft'

fn publish(version: int32) -> string:
    current := `version {version}`
    return current

fn change(before: string, after: string) -> string:
    return `{before} -> {after}`

class Ticket:
    pub owner: string

    fn new(owner: string):
        self.owner = owner

    # Replaces the owner and returns the new one.
    fn assign(self, owner: string) -> string:
        self.owner := owner
        return self.owner

fn main() -> None:
    # `current` is read before `publish` replaces it.
    print(change(current, publish(1)))
    # The second part runs first here, so both parts see the new value.
    print(change(publish(2), current))
    print([current, publish(3), current])
    print(`{current}, {publish(4)}`)
    print(current == publish(5))

    let ticket = Ticket('Ana')
    print(change(ticket.owner, ticket.assign('Bia')))
