import math

import numpy as np
import pandas as pd
import pytest

from tefasfon.metrics import (
    analyze_funds,
    annualized_return,
    annualized_volatility,
    compute_returns,
    cumulative_return,
    max_drawdown,
    sharpe_ratio,
)
from tefasfon.utils import METRIC_LABELS


def _prices(values, code="AAA", title="Fund A", start="2026-01-01"):
    dates = pd.bdate_range(start, periods=len(values))
    return pd.DataFrame({
        "tarih": dates,
        "fonKodu": code,
        "fonUnvan": title,
        "fiyat": values,
    })


def test_compute_returns_simple_and_log():
    df = _prices([100.0, 110.0, 99.0])
    simple = compute_returns(df)
    assert simple.tolist() == pytest.approx([0.10, -0.10])
    log = compute_returns(df, method="log")
    assert log.tolist() == pytest.approx([math.log(1.1), math.log(0.9)])


def test_compute_returns_drops_bad_and_nonpositive_prices():
    df = _prices([100.0, None, 0.0, "x", 110.0])
    rets = compute_returns(df)
    assert rets.tolist() == pytest.approx([0.10])


def test_compute_returns_sorts_by_date():
    df = _prices([100.0, 110.0, 121.0]).iloc[::-1]
    assert compute_returns(df).tolist() == pytest.approx([0.10, 0.10])


def test_compute_returns_missing_columns():
    with pytest.raises(ValueError):
        compute_returns(pd.DataFrame({"tarih": [], "price": []}))


def test_cumulative_return_matches_for_both_methods():
    df = _prices([100.0, 120.0, 90.0, 130.0])
    for method in ("simple", "log"):
        rets = compute_returns(df, method=method)
        assert cumulative_return(rets, method=method) == pytest.approx(0.30)


def test_annualized_return_one_year_of_periods():
    # 12 monthly returns compounding to +20% is a 20% annualized return.
    r = pd.Series([1.2 ** (1 / 12) - 1] * 12)
    assert annualized_return(r, periods_per_year=12) == pytest.approx(0.20)
    assert annualized_return(np.log1p(r), periods_per_year=12, method="log") == pytest.approx(0.20)


def test_annualized_volatility_scales_with_sqrt_periods():
    r = pd.Series([0.01, -0.01] * 50)
    expected = r.std(ddof=1) * math.sqrt(252)
    assert annualized_volatility(r, freq="D") == pytest.approx(expected)
    assert annualized_volatility(r, freq="W") == pytest.approx(r.std(ddof=1) * math.sqrt(52))


def test_sharpe_ratio_uses_risk_free_and_handles_zero_vol():
    r = pd.Series([0.01, -0.005] * 30)
    s0 = sharpe_ratio(r, 0.0, periods_per_year=252)
    s1 = sharpe_ratio(r, 0.30, periods_per_year=252)
    assert s1 < s0
    assert math.isnan(sharpe_ratio(pd.Series([0.0] * 10), 0.0, periods_per_year=252))


def test_max_drawdown_known_path():
    # 100 -> 120 -> 90 -> 130: worst fall is 120 -> 90 = -25%.
    df = _prices([100.0, 120.0, 90.0, 130.0])
    for method in ("simple", "log"):
        rets = compute_returns(df, method=method)
        assert max_drawdown(rets, method=method) == pytest.approx(-0.25)


def test_max_drawdown_counts_fall_in_first_period():
    rets = compute_returns(_prices([100.0, 80.0, 90.0]))
    assert max_drawdown(rets) == pytest.approx(-0.20)


def test_max_drawdown_rising_and_empty():
    assert max_drawdown(compute_returns(_prices([100.0, 101.0, 102.0]))) == 0.0
    assert math.isnan(max_drawdown(pd.Series(dtype=float)))


def test_analyze_funds_columns_and_sorting():
    df = pd.concat([
        _prices(np.linspace(100, 150, 60), code="UP", title="Rising"),
        _prices(np.r_[np.linspace(100, 120, 30), np.linspace(120, 80, 30)],
                code="DOWN", title="Falling"),
    ])
    out = analyze_funds(df, risk_free_annual=0.1)
    assert out["Fund Code"].tolist() == ["UP", "DOWN"]
    assert METRIC_LABELS["max_drawdown"] in out.columns
    mdd = out.set_index("Fund Code")[METRIC_LABELS["max_drawdown"]]
    assert mdd["UP"] == pytest.approx(0.0)
    assert mdd["DOWN"] == pytest.approx(80 / 120 - 1)
    assert out.set_index("Fund Code").loc["UP", "Fund Name"] == "Rising"


def test_analyze_funds_empty_input_keeps_schema():
    out = analyze_funds(pd.DataFrame())
    assert out.empty
    assert METRIC_LABELS["max_drawdown"] in out.columns
