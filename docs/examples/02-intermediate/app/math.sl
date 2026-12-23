module app.math

export fn double(value: int32) -> int32:
    return value * 2

export record Fraction:
    top: int32
    bottom: int32
