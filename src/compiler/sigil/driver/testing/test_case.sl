# One result of `sigil test`: a test, a property, or a row of a table.
from property_cache import FailureFile
from test_report import TestOutcome

# An explicit case that runs before the generated ones, in the test that draws nothing.
export record Trial:
    environment: map[string, string]
    place: string
    inputs: string

export class ScheduledCase:
    pub program: string
    pub filename: string
    pub written: string
    pub name: string
    pub index: int64
    pub parameterized: bool
    pub failures: FailureFile
    pub candidates: list[list[int64]]
    # What selects the row in the program, and the explicit cases of the row.
    pub environment: map[string, string] = {}
    pub trials: list[Trial] = []
    pub explicit: int64 = 0
    # The values of the row, for the report of a failure.
    pub inputs: string = ''
    # The values of the row that a solver can bind, by parameter, and why it cannot bind the others.
    pub bound: map[string, int64] = {}
    pub unbound: string = ''
    # A labelled row draws from a stream of its own.
    pub stream: bool = false
    # Discovery failed: nothing runs.
    pub failed: Option[TestOutcome] = None

    fn new(program: string, filename: string, written: string, name: string, index: int64, parameterized: bool,
           failures: FailureFile, candidates: list[list[int64]]):
        self.program = program
        self.filename = filename
        self.written = written
        self.name = name
        self.index = index
        self.parameterized = parameterized
        self.failures = failures
        self.candidates = candidates
