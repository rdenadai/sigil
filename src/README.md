# Source layout

## The compiler and what it uses

| Path | What it is |
|---|---|
| [`compiler/`](compiler/) | the compiler of the language, written in Sigil, and the [bootstrap](compiler/bootstrap/README.md) scripts |
| [`runtime/`](runtime/) | the C runtime that every program links |
| [`std/`](std/) | the standard library, written in Sigil |
| [`parser/sigil.ebnf`](parser/sigil.ebnf) | the grammar of the language, which is normative |

## The Python compiler

The other folders and the `.py` files are the compiler written in Python. It is the historical reference and stage zero
of the bootstrap, and the tests still use it. It gets no new features.

It will be removed when the tests that are in Python have been ported to Sigil. The grammar then moves to `grammar/`,
and `src/` keeps only `compiler/`, `runtime/`, `std/` and `grammar/`.
