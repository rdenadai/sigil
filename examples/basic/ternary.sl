fn main():
    let a: int32 = 10
    const b: bool = a <= 5
    const c: string = a <= 5 ? 'low' : 'high'
    if b:
        print('a is less than 5')
    else:
        if a > 5:
            print('a is greater than 5')
        else:
            print('a is between 4 and 5')