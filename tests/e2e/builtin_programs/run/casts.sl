fn main() -> None:
    let yes = true
    print(int8(yes), int32(yes), int64(false), byte(yes), float(yes), float32(false), float64(yes))
    let code: int32 = 233
    print(char(code), char(byte(65)), char(int8(97)), char(int64(128512)), char('z'))
    print(complex('1+2i'), complex('1e-05-2.5i'), complex('-inf+nani'), complex(string(complex(1e300, -0.0))))
    print(complex.parse('3-4i'), complex.parse('3'), complex.parse('1+-2i'))
    let wide: int64 = 100
    print(int8(wide), int32(wide), int8(-128), int32(int64(-2147483648)), int8(byte(127)))
