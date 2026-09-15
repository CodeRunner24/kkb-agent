"""Anomaly Tool, Change Detection Tool and Causality Tool: fixed statistical methods on earlier results.

Methods (chosen for ~60 monthly points, see docs/agent.md):
- anomalies: STL decomposition, robust z-score of the residual (MAD), |z| > threshold. Plain STL, not
  robust STL: on synthetic trend+season+noise the robust fit left heavy-tailed residuals (~4.5 false
  flags per 60-point series vs 0.22), while 10-sigma spikes were still found 91% of the time
- changes: optimal segmentation (ruptures Dynp, L2 cost), number of breaks by BIC-style penalty,
  plus an OLS-CUSUM stability test as a cross-check
- causality: Toda–Yamamoto Granger test (VAR in levels with extra lags = integration order),
  both directions, optional control variables; reported as "predicts", never as proof
"""
import warnings
from typing import Literal

import numpy as np
import pandas as pd
import ruptures
from pydantic import BaseModel, Field
from statsmodels.regression.linear_model import OLS
from statsmodels.stats.diagnostic import breaks_cusumolsresid
from statsmodels.tools import add_constant
from statsmodels.tsa.seasonal import STL
from statsmodels.tsa.stattools import adfuller

from kkb_agent.tools.base import ColumnRef, Source, Tool, ToolError, ToolOutput

Transform = Literal["level", "pct_change", "yoy_pct", "diff"]
TRANSFORM_HELP = ("level: olduğu gibi; pct_change: bir önceki döneme göre %; yoy_pct: yıllık %; diff: fark. "
                  "Sürekli büyüyen tutar/stok serilerinde pct_change veya yoy_pct, oran ve faizlerde level kullan.")


def periods_per_year(index: pd.DatetimeIndex) -> int:
    days = np.median(np.diff(index.values).astype("timedelta64[D]").astype(float)) if len(index) > 1 else 30
    return 252 if days <= 2 else 52 if days <= 8 else 12 if days <= 40 else 4 if days <= 120 else 1


def month_robust_z(series: pd.Series) -> pd.Series:
    """Same calendar month across years — filters STL seasonal misfit false alarms (e.g. every May)."""
    values, dates = series.to_numpy(), series.index
    scores = np.zeros(len(series))
    for index, (date, value) in enumerate(zip(dates, values)):
        peers = values[(dates.month == date.month) & (np.arange(len(values)) != index)]
        if len(peers) < 2:
            continue
        median = np.median(peers)
        mad = np.median(np.abs(peers - median))
        scores[index] = 0.6745 * (value - median) / (mad if mad > 0 else np.std(peers) or 1.0)
    return pd.Series(scores, index=series.index)


def apply_transform(series: pd.Series, transform: str) -> pd.Series:
    lag = periods_per_year(series.index)
    if transform == "pct_change":
        series = series.pct_change(fill_method=None) * 100
    elif transform == "yoy_pct":
        series = series.pct_change(lag, fill_method=None) * 100
    elif transform == "diff":
        series = series.diff()
    return series.replace([np.inf, -np.inf], np.nan).dropna()


def _source(ref: ColumnRef, transform: str, method: str) -> Source:
    return Source(f"{method} · {ref.result_id}.{ref.column}", f"dönüşüm: {transform}")


# --- anomalies ------------------------------------------------------------------------------------

class AnomalyArgs(BaseModel):
    series: ColumnRef
    transform: Transform = Field("level", description=TRANSFORM_HELP)
    threshold: float = Field(3.5, ge=2, le=10, description="Robust z eşiği (varsayılan 3.5)")


def detect_anomalies(args: AnomalyArgs, workspace) -> ToolOutput:
    series = apply_transform(workspace.series(args.series), args.transform)
    if len(series) < 12:
        raise ToolError("Anomali için en az 12 gözlem gerekir.")
    period = periods_per_year(series.index)
    if period > 1 and len(series) >= 2 * period + 1 and period <= 52:
        fit = STL(series.to_numpy(), period=period).fit()
        expected = pd.Series(fit.trend + fit.seasonal, index=series.index)
        method = f"STL (dönem={period})"
    else:
        expected = series.rolling(5, center=True, min_periods=3).median()
        method = "hareketli medyan (5)"
    residual = series - expected
    mad = np.median(np.abs(residual - residual.median()))
    z = 0.6745 * (residual - residual.median()) / (mad if mad > 0 else residual.std() or 1)

    table = pd.DataFrame({"date": series.index, "value": series.round(6).to_numpy(),
                          "expected": expected.round(6).to_numpy(), "robust_z": z.round(2).to_numpy()})
    if period == 12 and len(series) >= 24:
        table["month_z"] = month_robust_z(series).round(2).to_numpy()
        table["is_anomaly"] = (table.robust_z.abs() > args.threshold) & (table.month_z.abs() > 2.0)
    else:
        table["is_anomaly"] = table.robust_z.abs() > args.threshold
    found = table[table.is_anomaly].sort_values("robust_z", key=np.abs, ascending=False)
    lines = [f"{row.date:%Y-%m-%d}: değer {row.value:.4g}, beklenen {row.expected:.4g}, z={row.robust_z:+.1f}"
             for row in found.head(10).itertuples()]
    summary = (f"Anomali taraması ({method}, |z|>{args.threshold}, dönüşüm={args.transform}) "
               f"{len(series)} gözlemde {len(found)} anomali buldu."
               + ("\n" + "\n".join(lines) if lines else ""))
    return ToolOutput(summary=summary, table=table, sources=[_source(args.series, args.transform, "Anomali Tool")],
                      chart={"x": "date", "y": ["value", "expected"], "markers": "is_anomaly"})


# --- change points --------------------------------------------------------------------------------

class ChangeArgs(BaseModel):
    series: ColumnRef
    transform: Transform = Field("level", description=TRANSFORM_HELP)
    max_breaks: int = Field(3, ge=1, le=5)
    min_segment: int = Field(6, ge=3, le=24, description="Bir dönemin en az gözlem sayısı")


def detect_changes(args: ChangeArgs, workspace) -> ToolOutput:
    series = apply_transform(workspace.series(args.series), args.transform)
    n = len(series)
    if n < 2 * args.min_segment:
        raise ToolError(f"Kırılma analizi için en az {2 * args.min_segment} gözlem gerekir (şu an {n}).")
    signal = series.to_numpy(dtype=float).reshape(-1, 1)
    noise = np.median(np.abs(np.diff(signal[:, 0]))) / (0.6745 * np.sqrt(2)) or signal.std() or 1.0
    # 4·log(n)·σ²: on 60 points, 1% false breaks on white noise and 94% of 1.5σ shifts found (calibrated).
    penalty = 4 * np.log(n) * noise ** 2

    algorithm = ruptures.Dynp(model="l2", min_size=args.min_segment, jump=1).fit(signal)
    best_breaks, best_score = [n], float(((signal - signal.mean()) ** 2).sum())
    for k in range(1, args.max_breaks + 1):
        try:
            breaks = algorithm.predict(n_bkps=k)
        except ruptures.exceptions.BadSegmentationParameters:
            break
        score = algorithm.cost.sum_of_costs(breaks) + k * penalty
        if score < best_score:
            best_breaks, best_score = breaks, score

    rows, begin = [], 0
    for end in best_breaks:
        segment = series.iloc[begin:end]
        rows.append({"start": segment.index[0], "end": segment.index[-1], "observations": len(segment),
                     "mean": round(float(segment.mean()), 6), "first": round(float(segment.iloc[0]), 6),
                     "last": round(float(segment.iloc[-1]), 6)})
        begin = end
    table = pd.DataFrame(rows)
    table["change_in_mean"] = table["mean"].diff().round(6)
    cusum_p = float(breaks_cusumolsresid(signal[:, 0] - signal.mean())[1])

    lines = [f"{row.start:%Y-%m-%d} itibarıyla ortalama {row.mean:.4g} (önceki döneme göre {row.change_in_mean:+.4g})"
             for row in table.iloc[1:].itertuples()]
    summary = (f"Kırılma analizi (ruptures Dynp L2, en fazla {args.max_breaks}, dönüşüm={args.transform}) "
               f"{len(table) - 1} yapısal kırılma buldu." + ("\n" + "\n".join(lines) if lines else "")
               + f"\nCUSUM istikrar testi p={cusum_p:.3f} "
               + ("(ortalama zaman içinde istikrarsız)" if cusum_p < 0.05 else "(istikrarsızlık kanıtı zayıf)"))
    return ToolOutput(summary=summary, table=table, extra={"cusum_p": cusum_p, "breakpoints": [str(r) for r in table.start[1:]]},
                      sources=[_source(args.series, args.transform, "Change Detection Tool")])


# --- causality ------------------------------------------------------------------------------------

class CausalityArgs(BaseModel):
    cause: ColumnRef = Field(description="Olası neden (örn. faiz)")
    effect: ColumnRef = Field(description="Olası sonuç (örn. kredi)")
    controls: list[ColumnRef] = Field(default_factory=list, max_length=3,
                                      description="Kontrol değişkenleri (örn. enflasyon)")
    transform: Transform = Field("level", description=TRANSFORM_HELP + " Toda–Yamamoto düzeyle çalışır; "
                                                                        "tutar serilerinde yoy_pct önerilir.")
    max_lag: int = Field(6, ge=1, le=12)


def integration_order(series: pd.Series) -> int:
    """Smallest number of differences after which the ADF test rejects a unit root (at most 2)."""
    for order in range(3):
        values = series.diff(order).dropna() if order else series
        with warnings.catch_warnings():  # statsmodels 0.15 announces a return-type change
            warnings.simplefilter("ignore", FutureWarning)
            if len(values) < 10 or adfuller(values, autolag="AIC")[1] < 0.05:
                return order
    return 2


def _lagged(frame: pd.DataFrame, lags: int) -> pd.DataFrame:
    return pd.concat({f"{column}_L{lag}": frame[column].shift(lag)
                      for column in frame.columns for lag in range(1, lags + 1)}, axis=1)


def _choose_lag(frame: pd.DataFrame, target: str, max_lag: int, extra: int) -> int:
    best, best_aic = 1, np.inf
    usable = frame.iloc[max_lag + extra:]
    for lag in range(1, max_lag + 1):
        x = add_constant(_lagged(frame, lag).loc[usable.index])
        aic = OLS(usable[target], x).fit().aic
        if aic < best_aic:
            best, best_aic = lag, aic
    return best


def toda_yamamoto(frame: pd.DataFrame, cause: str, effect: str, max_lag: int) -> dict:
    """Wald test that the first p lags of `cause` are zero in the `effect` equation of a VAR(p + dmax)."""
    dmax = max(integration_order(frame[c]) for c in frame.columns)
    lag = _choose_lag(frame, effect, max_lag, dmax)
    regressors = add_constant(_lagged(frame, lag + dmax))
    data = pd.concat([frame[effect], regressors], axis=1).dropna()
    fit = OLS(data[effect], data.drop(columns=effect)).fit()
    hypothesis = ", ".join(f"{cause}_L{i} = 0" for i in range(1, lag + 1))
    test = fit.wald_test(hypothesis, use_f=True, scalar=True)
    return {"lag": lag, "dmax": dmax, "observations": int(fit.nobs),
            "f_stat": round(float(test.statistic), 3), "p_value": round(float(test.pvalue), 4)}


def run_causality(args: CausalityArgs, workspace) -> ToolOutput:
    refs = {"cause": args.cause, "effect": args.effect} | {f"control_{i + 1}": r for i, r in enumerate(args.controls)}
    frame = pd.concat({name: apply_transform(workspace.series(ref), args.transform) for name, ref in refs.items()},
                      axis=1, join="inner").dropna()
    if len(frame) < 30:
        raise ToolError(f"Nedensellik testi için ortak dönemde en az 30 gözlem gerekir (şu an {len(frame)}).")
    forward = toda_yamamoto(frame, "cause", "effect", args.max_lag)
    reverse = toda_yamamoto(frame, "effect", "cause", args.max_lag)
    correlation = round(float(frame["cause"].corr(frame["effect"])), 3)

    def verdict(result):
        return "öngörür (p<0,05)" if result["p_value"] < 0.05 else "öngördüğüne dair kanıt yok"

    label = {name: f"{ref.result_id}.{ref.column}" for name, ref in refs.items()}
    table = pd.DataFrame([
        {"direction": f"{label['cause']} → {label['effect']}", **forward, "conclusion": verdict(forward)},
        {"direction": f"{label['effect']} → {label['cause']}", **reverse, "conclusion": verdict(reverse)},
    ])
    controls = ", ".join(label[k] for k in refs if k.startswith("control")) or "yok"
    summary = (f"Toda–Yamamoto Granger testi (dönüşüm={args.transform}, kontroller: {controls}, "
               f"{forward['observations']} gözlem, eşzamanlı korelasyon {correlation}).\n"
               f"- {table.direction[0]}: F={forward['f_stat']}, p={forward['p_value']}, gecikme={forward['lag']} → {verdict(forward)}\n"
               f"- {table.direction[1]}: F={reverse['f_stat']}, p={reverse['p_value']}, gecikme={reverse['lag']} → {verdict(reverse)}\n"
               "Not: Granger anlamında 'öngörür' demek neden olduğu anlamına gelmez; ortak etkenler "
               "(enflasyon, politika faizi) ve yapısal kırılmalar sonucu değiştirebilir.")
    return ToolOutput(summary=summary, table=table, extra={"correlation": correlation},
                      sources=[_source(ref, args.transform, "Causality Tool") for ref in refs.values()])


TOOLS = [
    Tool("detect_anomalies", "Anomali Tool",
         "Önceki bir sonuç tablosundaki seride olağandışı gözlemleri bulur (STL + robust z-skoru).",
         AnomalyArgs, detect_anomalies),
    Tool("detect_changes", "Change Detection Tool",
         "Önceki bir sonuç tablosundaki seride yapısal kırılma/rejim değişikliği tarihlerini bulur.",
         ChangeArgs, detect_changes),
    Tool("test_causality", "Causality Tool",
         "İki seri arasında öngörü ilişkisini (Toda–Yamamoto Granger) iki yönde test eder; kontrol değişkeni eklenebilir.",
         CausalityArgs, run_causality),
]
