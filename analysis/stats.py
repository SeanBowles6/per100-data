"""Small, tested statistics helpers: rates, confidence intervals, rate ratios."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

Z95 = 1.959964


@dataclass
class Rate:
    events: int
    n: int
    rate: float
    lo: float
    hi: float

    def per(self, scale: float) -> dict:
        return {"events": self.events, "n": self.n, "rate": self.rate * scale,
                "lo": self.lo * scale, "hi": self.hi * scale}


def wilson(events: int, n: int, z: float = Z95) -> Rate:
    """Proportion with a Wilson score 95% interval (good for small and rare counts)."""
    if n == 0:
        return Rate(events, n, math.nan, math.nan, math.nan)
    p = events / n
    denom = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
    return Rate(events, n, p, max(0.0, centre - half), min(1.0, centre + half))


@dataclass
class Ratio:
    ratio: float
    lo: float
    hi: float

    def as_dict(self) -> dict:
        return asdict(self)


def rate_ratio(e1: int, n1: int, e0: int, n0: int, z: float = Z95) -> Ratio:
    """Risk ratio of group 1 vs group 0 with a log-scale (Katz) 95% interval."""
    if min(e1, e0) == 0:
        return Ratio(math.nan, math.nan, math.nan)
    rr = (e1 / n1) / (e0 / n0)
    se = math.sqrt(1 / e1 - 1 / n1 + 1 / e0 - 1 / n0)
    return Ratio(rr, rr * math.exp(-z * se), rr * math.exp(z * se))


def diff_vs_expected(actual: list[int], expected: list[float], z: float = Z95) -> dict:
    """Observed win rate minus model-expected win rate, with a normal-approximation 95% CI
    whose variance is sum p(1-p) / n^2 (the outcomes are independent Bernoulli(p))."""
    n = len(actual)
    obs, exp = sum(actual) / n, sum(expected) / n
    se = math.sqrt(sum(p * (1 - p) for p in expected)) / n
    return {"n": n, "observed": obs, "expected": exp, "diff": obs - exp,
            "lo": obs - exp - z * se, "hi": obs - exp + z * se}


def mantel_haenszel_rr(strata: list[tuple[int, int, int, int]], z: float = Z95) -> Ratio:
    """Mantel-Haenszel risk ratio across strata, with the Greenland-Robins (1985) variance.

    Each stratum is (events_exposed, n_exposed, events_unexposed, n_unexposed). Strata
    with no exposed or no unexposed units carry no information and are skipped.
    """
    num = den = var_num = 0.0
    for a, n1, b, n0 in strata:
        if n1 == 0 or n0 == 0:
            continue
        N = n1 + n0
        num += a * n0 / N
        den += b * n1 / N
        var_num += (n1 * n0 * (a + b) - a * b * N) / N**2
    if num == 0 or den == 0:
        return Ratio(math.nan, math.nan, math.nan)
    rr = num / den
    se = math.sqrt(var_num / (num * den))
    return Ratio(rr, rr * math.exp(-z * se), rr * math.exp(z * se))
