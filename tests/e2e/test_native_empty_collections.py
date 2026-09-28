from textwrap import dedent

from tests.e2e.native_harness import E2E_SKIP, run_program


@E2E_SKIP
def test_empty_annotated_map_get_returns_fallback(tmp_path) -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: map[string, int32] = {}
            print(values.get('missing', 42))
        """
    )

    result = run_program(tmp_path, source, capture_native_output=True)

    assert result.stdout == "42\n"
    assert result.returncode == 0


@E2E_SKIP
def test_empty_annotated_set_is_constructed(tmp_path) -> None:
    source = dedent(
        """
        fn main() -> None:
            let values: set[int32] = {}
            print(values.len())
        """
    )

    result = run_program(tmp_path, source, capture_native_output=True)

    assert result.stdout == "0\n"
    assert result.returncode == 0
