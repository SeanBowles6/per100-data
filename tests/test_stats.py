import math

import pytest

from analysis.stats import diff_vs_expected, rate_ratio, wilson


def test_wilson_matches_known_values():
    # 10/100: Wilson 95% CI is (0.0552, 0.1744) (Agresti & Coull 1998, Table).
    r = wilson(10, 100)
    assert r.rate == 0.1
    assert (r.lo, r.hi) == pytest.approx((0.0552, 0.1744), abs=1e-4)
    assert wilson(0, 50).lo == 0 and wilson(0, 50).hi > 0


def test_rate_ratio():
    rr = rate_ratio(20, 1000, 10, 1000)
    assert rr.ratio == pytest.approx(2.0)
    assert rr.lo < 2 < rr.hi
    # se = sqrt(1/20 - 1/1000 + 1/10 - 1/1000)
    se = math.sqrt(1 / 20 - 1 / 1000 + 1 / 10 - 1 / 1000)
    assert rr.hi == pytest.approx(2 * math.exp(1.959964 * se))
    assert math.isnan(rate_ratio(0, 10, 3, 10).ratio)


def test_diff_vs_expected():
    d = diff_vs_expected([1, 0, 1, 1], [0.5, 0.5, 0.5, 0.5])
    assert d["observed"] == 0.75 and d["expected"] == 0.5 and d["diff"] == 0.25
    assert d["lo"] == pytest.approx(0.25 - 1.959964 * 0.25)


def test_mantel_haenszel_single_stratum_equals_crude():
    from analysis.stats import mantel_haenszel_rr

    mh, crude = mantel_haenszel_rr([(20, 1000, 10, 1000)]), rate_ratio(20, 1000, 10, 1000)
    assert (mh.ratio, mh.lo, mh.hi) == pytest.approx((crude.ratio, crude.lo, crude.hi))


def test_mantel_haenszel_removes_confounding():
    # Exposure is common in the high-risk stratum, so the crude RR is inflated; within each
    # stratum the RR is exactly 1, and the MH estimate recovers that.
    from analysis.stats import mantel_haenszel_rr

    strata = [(90, 900, 10, 100), (1, 100, 9, 900)]  # (a, n1, b, n0)
    crude = rate_ratio(91, 1000, 19, 1000).ratio
    assert crude > 4
    assert mantel_haenszel_rr(strata).ratio == pytest.approx(1.0)
