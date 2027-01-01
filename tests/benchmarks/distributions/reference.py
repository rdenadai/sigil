"""Distribution functions from the Python standard library alone, as references that share no code with Sigil."""

from __future__ import annotations

import math
from collections.abc import Callable
from decimal import Decimal, getcontext
from statistics import NormalDist

NORMAL = NormalDist()
Cdf = Callable[[float], float]


def gamma_p(a: float, x: float) -> float:
    """The regularized lower incomplete gamma function: a series below a + 1, a continued fraction above."""
    if x <= 0.0:
        return 0.0
    front = math.exp(a * math.log(x) - x - math.lgamma(a))
    if x < a + 1.0:
        term = total = 1.0 / a
        step = a
        while term > total * 1e-16:
            step += 1.0
            term *= x / step
            total += term
        return total * front
    b = x + 1.0 - a
    c, d = 1e300, 1.0 / b
    h = d
    for i in range(1, 100_000):
        an = -i * (i - a)
        b += 2.0
        d = 1.0 / ((an * d + b) or 1e-300)
        c = (b + an / c) or 1e-300
        h *= d * c
        if abs(d * c - 1.0) < 1e-15:
            break
    return 1.0 - front * h


def _beta_fraction(a: float, b: float, x: float) -> float:
    c, d = 1.0, 1.0 / ((1.0 - (a + b) * x / (a + 1.0)) or 1e-300)
    h = d
    for m in range(1, 100_000):
        for numerator in (
            m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
            -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1)),
        ):
            d = 1.0 / ((1.0 + numerator * d) or 1e-300)
            c = (1.0 + numerator / c) or 1e-300
            h *= d * c
        if abs(d * c - 1.0) < 1e-15:
            break
    return h


def beta_i(a: float, b: float, x: float) -> float:
    """The regularized incomplete beta function."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _beta_fraction(a, b, x) / a
    return 1.0 - front * _beta_fraction(b, a, 1.0 - x) / b


def triangular_cdf(low: float, mode: float, high: float) -> Cdf:
    def cdf(x: float) -> float:
        if x <= low:
            return 0.0
        if x >= high:
            return 1.0
        if x <= mode and mode > low:
            return ((x - low) / (high - low)) * ((x - low) / (mode - low))
        return 1.0 - ((high - x) / (high - low)) * ((high - x) / (high - mode))

    return cdf


def kolmogorov_p(distance: float, count: int) -> float:
    """The asymptotic chance of a Kolmogorov-Smirnov distance this large."""
    root = math.sqrt(count)
    x = (root + 0.12 + 0.11 / root) * distance
    if x < 0.3:
        return 1.0
    return max(0.0, min(1.0, 2.0 * sum((-1) ** (k - 1) * math.exp(-2.0 * k * k * x * x) for k in range(1, 101))))


def chi_square_p(value: float, freedom: int) -> float:
    return 1.0 - gamma_p(freedom / 2.0, value / 2.0)


def log_factorial(n: int) -> Decimal:
    """log(n!) to about 40 digits."""
    getcontext().prec = 60
    if n < 2000:
        return Decimal(math.factorial(n)).ln()
    x = Decimal(n)
    two_pi = 2 * Decimal("3.141592653589793238462643383279502884197169399375105820974944")
    series = 1 / (12 * x) - 1 / (360 * x**3) + 1 / (1260 * x**5) - 1 / (1680 * x**7) + 1 / (1188 * x**9)
    return (x + Decimal("0.5")) * x.ln() - x + two_pi.ln() / 2 + series


def log_poisson(k: int, mu: float) -> float:
    getcontext().prec = 60
    return float(k * Decimal(mu).ln() - Decimal(mu) - log_factorial(k))


def log_binomial(k: int, n: int, p: float) -> float:
    getcontext().prec = 60
    choose = log_factorial(n) - log_factorial(k) - log_factorial(n - k)
    return float(choose + k * Decimal(p).ln() + (n - k) * (1 - Decimal(p)).ln())
