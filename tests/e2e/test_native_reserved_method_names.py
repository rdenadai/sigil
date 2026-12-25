"""Methods whose name is a reserved word.

Coverage program: docs/examples/02-intermediate/30-regular-expressions.sl.
"""

from pathlib import Path

from src.lexer.rules import KEYWORD_LEXEMES, TYPE_LEXEMES
from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = E2E_SKIP

WORDS = sorted(word for word in KEYWORD_LEXEMES | TYPE_LEXEMES if word.islower() and word not in {"self", "super"})


def test_every_reserved_word_can_name_a_method(tmp_path: Path) -> None:
    signatures = "".join(f"    fn {word}(self) -> int64\n" for word in WORDS)
    methods = "".join(f"    pub fn {word}(self) -> int64:\n        return {n}\n" for n, word in enumerate(WORDS))
    calls = " + ".join(f"named.{word}()" for word in WORDS)
    source = f"""
protocol Named:
{signatures}
class Words:
    name: string = 'words'

{methods}
fn by_protocol(named: Named) -> int64:
    return {calls}

fn by_type[N: Named](named: N) -> int64:
    return {calls}

fn main() -> None:
    let named = Words()
    print({calls})
    print(by_protocol(named))
    print(by_type(named))
"""
    total = sum(range(len(WORDS)))
    run_with_asan(tmp_path, source, f"{total}\n" * 3)


def test_the_words_keep_their_meaning_in_a_class(tmp_path: Path) -> None:
    source = """
class Tool:
    size: int64 = 2

    pub fn handle(self, x: int64) -> int64:
        return match x:
            1 => self.match(x)
            _ => 0

    pub fn match(self, x: int64) -> int64:
        if x > 5:
            return self.size
        return x + 1

    pub static fn if() -> int64:
        return 3

    pub async fn await(self) -> int64:
        return self.size

class Other(Tool):
    pub override fn match(self, x: int64) -> int64:
        return super.match(x) * 10

async fn main() -> None:
    let tool: Option[Tool] = Tool()
    print(tool?.match(9))
    print(Other().handle(1))
    print(Tool.if())
    print(await Other().await())
"""
    run_with_asan(tmp_path, source, "2\n20\n3\n2\n")
