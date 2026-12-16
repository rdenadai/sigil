from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@pytest.mark.parametrize(
    "value",
    (
        "byte(5)",
        "int8(5)",
        "int32(5)",
        "int64(5)",
        "float32(5.0)",
        "float64(5.0)",
        "complex(5.0, 0.0)",
    ),
)
@E2E_SKIP
def test_native_compiler_coerces_junction_field_values_to_complex(tmp_path: Path, value: str) -> None:
    result = run_program(
        tmp_path,
        f"""class Box:
    value: complex = complex(0.0, 0.0)

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    boxes.value := {value}
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, true)\n"


@E2E_SKIP
def test_native_compiler_preserves_complex_fields_after_junction_read(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(5.0, 0.0)

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    let copied: any[complex] = boxes.value
    print(copied)
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(5+0i, 5+0i)\nany(true, true)\n"


@E2E_SKIP
def test_native_compiler_keeps_complex_junction_field_alive_after_writer_returns(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(0.0, 0.0)

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn write_value(boxes: any[Box]) -> int32:
    boxes.value := int32(5)
    return 0

fn make_boxes() -> any[Box]:
    let boxes: any[Box] = any(Box(), Box())
    write_value(boxes)
    return boxes

fn main() -> None:
    let boxes: any[Box] = make_boxes()
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, true)\n"


@E2E_SKIP
def test_native_compiler_keeps_default_complex_class_field_alive(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(5.0, 0.0)

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn make_box() -> Box:
    return Box()

fn main() -> None:
    let boxes: any[Box] = any(make_box(), make_box())
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, true)\n"


@E2E_SKIP
def test_native_compiler_keeps_explicit_constructor_complex_field_alive(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(0.0, 0.0)

    fn new() -> Box:
        self.value := complex(5.0, 0.0)
        return self

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn make_box() -> Box:
    return Box()

fn main() -> None:
    let boxes: any[Box] = any(make_box(), make_box())
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, true)\n"


@pytest.mark.parametrize(
    "value",
    (
        "byte(5)",
        "int8(5)",
        "int32(5)",
        "int64(5)",
        "float32(5.0)",
        "float64(5.0)",
        "complex(5.0, 0.0)",
    ),
)
@E2E_SKIP
def test_native_compiler_keeps_assigned_complex_class_field_alive(tmp_path: Path, value: str) -> None:
    result = run_program(
        tmp_path,
        f"""class Box:
    value: complex = complex(0.0, 0.0)

    pub fn is_five(self) -> bool:
        return self.value == complex(5.0, 0.0)

fn write_value(box: Box) -> int32:
    box.value := {value}
    return 0

fn main() -> None:
    let box: Box = Box()
    write_value(box)
    print(box.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_preserves_complex_field_assignment_result(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(5.0, 0.0)

fn main() -> None:
    let box: Box = Box()
    let assigned: complex = (box.value := box.value)
    box.value := complex(9.0, 0.0)
    print(assigned == complex(5.0, 0.0))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_keeps_option_complex_junction_field_alive(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: Option[complex]

    pub fn is_five(self) -> bool:
        let expected: Option[complex] = complex(5.0, 0.0)
        return self.value == expected

fn write_value(boxes: any[Box]) -> int32:
    boxes.value := int32(5)
    return 0

fn make_boxes() -> any[Box]:
    let boxes: any[Box] = any(Box(), Box())
    write_value(boxes)
    return boxes

fn main() -> None:
    let boxes: any[Box] = make_boxes()
    print(boxes.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, true)\n"


@E2E_SKIP
def test_native_compiler_keeps_assigned_option_complex_field_alive(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: Option[complex]

    pub fn is_five(self) -> bool:
        let expected: Option[complex] = complex(5.0, 0.0)
        return self.value == expected

fn write_value(box: Box) -> int32:
    box.value := int32(5)
    return 0

fn main() -> None:
    let box: Box = Box()
    write_value(box)
    print(box.is_five())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"
