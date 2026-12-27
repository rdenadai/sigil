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

The experimental native `sigil test file.sl` command runs the named test declarations without parameters in a source file. It builds separate programs so an assertion failure in one test still allows the remaining tests to run. Property generators, directory discovery, test timeouts and the full Python runner's reporting are still pending.
