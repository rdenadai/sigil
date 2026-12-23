# Linear and affine variables

class Ticket:
    pub seat: string

    fn new(seat: string):
        self.seat = seat

@finishes(ticket)
fn redeem(ticket: Ticket) -> None:
    print(`seat {ticket.seat}`)

fn main() -> None:
    # `linear`: must be finished on every path, and once.
    linear let ticket = Ticket('A1')
    redeem(ticket)
    # `affine`: at most once. This one is never used.
    affine let spare = Ticket('B2')
    print(ticket.seat)  # error: `ticket` was finished by `redeem`
