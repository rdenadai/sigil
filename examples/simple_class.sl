class Person:
    pub name: string = 'Rodolfo'
    pub age: int32 = 40

    fn new(name: string, age: int32) -> Person:
        self.name = name
        self.age = age

    pub fn birthday() -> none:
        let next_age: int32 = 41
