# Linear and affine variables

class Ticket:
    pub seat: string

    fn new(seat: string):
        self.seat = seat

    @finishes
    pub fn redeem(self) -> None:
        print(`seat {self.seat}`)

fn main() -> None:
    # `linear`: must be finished on every path, and once.
    linear let ticket = Ticket('A1')
    ticket.redeem()
    # `affine`: at most once. This one is never used.
    affine let spare = Ticket('B2')
    print(ticket.seat)  # error: `ticket` was finished by `redeem`
