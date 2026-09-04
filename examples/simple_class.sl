class Person:
    # attribute: type = default value
    pub name: string = 'Rodolfo'
    pub age: int32 = 40

    # method
    fn new(name: string, age: int32) -> Person:
        self.name = name
        self.age = age

    pub fn birthday():
        self.age++
