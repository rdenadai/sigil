fn with_cleanup(value: int32) -> int32:
    ...
    try:
        return value + 1
    finally:
        ...

test 'standalone ellipses leave control flow unchanged':
    assert_eq(with_cleanup(1), 2)
