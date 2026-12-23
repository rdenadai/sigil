# A collection holds the object itself, not a copy.

class Task:
    pub title: string
    pub done: bool = false
    pub steps: list[Task] = []

    fn new(title: string):
        self.title = title

    pub fn finish(self) -> None:
        self.done := true

    pub fn left(self) -> int32:
        let total: int32 = self.done ? 0 : 1
        for step in self.steps:
            total += step.left()
        return total

fn main() -> None:
    let paint = Task('paint')
    let buy = Task('buy paint')
    paint.steps.append(buy)

    let today = [paint, buy]
    let by_title: map[string, Task] = {'buy': buy}
    print(today.get(1) is buy)

    # One change is visible through every collection.
    by_title.get('buy', paint).finish()
    print(today.get(1).done)
    print(paint.left())

    for task in today:
        task.finish()
    print(paint.left())
