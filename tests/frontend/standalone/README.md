# Standalone compiler smoke tests

The runner checks exit status and output from runnable and invalid programs. The overflow fixture uses the Linux CLI convention of 128 plus the terminating signal number.

Run from the repository root with a native compiler and its runtime archive.

```sh
sigil_native=/absolute/path/to/sigil
scratch=$(mktemp -d)
"$sigil_native" build --optimize --build-dir "$scratch/runner" tests/frontend/standalone/runner.sl
timeout 60 "$scratch/runner/runner" "$sigil_native" "$PWD/tests/frontend/standalone/cases" "$scratch/programs"
```

The runner also accepts the Python reference CLI during the transition. The complete parity suite remains in the Python tests during the port.

`diagnostic_cases.sl` checks ordered diagnostic codes through `sigil check --format=json`.
The GADT fixture captures the Python reference expectations from
`tests/analyzer/enums/test_gadts.py` and `test_gadt_structure.py`, including cases that must be accepted.

```sh
mkdir "$scratch/diagnostics"
"$sigil_native" build --build-dir "$scratch/runner" tests/frontend/standalone/diagnostic_cases.sl
"$scratch/runner/diagnostic_cases" "$sigil_native" tests/frontend/standalone/cases/gadt-diagnostics.json "$scratch/diagnostics"
```

The native test command runs plain, async and property tests declared in Sigil.
To run the maintained property fixtures with a reproducible seed:

```sh
"$sigil_native" test --seed 466 --cases 100 tests/properties
```

The runner supports directory discovery, filtering, per-test process isolation,
timeouts and JSON reporting. See `sigil test --help` for its options.
