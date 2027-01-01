# One entry for the programs that call a method by its name.

from continuous import normal, lognormal, exponential, weibull, pareto, triangular
from discrete import geometric, poisson, binomial
from errors import DistributionError
from gamma import gamma, beta
from stream import Stream

export record Value:
    whole: bool
    integer: int64
    real: float64

fn real(value: float64) -> Value:
    return Value { whole: false, integer: 0, real: value }

fn whole(value: int64) -> Value:
    return Value { whole: true, integer: value, real: 0.0 }

# `reals` are the float parameters of the method, in the order of the SEP. `trials` is for binomial.
export fn call(stream: Stream, method: string, reals: list[float64], trials: int64) -> Result[Value, DistributionError]:
    if method == 'normal':
        return Ok(real(try normal(stream, reals.get(0), reals.get(1))))
    if method == 'lognormal':
        return Ok(real(try lognormal(stream, reals.get(0), reals.get(1))))
    if method == 'exponential':
        return Ok(real(try exponential(stream, reals.get(0))))
    if method == 'weibull':
        return Ok(real(try weibull(stream, reals.get(0), reals.get(1))))
    if method == 'pareto':
        return Ok(real(try pareto(stream, reals.get(0), reals.get(1))))
    if method == 'triangular':
        return Ok(real(try triangular(stream, reals.get(0), reals.get(1), reals.get(2))))
    if method == 'gamma':
        return Ok(real(try gamma(stream, reals.get(0), reals.get(1))))
    if method == 'beta':
        return Ok(real(try beta(stream, reals.get(0), reals.get(1))))
    if method == 'geometric':
        return Ok(whole(try geometric(stream, reals.get(0))))
    if method == 'poisson':
        return Ok(whole(try poisson(stream, reals.get(0))))
    if method == 'binomial':
        return Ok(whole(try binomial(stream, trials, reals.get(0))))
    assert(false)
    return Ok(whole(0))
