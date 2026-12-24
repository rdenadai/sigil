"""Which functions have a complete proof, so that the calls of lemmas can rest on them."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from src.verification.conditions import Conditions, Key
from src.verification.program import Program, Source, Subject

MAY_NOT_END = "it may not end"


@dataclass(slots=True)
class Checked:
    """What the solver said of a function."""

    subject: Subject
    # None when a part of the function has no translation.
    found: Conditions | None
    findings: list[Any]
    refused: set[Key] = field(default_factory=set)
    # What the calls of lemmas in it need a complete proof of.
    rests: frozenset[Source] = frozenset()
    # The functions that it took for proven, of those that matter to it.
    believed: frozenset[Source] = frozenset()


class Proofs:
    """The functions with a complete proof: everything in them holds, they end, and so do those that they rest on.

    A proof can rest on a lemma, and a lemma on the contracts of functions. So all of them count as proven at first,
    and each one without a proof takes away what rests on it, until nothing changes. No proof goes round in a circle,
    because functions that call each other without a `decreases` never count.
    """

    def __init__(self, program: Program, check: Callable[[str, Subject, frozenset[Source]], Checked]) -> None:
        self._program = program
        self._check = check
        self.proven: frozenset[Source] = frozenset()
        # By the identity of the declaration, because `main` and code outside of functions have no name to call.
        self.checked: dict[int, Checked] = {}

    def settle(self, chosen: list[tuple[str, Subject]], others: list[tuple[str, Subject]]) -> None:
        """Verify what is `chosen`, and those of the `others` on which the calls of lemmas rest."""
        known = {
            self._program.source_of(item.node): (module, item) for module, item in [*chosen, *others] if item.symbol
        }
        wanted = {id(item.node): (module, item) for module, item in chosen}
        self.proven = frozenset(
            source for source, (_, item) in known.items() if not self._program.may_not_end(item.node)
        )
        while True:
            for place, (module, subject) in wanted.items():
                old = self.checked.get(place)
                if old is None or old.believed != old.rests & self.proven:
                    self.checked[place] = new = self._check(module, subject, self.proven)
                    new.believed = new.rests & self.proven
            rests: set[Source] = set()
            for item in self.checked.values():
                rests |= item.rests
            reached = {id(known[source][1].node): known[source] for source in self._reached(rests, known)}
            if not reached.keys() <= wanted.keys():
                wanted |= reached
                continue
            before, self.proven = self.proven, self._still_proven()
            if not rests & (before - self.proven):
                self.proven &= self._checked().keys()
                return

    def _reached(self, rests: set[Source], known: dict[Source, tuple[str, Subject]]) -> set[Source]:
        """What has to be verified so that the calls of lemmas can give a fact."""
        found: set[Source] = set()
        pending = list(rests)
        while pending:
            source = pending.pop()
            if source in found or source not in known:
                continue
            found.add(source)
            item = self.checked.get(id(known[source][1].node))
            if item is not None and item.found is not None:
                pending.extend(item.found.uses)
        return found

    def _checked(self) -> dict[Source, Checked]:
        return {
            self._program.source_of(item.subject.node): item for item in self.checked.values() if item.subject.symbol
        }

    def _still_proven(self) -> frozenset[Source]:
        """Take away what has no complete proof, and what rests on it.

        A function that fails stays for now when it believed in one that goes: what that one says can be the reason,
        and it is verified again without it.
        """
        checked = self._checked()
        failed = {
            source for source, item in checked.items() if item.found is None or item.findings or item.found.partial
        }
        waiting = {source for source in failed if checked[source].believed}
        while True:
            proven = set(self.proven - (failed - waiting))
            while lost := [
                source
                for source in proven & checked.keys()
                if (found := checked[source].found) is not None and not found.uses <= proven
            ]:
                proven.difference_update(lost)
            if waiting == (still := {source for source in waiting if not checked[source].believed <= proven}):
                return frozenset(proven)
            waiting = still

    def doubt(self, item: Checked) -> str | None:
        """Why the calls of a lemma give no fact, when no other finding says so."""
        node = item.subject.node
        if item.subject.symbol is None or not node.value.is_lemma or item.found is None:
            return None
        if self._program.source_of(node) in self.proven:
            return None
        if item.found.partial or self._program.may_not_end(node):
            return MAY_NOT_END
        if item.findings:
            return None
        others = sorted(name for module, name in item.found.uses if (module, name) not in self.proven)
        return f"it rests on {' and '.join(map(repr, others))}, which has no complete proof"


__all__ = ["MAY_NOT_END", "Checked", "Proofs"]
