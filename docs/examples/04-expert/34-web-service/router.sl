# Finds the function for a request.
import std.http as http
import std.log as log
import std.time as time
from std.http import Request, Response

# The values of the parts such as `:id`, or None for another path
fn match_path(wanted: list[string], given: list[string]) -> Option[map[string, string]]:
    if wanted.len() != given.len():
        return None
    let found: map[string, string] = {}
    for place, part in wanted:
        if part.starts_with(':'):
            found.set(part.replace(':', ''), given.get(place))
        else if part != given.get(place):
            return None
    return found

export class Router:
    routes: map[string, Callable[Request, map[string, string], Task[Result[Response, Error]]]] = {}

    # `route` is a method and a path, as in 'GET /notes/:id'. The handler also gets the parts with a name.
    pub fn on(self, route: string, handler: Callable[Request, map[string, string], Task[Result[Response, Error]]]) -> None:
        self.routes.set(route, handler)

    # Each request has five seconds, and one line in the log.
    pub async fn answer(self, request: Request) -> Result[Response, Error]:
        let started = time.monotonic()
        let answer: Result[Response, Error] = match await time.timeout(self.find(request), time.seconds(5)):
            Ok(result) => result
            Err(_) => Ok(http.text('too slow', status=503))
        let status = match answer:
            Ok(found) => found.status
            Err(_) => 500  # or 400 or 413, when the body was wrong
        let took = started.elapsed().milliseconds()
        log.info('request', {'method': request.method, 'path': request.path(), 'status': status, 'ms': took})
        return answer

    async fn find(self, request: Request) -> Result[Response, Error]:
        for route in iter(self.routes):
            let words = route.key.split(' ')
            let parts = match_path(words.get(1).split('/'), request.path().split('/'))
            if parts is map[string, string] and words.get(0) == request.method:
                let handler = route.value
                return await handler(request, parts)
        return Ok(http.text('not found', status=404))
