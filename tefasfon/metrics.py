import numpy as np
import pandas as pd

from .utils import METRIC_LABELS, RET_NAME, get_message

_FREQ_TO_PPY = {"D": 252, "B": 252, "W": 52, "M": 12, "ME": 12, "Q": 4, "QE": 4, "A": 1, "Y": 1, "YE": 1}

_FREQ_ALIAS = {"M": "ME", "Q": "QE", "A": "YE", "Y": "YE"}


def _normalize_freq(freq: str | None) -> str | None:
    if not freq:
        return freq
    f = str(freq).upper()
    return _FREQ_ALIAS.get(f, f)


def _infer_ppy(freq: str | None) -> int:
    if not freq:
        return 252
    f = _normalize_freq(freq)
    return _FREQ_TO_PPY.get(f, _FREQ_TO_PPY.get(f[0], 252))


def _prep_series(
    df: pd.DataFrame,
    price_col: str = "fiyat",
    date_col: str = "tarih",
    sort: bool = True,
) -> pd.Series:
    if date_col not in df.columns or price_col not in df.columns:
        raise ValueError(get_message("required_columns_missing", date_col, price_col))

    s = df[[date_col, price_col]].copy()

    if not pd.api.types.is_datetime64_any_dtype(s[date_col]):
        s[date_col] = pd.to_datetime(s[date_col], errors="coerce")

    s[price_col] = pd.to_numeric(s[price_col], errors="coerce")
    s = s.dropna()

    if sort:
        s = s.sort_values(date_col)

    return pd.Series(
        s[price_col].values,
        index=pd.DatetimeIndex(s[date_col].values),
        name=price_col,
    )


def compute_returns(
    df: pd.DataFrame,
    price_col: str = "fiyat",
    date_col: str = "tarih",
    freq: str | None = None,
    method: str = "simple",
) -> pd.Series:
    prices = _prep_series(df, price_col=price_col, date_col=date_col)
    prices = prices[prices > 0]

    if freq:
        prices = prices.resample(_normalize_freq(freq)).last().dropna()

    rets = np.log(prices / prices.shift(1)) if method.lower() == "log" else prices.pct_change()
    return rets.dropna().rename(RET_NAME)


def cumulative_return(returns: pd.Series, method: str = "simple") -> float:
    r = returns.dropna()
    if r.empty:
        return float("nan")
    return float(np.exp(r.sum()) - 1.0) if method.lower() == "log" else float((1.0 + r).prod() - 1.0)


def annualized_return(
    returns: pd.Series,
    periods_per_year: int | None = None,
    method: str = "simple",
    freq: str | None = None,
) -> float:
    r = returns.dropna()
    if r.empty:
        return float("nan")
    ppy = _infer_ppy(freq) if periods_per_year is None else periods_per_year
    n = len(r)
    if n == 0:
        return float("nan")
    if method.lower() == "log":
        years = n / ppy
        return float(np.exp(r.sum() / years) - 1.0) if years else float("nan")
    growth = (1 + r).prod()
    years = n / ppy
    return float(growth ** (1 / years) - 1.0) if years else float("nan")


def annualized_volatility(
    returns: pd.Series,
    periods_per_year: int | None = None,
    freq: str | None = None,
) -> float:
    r = returns.dropna()
    if r.empty:
        return float("nan")
    ppy = _infer_ppy(freq) if periods_per_year is None else periods_per_year
    return float(r.std(ddof=1) * np.sqrt(ppy))


def max_drawdown(returns: pd.Series, method: str = "simple") -> float:
    """Largest peak-to-trough decline of the cumulative value, as a negative fraction.

    Returns 0.0 if the value never falls below a previous peak.
    """
    r = returns.dropna()
    if r.empty:
        return float("nan")
    wealth = np.exp(r.cumsum()) if method.lower() == "log" else (1.0 + r).cumprod()
    # Include the starting value so a fall on the first period counts.
    wealth = pd.concat([pd.Series([1.0]), wealth.reset_index(drop=True)], ignore_index=True)
    return float((wealth / wealth.cummax() - 1.0).min())


def sharpe_ratio(
    returns: pd.Series,
    risk_free_annual: float = 0.0,
    periods_per_year: int | None = None,
    freq: str | None = None,
    method: str = "simple",
) -> float:
    ppy = _infer_ppy(freq) if periods_per_year is None else periods_per_year
    ann_ret = annualized_return(returns, ppy, method=method, freq=freq)
    ann_vol = annualized_volatility(returns, ppy, freq=freq)
    if pd.isna(ann_vol) or ann_vol == 0:
        return float("nan")
    return float((ann_ret - risk_free_annual) / ann_vol)


def compute_metrics(
    df: pd.DataFrame,
    price_col: str = "fiyat",
    date_col: str = "tarih",
    freq: str = "D",
    risk_free_annual: float = 0.0,
    periods_per_year: int | None = None,
    method: str = "simple",
) -> pd.DataFrame:
    labels = METRIC_LABELS
    rets = compute_returns(df, price_col=price_col, date_col=date_col, freq=freq, method=method)
    ppy = _infer_ppy(freq) if periods_per_year is None else periods_per_year

    return pd.DataFrame([{
        labels["obs"]: len(rets),
        labels["cumulative_return"]: cumulative_return(rets, method=method),
        labels["annualized_return"]: annualized_return(rets, ppy, method=method, freq=freq),
        labels["annualized_volatility"]: annualized_volatility(rets, ppy, freq=freq),
        labels["sharpe_ratio"]: sharpe_ratio(rets, risk_free_annual, ppy, freq=freq, method=method),
        labels["max_drawdown"]: max_drawdown(rets, method=method),
    }])


def analyze_funds(
    df: pd.DataFrame,
    price_col: str = "fiyat",
    fund_code_col: str = "fonKodu",
    fund_title_col: str = "fonUnvan",
    date_col: str = "tarih",
    freq: str = "D",
    risk_free_annual: float = 0.0,
    periods_per_year: int | None = None,
    method: str = "simple",
    drop_empty: bool = True,
) -> pd.DataFrame:
    labels = METRIC_LABELS

    required = [price_col, fund_code_col, date_col]
    if df is None or df.empty or any(col not in df.columns for col in required):
        return pd.DataFrame(columns=[
            "Fund Code", "Fund Name",
            labels["obs"], labels["cumulative_return"], labels["annualized_return"],
            labels["annualized_volatility"], labels["sharpe_ratio"], labels["max_drawdown"],
        ])

    work = df.dropna(subset=required).copy()
    work[date_col] = pd.to_datetime(work[date_col], errors="coerce")
    work[price_col] = pd.to_numeric(work[price_col], errors="coerce")
    work = work.dropna(subset=[date_col, price_col]).sort_values([fund_code_col, date_col])

    out_rows = []
    for code, g in work.groupby(fund_code_col, dropna=True):
        try:
            m = compute_metrics(
                g, price_col=price_col, date_col=date_col, freq=freq,
                risk_free_annual=risk_free_annual, periods_per_year=periods_per_year,
                method=method,
            ).iloc[0].to_dict()

            if drop_empty and m[labels["obs"]] == 0:
                continue

            name_val = (
                g.sort_values(date_col).iloc[-1][fund_title_col]
                if fund_title_col in g.columns else None
            )
            out_rows.append({
                "Fund Code": code,
                "Fund Name": name_val,
                labels["obs"]: m[labels["obs"]],
                labels["cumulative_return"]: m[labels["cumulative_return"]],
                labels["annualized_return"]: m[labels["annualized_return"]],
                labels["annualized_volatility"]: m[labels["annualized_volatility"]],
                labels["sharpe_ratio"]: m[labels["sharpe_ratio"]],
                labels["max_drawdown"]: m[labels["max_drawdown"]],
            })
        except Exception:
            if not drop_empty:
                out_rows.append({
                    "Fund Code": code,
                    "Fund Name": None,
                    labels["obs"]: 0,
                    labels["cumulative_return"]: None,
                    labels["annualized_return"]: None,
                    labels["annualized_volatility"]: None,
                    labels["sharpe_ratio"]: None,
                    labels["max_drawdown"]: None,
                })

    out = pd.DataFrame(out_rows)
    if out.empty:
        return out

    return out.sort_values(
        by=[labels["sharpe_ratio"], labels["annualized_return"]],
        ascending=[False, False],
        na_position="last",
    ).reset_index(drop=True)
