fn trace(prefix: string) -> Callable[Callable[int32, int32], Callable[int32, int32]]:
    fn decorate(operation: Callable[int32, int32]) -> Callable[int32, int32]:
        print(prefix)
        return operation
    return decorate

fn register(service: ClassValue[Service]) -> ClassValue[Service]:
    print('registered')
    return service

@trace('called')
fn process(value: int32) -> int32:
    return value + 1

@register
class Service:
    name: string = 'default'

fn main() -> None:
    let result: int32 = process(41)
    let service: Service = Service()
    print(result)
    print(service.name)
