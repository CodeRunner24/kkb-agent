"""Benchmark izleme: a run's live progress and its results so far. Read-only; no model is called.

Everything comes from files the runner writes (kkb_agent.benchmark.runner): status.json for where the run is,
records.jsonl for finished items, errors.jsonl for endpoint failures, tests/ for the test phase and
console.log for the log. The live part refreshes itself every few seconds.
"""
import html
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from app import ui
from kkb_agent.benchmark import progress, runner, scoring
from kkb_agent.benchmark.build import OUTPUT
from kkb_agent.benchmark.schema import CAPABILITIES, FAMILIES

REFRESH_SECONDS = 5
COLORS = {0: "#E07A2F", 1: "#94A3B8", 2: "#4F9CF9", 3: "#7B5CFA", 4: "#14B8A6"}
STATE_LABELS = {"running": ("Çalışıyor", "#0E9F6E"), "waiting": ("Modeli bekliyor", "#D97706"),
                "finished": ("Bitti", "#2563EB"), "stopped": ("Durdu", "#64748B"), "failed": ("Hata ile durdu", "#DC2626"),
                "stale": ("Yanıt yok", "#DC2626")}
PHASES = {"tests": "Testler", "benchmark": "Benchmark", "done": "Raporlar yazıldı"}
STEP_KINDS = {"tool": "tool", "answer": "done", "error": "error"}   # the rest: "running" (app.ui activity dots)
CSS = """<style>
.mon-banner{display:flex;align-items:center;gap:14px;flex-wrap:wrap;background:white;border:1px solid #EEF2F7;
  border-radius:16px;padding:14px 18px;box-shadow:0 4px 24px rgba(15,23,42,.05);margin-bottom:12px}
.mon-pill{display:inline-flex;align-items:center;gap:8px;font-weight:700;font-size:.92rem;padding:6px 12px;
  border-radius:999px;color:white;white-space:nowrap}
.mon-dot{width:9px;height:9px;border-radius:50%;background:white}
.mon-dot.live{animation:mon-pulse 1.4s ease-in-out infinite}
@keyframes mon-pulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.35;transform:scale(.7)}}
.mon-title{font-weight:700;color:#132B45;font-size:1.02rem}
.mon-sub{color:#5B6B7E;font-size:.88rem}
.mon-track{position:relative;height:30px;border-radius:12px;background:#EDF2F7;overflow:hidden;margin:4px 0 8px}
.mon-fill{height:100%;border-radius:12px;background:linear-gradient(90deg,#7B5CFA 0%,#4F9CF9 60%,#14B8A6 100%);
  transition:width .8s ease}
.mon-fill.live{background-image:linear-gradient(135deg,rgba(255,255,255,.22) 25%,transparent 25%,transparent 50%,
  rgba(255,255,255,.22) 50%,rgba(255,255,255,.22) 75%,transparent 75%,transparent),
  linear-gradient(90deg,#7B5CFA 0%,#4F9CF9 60%,#14B8A6 100%);background-size:28px 28px,100% 100%;
  animation:mon-stripes 1s linear infinite}
@keyframes mon-stripes{from{background-position:28px 0,0 0}to{background-position:0 0,0 0}}
.mon-label{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-weight:700;
  color:#132B45;font-size:.92rem;text-shadow:0 1px 0 rgba(255,255,255,.7)}
.mon-facts{display:flex;gap:26px;flex-wrap:wrap;color:#5B6B7E;font-size:.88rem}
.mon-facts b{color:#132B45;font-weight:700}
.mon-iter{background:white;border:1px solid #EEF2F7;border-radius:14px;padding:10px 12px}
.mon-iter-head{display:flex;justify-content:space-between;font-size:.86rem;color:#314B5D;margin-bottom:6px}
.mon-iter-track{height:10px;border-radius:6px;background:#EDF2F7;overflow:hidden}
.mon-iter-fill{height:100%;border-radius:6px}
.mon-iter-sub{font-size:.78rem;color:#7A8A9C;margin-top:5px}
</style>"""


# --- data -----------------------------------------------------------------------------------------------

def run_dirs() -> list[Path]:
    """Run folders, the most recently active first."""
    if not runner.RUNS.exists():
        return []
    found = [d for d in runner.RUNS.iterdir()
             if d.is_dir() and ((d / progress.STATUS_FILE).exists() or (d / runner.RECORDS_FILE).exists())]

    def activity(folder: Path) -> float:
        return max((folder / name).stat().st_mtime for name in (progress.STATUS_FILE, runner.RECORDS_FILE)
                   if (folder / name).exists())
    return sorted(found, key=activity, reverse=True)


def _stamp(path: Path) -> tuple:
    return (path.stat().st_size, path.stat().st_mtime) if path.exists() else (0, 0.0)


@st.cache_data(show_spinner=False)
def items_by_id(stamp: tuple) -> dict[str, dict]:
    return {item["id"]: item for item in runner.questions()}


@st.cache_data(show_spinner=False, max_entries=6)
def load_records(path: str, stamp: tuple) -> list[dict]:
    return runner.read_records(Path(path))


@st.cache_data(show_spinner=False, max_entries=6)
def load_scores(path: str, stamp: tuple, items_stamp: tuple) -> pd.DataFrame:
    records = load_records(path, stamp)
    return scoring.score(records, list(items_by_id(items_stamp).values())) if records else pd.DataFrame()


def read_jsonl(path: Path) -> list[dict]:
    return runner.read_records(path) if path.exists() else []


def tail(path: Path, lines: int = 200) -> str:
    if not path.exists():
        return ""
    with path.open("rb") as handle:
        handle.seek(0, 2)
        size = handle.tell()
        handle.seek(max(0, size - 200_000))
        text = handle.read().decode("utf-8", errors="replace")
    return "\n".join(text.splitlines()[-lines:])


# --- formatting -----------------------------------------------------------------------------------------

def pct(value, digits: int = 1) -> str:
    return "—" if value is None or pd.isna(value) else f"%{ui.decimal(100 * value, digits)}"


def local_time(stamp: str | None, fmt: str = "%H:%M") -> str:
    if not stamp:
        return "—"
    moment = datetime.fromisoformat(stamp).astimezone()
    today = datetime.now().astimezone().date()
    prefix = "" if moment.date() == today else f"{moment:%d.%m} "
    return prefix + moment.strftime(fmt)


def duration(seconds) -> str:
    if seconds is None or pd.isna(seconds):
        return "—"
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} sa {minutes} dk"
    return f"{minutes} dk {secs} sn" if minutes else f"{secs} sn"


def since(stamp: str | None) -> float | None:
    if not stamp:
        return None
    return (datetime.now(timezone.utc) - datetime.fromisoformat(stamp)).total_seconds()


def style(figure: go.Figure, height: int = 340) -> go.Figure:
    figure.update_layout(height=height, margin=dict(l=10, r=20, t=80, b=20), paper_bgcolor="white",
                         plot_bgcolor="white", font_color="#314B5D", title_font_size=15, title_y=0.97,
                         legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1, title=None))
    figure.update_yaxes(gridcolor="#EDF1F5", zerolinecolor="#DDE6ED")
    figure.update_xaxes(showgrid=False)
    return figure


# --- page -----------------------------------------------------------------------------------------------

def render():
    st.html(CSS)
    ui.heading("Benchmark izleme", "Koşunun canlı ilerlemesi ve şimdiye kadarki sonuçları. Sayfa yalnızca "
               "koşunun yazdığı dosyaları okur; hiçbir model çağrısı yapmaz.", "KKB / CANLI KOŞU")
    folders = run_dirs()
    if not folders:
        st.info("Henüz koşu yok. PC'de başlatmak için: "
                "`powershell -File scripts\\windows\\kkb_tasks.ps1 -Action benchmark -RunName dev_v1`")
        return
    left, right = st.columns([3, 1], vertical_alignment="bottom")
    chosen = left.selectbox("Koşu", folders, format_func=_run_label, key="monitor_run")
    live = right.toggle("Canlı yenile", value=True, key="monitor_live", help=f"Her {REFRESH_SECONDS} saniyede bir")
    (live_body if live else body)(chosen)


def _run_label(folder: Path) -> str:
    status = progress.read_status(folder) or {}
    state = "stale" if status and progress.is_stale(status) else status.get("state")
    label = STATE_LABELS.get(state, ("kayıt", ""))[0]
    share = f" · %{ui.decimal(status['percent'], 0)}" if "percent" in status else ""
    return f"{folder.name} · {label}{share}"


def body(folder: Path):
    status = progress.read_status(folder) or {}
    records_path = folder / runner.RECORDS_FILE
    items_stamp = _stamp(OUTPUT / "manifest.json")
    items = items_by_id(items_stamp)
    records = load_records(str(records_path), _stamp(records_path))
    scores = load_scores(str(records_path), _stamp(records_path), items_stamp)

    banner(status, folder)
    if status.get("tests_only") or (status and not status.get("turns_total")):
        tests_tab(status, folder)
        return
    if status:
        progress_block(status)
        iteration_bars(status)
        current_block(status)
    kpis(status, scores, records)

    tabs = st.tabs(["Karne", "Grafikler", "Cevaplar", "Hatalar ve yeniden denemeler", "Testler", "Günlük"])
    with tabs[0]:
        scorecard_tab(scores, items)
    with tabs[1]:
        charts_tab(scores, records)
    with tabs[2]:
        answers_tab(scores, records, items)
    with tabs[3]:
        errors_tab(folder, records)
    with tabs[4]:
        tests_tab(status, folder)
    with tabs[5]:
        log_tab(folder)


live_body = st.fragment(run_every=timedelta(seconds=REFRESH_SECONDS))(body)


# --- live blocks ----------------------------------------------------------------------------------------

def banner(status: dict, folder: Path):
    if not status:
        st.info("Bu koşunun durum dosyası yok (eski bir koşu); yalnızca sonuçlar gösteriliyor.")
        return
    stale = progress.is_stale(status)
    state = "stale" if stale else status.get("state", "running")
    label, color = STATE_LABELS.get(state, (state, "#64748B"))
    moving = state in ("running", "waiting")
    phase = PHASES.get(status.get("phase"), status.get("phase") or "")
    details = [f"{phase}" if phase else "", f"split {status.get('split')}" if status.get("split") else "",
               f"commit {status['commit']}" if status.get("commit") else "",
               f"{status.get('host', '')} · pid {status.get('pid', '')}"]
    message = status.get("message") or ""
    if stale:
        message = (f"Durum dosyası {duration(since(status.get('updated_at')))} önce güncellendi; süreç durmuş "
                   "olabilir. Aynı komutla yeniden başlatınca kaldığı yerden devam eder.")
    if state == "waiting" and status.get("waiting_until"):
        message += f" · yeniden deneme {local_time(status['waiting_until'], '%H:%M:%S')}"
    st.html(
        f'<div class="mon-banner"><span class="mon-pill" style="background:{color}">'
        f'<span class="mon-dot{" live" if moving else ""}"></span>{html.escape(label)}</span>'
        f'<div><div class="mon-title">{html.escape(folder.name)}</div>'
        f'<div class="mon-sub">{html.escape(" · ".join(d for d in details if d))}</div></div>'
        f'<div class="mon-sub" style="flex:1;min-width:240px;text-align:right">{html.escape(message)}</div></div>')


def progress_block(status: dict):
    done, total = status.get("turns_done", 0), status.get("turns_total", 0)
    share = min(max(status.get("percent", 0.0), 0.0), 100.0)
    moving = status.get("state") in ("running", "waiting") and not progress.is_stale(status)
    started = status.get("first_started_at") or status.get("started_at")
    end = status.get("updated_at") if not moving else None
    elapsed = (datetime.fromisoformat(end) - datetime.fromisoformat(started)).total_seconds() if end and started \
        else since(started)
    speeds = [v["seconds_per_turn"] for v in status.get("iterations", {}).values() if v.get("seconds_per_turn")]
    facts = [("Geçen", duration(elapsed)),
             ("Kalan (tahmini)", duration(status.get("eta_seconds")) if moving else "—"),
             ("Bitiş (tahmini)", local_time(status.get("eta_at")) if moving else "—"),
             ("Hız", f"{ui.decimal(sum(speeds) / len(speeds), 1)} sn/tur" if speeds else "—"),
             ("Madde", f"{status.get('pairs_done', 0)} / {status.get('pairs_total', 0)}"),
             ("Başladı", local_time(started))]
    st.html(
        f'<div class="mon-track"><div class="mon-fill{" live" if moving else ""}" style="width:{share:.2f}%"></div>'
        f'<div class="mon-label">%{ui.decimal(share, 1)} · {ui.number(done)} / {ui.number(total)} tur</div></div>'
        '<div class="mon-facts">' + "".join(f"<span>{html.escape(k)}: <b>{html.escape(v)}</b></span>"
                                            for k, v in facts) + "</div>")


def iteration_bars(status: dict):
    iterations = status.get("iterations") or {}
    if not iterations:
        return
    columns = st.columns(len(iterations))
    for column, (number, info) in zip(columns, iterations.items()):
        share = 100 * info["done"] / info["total"] if info["total"] else 0
        color = COLORS.get(int(number), ui.ACCENT)
        speed = f"{ui.decimal(info['seconds_per_turn'], 1)} sn/tur" if info.get("seconds_per_turn") else "hız ölçülmedi"
        column.html(
            f'<div class="mon-iter"><div class="mon-iter-head"><b>İter {number}</b>'
            f'<span>{info["done"]} / {info["total"]}</span></div>'
            f'<div class="mon-iter-track"><div class="mon-iter-fill" style="width:{share:.1f}%;background:{color}">'
            f'</div></div><div class="mon-iter-sub">%{ui.decimal(share, 0)} · {speed}</div></div>')


def current_block(status: dict):
    current = status.get("current")
    retry = status.get("last_retry")
    if not current and not (status.get("state") == "waiting" and retry):
        return
    with ui.panel("Şu an", "Koşulan soru ve motorun son adımları",
                  f"İter {current['iteration']}" if current else "bekleniyor"):
        if current:
            left, right = st.columns([1.5, 1])
            with left:
                st.markdown(f"**{current['item']}** · {FAMILIES.get(current['family'], current['family'])} · "
                            f"tur {current['turn']} / {current['turns']} · "
                            f"{duration(current.get('elapsed_seconds'))} sürüyor")
                if current.get("question"):
                    ui.user_question_panel(current["question"].split(runner.ATTACHMENT_NOTE)[0].strip())
            with right:
                steps = current.get("steps") or []
                if steps:
                    st.html(ui.activity_feed_html([(s["title"], "", f"{ui.decimal(s['seconds'], 1)} sn",
                                                    STEP_KINDS.get(s["kind"], "running")) for s in reversed(steps)]))
                else:
                    st.caption("Motor adımları burada görünecek.")
        if retry and status.get("state") == "waiting":
            st.warning(f"{retry['item']} · iter {retry['iteration']}: {retry['error']}")


def kpis(status: dict, scores: pd.DataFrame, records: list[dict]):
    if scores.empty:
        ui.kpi_row([("Tamamlanan tur", "0", "henüz sonuç yok", None),
                    ("Hata", str(status.get("errors", 0)), "ajanın kendi hatası", None),
                    ("Yeniden deneme", str(status.get("retries", 0)), "model uç noktası", None)])
        return
    summary = scoring.summary(scores).set_index("İterasyon")
    best = pd.to_numeric(summary["Doğru cevap"], errors="coerce").dropna()
    best_label = (f"%{ui.decimal(100 * best.max(), 1)}", f"en iyi: İter {best.idxmax()}") if len(best) else ("—", "")
    tokens = sum((r.get("prompt_tokens") or 0) + (r.get("completion_tokens") or 0) for r in records)
    ui.kpi_row([
        ("Tamamlanan tur", ui.number(len(scores)), f"{scores['item'].nunique()} madde · {ui.number(tokens)} token · "
                                                   f"{ui.number(sum(r.get('llm_calls') or 0 for r in records))} LLM çağrısı",
         None),
        ("Doğru cevap", best_label[0], best_label[1], None),
        ("Uydurma sayı", pct(scores["uydurma_sayi"].mean()), "cevaptaki sayıların kaynaksız olanı", None),
        ("Hata", ui.number(int(scores["hata"].sum())),
         f"{status.get('retries', 0)} bağlantı yeniden denemesi (puanlanmaz)", None),
    ])


# --- tabs -----------------------------------------------------------------------------------------------

def scorecard_tab(scores: pd.DataFrame, items: dict):
    if scores.empty:
        st.info("İlk madde bitince karne dolmaya başlar.")
        return
    iterations = sorted(scores["iteration"].unique())
    with ui.panel("Ana metrikler", "İterasyon başına; doğru cevapta parantez içi %95 Wilson aralığı"):
        rows = []
        for iteration in iterations:
            group = scores[scores["iteration"] == iteration]
            correct = group["dogru_cevap"].dropna()
            low, high = scoring.wilson(int(correct.sum()), len(correct))
            rows.append({
                "İterasyon": f"İter {iteration}", "Tur": len(group),
                "Doğru cevap": f"{pct(correct.mean())} ({pct(low, 0)}–{pct(high, 0)})" if len(correct) else "—",
                "Uydurma sayı": pct(group["uydurma_sayi"].mean()),
                "'Veri yok' diyebilme": pct(group["veri_yok"].dropna().mean()),
                "Doğru tool": pct(group["dogru_tool"].dropna().mean()),
                "Atıf oranı": pct(group["atif_orani"].dropna().mean()),
                "Düzeltilen cevap": pct(group["duzeltildi"].mean()),
                "Süre medyan / p95": f"{ui.decimal(group['sure_sn'].median(), 1)} / "
                                     f"{ui.decimal(group['sure_sn'].quantile(.95), 1)} sn",
                "Token / tur": ui.number(group["token"].mean()),
                "Hata": int(group["hata"].sum()),
            })
        ui.table(pd.DataFrame(rows))

    with ui.panel("İterasyonlar arası fark", "Aynı sorular eşleştirilerek: kaç soruda düzeldi, kaç soruda bozuldu. "
                  "p: işaret testi, Holm düzeltmeli"):
        comparisons = paired_differences(scores, iterations)
        if comparisons.empty:
            st.caption("En az iki iterasyon aynı soruları bitirince görünür.")
        else:
            ui.table(comparisons)

    with ui.panel("Yetenek karnesi", "Satır = PDF'teki yetenek, sütun = iterasyon; hücre = o yeteneği ölçen "
                  "sorulardaki başarı (n = puanlanan tur)"):
        ui.table(capability_card(scores, items, iterations))
        st.caption("3. satır doğru tool oranını, 5. satır uydurma olmayan sayı oranını, 6. satır istenen tablo/grafiğin "
                   "üretilmesini ölçer; diğerleri doğru cevap oranıdır. 7. yetenek yalnızca kilitli test setinde ölçülür.")

    with ui.panel("Aileye göre doğru cevap"):
        family = scores.pivot_table(index="family", columns="iteration", values="dogru_cevap", aggfunc="mean")
        counts = scores.groupby("family").size()
        family = family.map(pct).rename(columns=lambda c: f"İter {c}")
        family.insert(0, "Tur", counts)
        family.index = [FAMILIES.get(f, f) for f in family.index]
        ui.table(family.reset_index(names="Aile"))


def paired_differences(scores: pd.DataFrame, iterations: list[int]) -> pd.DataFrame:
    from scipy.stats import binomtest
    rows = []
    for before, after in zip(iterations, iterations[1:]):
        left = scores[scores["iteration"] == before].set_index(["item", "turn"])["dogru_cevap"]
        right = scores[scores["iteration"] == after].set_index(["item", "turn"])["dogru_cevap"]
        both = pd.concat([left, right], axis=1, keys=["a", "b"], join="inner").dropna()
        if both.empty:
            continue
        a, b = both["a"].astype(bool), both["b"].astype(bool)
        better, worse = int((~a & b).sum()), int((a & ~b).sum())
        p = binomtest(better, better + worse).pvalue if better + worse else 1.0
        rows.append({"Karşılaştırma": f"İter {before} → İter {after}", "Eşleşen tur": len(both),
                     "Düzelen": better, "Bozulan": worse, "Aynı": len(both) - better - worse,
                     "Fark (puan)": ui.decimal(100 * (b.mean() - a.mean()), 1), "p": p})
    if not rows:
        return pd.DataFrame()
    frame = pd.DataFrame(rows)
    order = frame["p"].sort_values().index   # Holm
    adjusted, running = {}, 0.0
    for rank, index in enumerate(order):
        running = max(running, min(1.0, frame.loc[index, "p"] * (len(frame) - rank)))
        adjusted[index] = running
    frame["p (Holm)"] = pd.Series(adjusted)
    frame["p"] = frame["p"].map(lambda v: ui.decimal(v, 3))
    frame["p (Holm)"] = frame["p (Holm)"].map(lambda v: ui.decimal(v, 3))
    return frame


def capability_card(scores: pd.DataFrame, items: dict, iterations: list[int]) -> pd.DataFrame:
    capabilities = scores["item"].map(lambda i: set(items.get(i, {}).get("capabilities", [])))
    measure = {3: "dogru_tool", 5: "uydurma_yok", 6: "cikti_ok"}
    frame = scores.assign(uydurma_yok=1 - scores["uydurma_sayi"],
                          cikti_ok=scores[["tablo_ok", "grafik_ok"]].astype(float).mean(axis=1, skipna=True))
    rows = []
    for number, name in CAPABILITIES.items():
        mask = capabilities.map(lambda caps: number in caps)
        column = measure.get(number, "dogru_cevap")
        row = {"Yetenek": f"{number}. {name}", "Ölçü": {"dogru_tool": "doğru tool", "uydurma_yok": "kaynaklı sayı",
                                                         "cikti_ok": "tablo / grafik"}.get(column, "doğru cevap")}
        for iteration in iterations:
            values = frame.loc[mask & (frame["iteration"] == iteration), column].dropna()
            row[f"İter {iteration}"] = f"{pct(values.mean(), 0)} (n={len(values)})" if len(values) else "—"
        rows.append(row)
    cost = {"Yetenek": "+ Maliyet", "Ölçü": "medyan süre · token/tur"}
    for iteration in iterations:
        group = frame[frame["iteration"] == iteration]
        cost[f"İter {iteration}"] = f"{ui.decimal(group['sure_sn'].median(), 1)} sn · {ui.number(group['token'].mean())}"
    rows.append(cost)
    return pd.DataFrame(rows)


def charts_tab(scores: pd.DataFrame, records: list[dict]):
    if scores.empty:
        st.info("Grafikler ilk sonuçlarla birlikte görünür.")
        return
    frame = scores.assign(İterasyon=scores["iteration"].map(lambda i: f"İter {i}"))
    colors = {f"İter {k}": v for k, v in COLORS.items()}

    left, right = st.columns(2)
    with left:
        rows = []
        for iteration, group in frame.groupby("İterasyon"):
            for column, label in (("dogru_cevap", "Doğru cevap"), ("dogru_tool", "Doğru tool"),
                                  ("veri_yok", "'Veri yok' diyebilme")):
                values = group[column].dropna()
                if len(values):
                    low, high = scoring.wilson(int(values.sum()), len(values))
                    rows.append({"İterasyon": iteration, "Metrik": label, "Oran": 100 * values.mean(),
                                 "alt": 100 * (values.mean() - low), "üst": 100 * (high - values.mean())})
        metrics = pd.DataFrame(rows)
        if metrics.empty:
            st.caption("Oran hesaplanacak sonuç yok.")
            return
        figure = px.bar(metrics, x="Metrik", y="Oran", color="İterasyon", barmode="group", error_y="üst",
                        error_y_minus="alt", color_discrete_map=colors, title="Başarı oranları (%95 aralık)")
        figure.update_yaxes(range=[0, 105], ticksuffix="%")
        st.plotly_chart(style(figure), width="stretch", key="mon_metrics")
    with right:
        family = frame.pivot_table(index="family", columns="İterasyon", values="dogru_cevap", aggfunc="mean") * 100
        family.index = [FAMILIES.get(f, f) for f in family.index]
        figure = px.imshow(family.round(0), text_auto=".0f", aspect="auto", color_continuous_scale="Tealgrn",
                           zmin=0, zmax=100, title="Aile × iterasyon: doğru cevap (%)")
        figure.update_layout(coloraxis_showscale=False)
        st.plotly_chart(style(figure), width="stretch", key="mon_family")

    left, right = st.columns(2)
    with left:
        figure = px.box(frame, x="İterasyon", y="sure_sn", color="İterasyon", color_discrete_map=colors,
                        points="outliers", title="Tur başına süre (sn)", labels={"sure_sn": "sn"})
        figure.update_layout(showlegend=False)
        st.plotly_chart(style(figure), width="stretch", key="mon_seconds")
    with right:
        cost = frame.groupby("İterasyon").agg(Token=("token", "mean"), Uydurma=("uydurma_sayi", "mean")).reset_index()
        figure = go.Figure()
        figure.add_bar(x=cost["İterasyon"], y=cost["Token"], name="Token / tur",
                       marker_color=[colors.get(i, ui.ACCENT) for i in cost["İterasyon"]])
        figure.add_scatter(x=cost["İterasyon"], y=100 * cost["Uydurma"], name="Uydurma sayı (%)", yaxis="y2",
                           mode="lines+markers", line=dict(color="#DB2777", width=3))
        top = max(5.0, float(100 * cost["Uydurma"].max()) * 1.2)
        figure.update_layout(title="Maliyet ve uydurma sayı", yaxis2=dict(overlaying="y", side="right", ticksuffix="%",
                                                                          showgrid=False, range=[0, top]))
        st.plotly_chart(style(figure), width="stretch", key="mon_cost")

    timeline = pd.DataFrame([{"zaman": r["finished_at"], "iter": f"İter {r['iteration']}"}
                             for r in records if r.get("finished_at")])
    if not timeline.empty:
        timeline["zaman"] = pd.to_datetime(timeline["zaman"]).dt.tz_convert(datetime.now().astimezone().tzinfo)
        timeline = timeline.sort_values("zaman")
        timeline["Tamamlanan tur"] = range(1, len(timeline) + 1)
        figure = px.line(timeline, x="zaman", y="Tamamlanan tur", title="Zaman içinde ilerleme",
                         labels={"zaman": ""})
        figure.add_scatter(x=timeline["zaman"], y=timeline["Tamamlanan tur"], mode="markers", showlegend=False,
                           marker=dict(size=6, color=[COLORS.get(int(i.split()[-1]), ui.ACCENT) for i in timeline["iter"]]))
        figure.update_traces(line_color="#7B5CFA", selector=dict(type="scatter", mode="lines"))
        st.plotly_chart(style(figure, 300), width="stretch", key="mon_timeline")


def answers_tab(scores: pd.DataFrame, records: list[dict], items: dict):
    if scores.empty:
        st.info("Bitmiş cevaplar burada listelenir.")
        return
    first, second, third, fourth = st.columns([1, 1.3, 1, 1.4])
    iterations = first.multiselect("İterasyon", sorted(scores["iteration"].unique()), key="mon_it",
                                   placeholder="Hepsi", format_func=lambda i: f"İter {i}")
    families = second.multiselect("Aile", sorted(scores["family"].unique()), key="mon_fam", placeholder="Hepsi",
                                  format_func=lambda f: FAMILIES.get(f, f))
    outcome = third.selectbox("Sonuç", ["hepsi", "yanlış", "doğru", "hata"], key="mon_outcome")
    text = fourth.text_input("Ara (soru veya madde)", key="mon_text", placeholder="ör. L01, konut")

    shown = scores
    if iterations:
        shown = shown[shown["iteration"].isin(iterations)]
    if families:
        shown = shown[shown["family"].isin(families)]
    if outcome == "yanlış":
        shown = shown[shown["dogru_cevap"] == False]  # noqa: E712
    elif outcome == "doğru":
        shown = shown[shown["dogru_cevap"] == True]  # noqa: E712
    elif outcome == "hata":
        shown = shown[shown["hata"]]
    questions = {(r["item"], r["turn"]): r["question"].split(runner.ATTACHMENT_NOTE)[0] for r in records}
    shown = shown.assign(soru=[questions.get((i, t), "") for i, t in zip(shown["item"], shown["turn"])])
    if text:
        shown = shown[shown["soru"].str.contains(text, case=False, regex=False)
                      | shown["item"].str.contains(text, case=False, regex=False)]

    if shown.empty:
        st.caption("Filtreye uyan tur yok.")
        return
    table = pd.DataFrame({
        "Madde": shown["item"], "Tur": shown["turn"] + 1, "İter": shown["iteration"],
        "Aile": shown["family"].map(lambda f: FAMILIES.get(f, f)),
        "Sonuç": shown.apply(lambda r: "⚠️ hata" if r["hata"] else {True: "✅", False: "❌"}.get(r["dogru_cevap"], "—"),
                             axis=1),
        "Uydurma sayı": shown["uydurma_sayi"].map(pct), "Süre (sn)": shown["sure_sn"].round(1),
        "Soru": shown["soru"].str.slice(0, 140)}).reset_index(drop=True)
    st.caption(f"{ui.number(len(table))} tur · satıra tıklayınca bütün iterasyonların cevabı yan yana açılır")
    selection = st.dataframe(table, hide_index=True, width="stretch", height=360, on_select="rerun",
                             selection_mode="single-row", key="mon_answers")
    rows = selection.selection.rows if selection and selection.selection else []
    if rows:
        picked = table.iloc[rows[0]]
        answer_detail(picked["Madde"], int(picked["Tur"]) - 1, records, items)


def answer_detail(item_id: str, turn: int, records: list[dict], items: dict):
    item = items.get(item_id, {})
    expected = item.get("turns", [{}] * (turn + 1))[turn] if item else {}
    runs = sorted([r for r in records if r["item"] == item_id and r["turn"] == turn], key=lambda r: r["iteration"])
    with ui.panel(f"{item_id} · tur {turn + 1}", FAMILIES.get(item.get("family"), ""), item.get("template", "")):
        if runs:
            ui.user_question_panel(runs[0]["question"])
        facts = expected.get("facts") or []
        lines = [f"- **{f['label']}**: {f['value']} {f['unit']} (±%{f['tolerance_pct']})" for f in facts]
        if expected.get("answer_contains"):
            lines.append("- Cevapta geçmeli: " + " · ".join(f"`{c}`" for c in expected["answer_contains"]))
        if expected.get("abstain"):
            lines.append("- Beklenen: veri olmadığını söylemek, sayı üretmemek")
        if expected.get("signal"):
            lines.append(f"- Sinyal: `{json.dumps(expected['signal'], ensure_ascii=False)}`")
        if expected.get("expected_tools"):
            lines.append("- Beklenen tool: " + ", ".join(expected["expected_tools"]))
        if lines:
            st.markdown("**Beklenen**\n" + "\n".join(lines))
        if item.get("truth"):
            st.caption(f"Doğru cevap nasıl hesaplandı: {item['truth']}")
        if not runs:
            return
        for tab, run in zip(st.tabs([f"İter {r['iteration']}" for r in runs]), runs):
            with tab:
                numbers = run.get("numbers") or {}
                st.caption(f"{ui.decimal(run.get('seconds'), 1)} sn · {run.get('llm_calls')} LLM çağrısı · "
                           f"{numbers.get('verified', 0)}/{numbers.get('total', 0)} sayı doğrulandı"
                           + (" · cevap düzeltildi" if run.get("revised") else ""))
                if run.get("error"):
                    st.error(run["error"])
                st.markdown(run.get("answer") or "_(cevap yok)_")
                if numbers.get("unverified_texts"):
                    st.warning("Kaynağı bulunamayan sayılar: " + ", ".join(numbers["unverified_texts"]))
                if run.get("plan_steps"):
                    with st.expander("Plan"):
                        ui.table(pd.DataFrame(run["plan_steps"]).rename(
                            columns={"tool": "Tool", "goal": "Amaç", "source": "Kaynak"}))
                if run.get("tool_calls"):
                    with st.expander(f"Tool çağrıları ({len(run['tool_calls'])})", expanded=True):
                        ui.table(pd.DataFrame(run["tool_calls"]).rename(
                            columns={"id": "Sonuç", "tool": "Tool", "group": "Grup", "error": "Hata", "seconds": "sn"}))
                sources = run.get("sources") or {}
                if sources.get("problems") or sources.get("period_problems"):
                    st.warning("Kaynak kontrolü: " + " · ".join(sources.get("problems", []) +
                                                                sources.get("period_problems", [])))
                if run.get("revised") and run.get("draft_answer"):
                    with st.expander("Düzeltmeden önceki taslak"):
                        st.markdown(run["draft_answer"])


def errors_tab(folder: Path, records: list[dict]):
    failed = [r for r in records if r.get("error")]
    retries = read_jsonl(folder / runner.ERRORS_FILE)
    left, right = st.columns(2)
    with left:
        with ui.panel("Ajanın hataları", "Puanlamaya 'hata' olarak girer", str(len(failed))):
            if failed:
                ui.table(pd.DataFrame([{"Madde": r["item"], "Tur": r["turn"] + 1, "İter": r["iteration"],
                                        "Hata": r["error"]} for r in failed]))
            else:
                st.success("Hata yok.")
    with right:
        with ui.panel("Bağlantı yeniden denemeleri", "Model uç noktasına ulaşılamadı; madde baştan koşuldu, "
                      "puanlanmaz", str(len(retries))):
            if retries:
                ui.table(pd.DataFrame([{"Zaman": local_time(r.get("logged_at"), "%H:%M:%S"), "Madde": r.get("item"),
                                        "İter": r.get("iteration"), "Deneme": r.get("attempt"),
                                        "Neden": r.get("reason"),
                                        "Hata": (r.get("error") or next((c["error"] for c in r.get("tool_calls", [])
                                                                         if c.get("error")), ""))[:200]}
                                       for r in reversed(retries)]))
            else:
                st.success("Yeniden deneme olmadı.")


def tests_tab(status: dict, folder: Path):
    tests = status.get("tests")
    if not tests:
        st.info("Bu koşuda test aşaması yok (scripts/52_remote_run.py testleri koşunun başında çalıştırır).")
        return
    if tests.get("state") == "running":
        st.info(f"Testler çalışıyor ({local_time(tests.get('started_at'), '%H:%M:%S')} başladı)…")
    else:
        failed = tests.get("failures", 0) + tests.get("errors", 0)
        ui.kpi_row([("Geçti", ui.number(tests.get("passed", 0)), f"{tests.get('tests', 0)} test", None),
                    ("Kaldı", ui.number(failed), "hata dahil", None),
                    ("Atlandı", ui.number(tests.get("skipped", 0)), "", None),
                    ("Süre", f"{ui.decimal(tests.get('seconds', 0), 1)} sn",
                     f"commit {tests.get('commit') or '—'} · {local_time(tests.get('finished_at'))}", None)])
        if failed:
            st.error("Testler geçmedi; benchmark başlatılmadı.")
            ui.table(pd.DataFrame(tests.get("failed", [])).rename(columns={"test": "Test", "message": "Mesaj"}))
        else:
            st.success("Bütün testler geçti.")
    log = tail(folder / "tests" / "pytest.log", 80)
    if log:
        with st.expander("pytest çıktısı"):
            st.code(log, language="text")


def log_tab(folder: Path):
    text = tail(folder / "console.log")
    if text:
        st.code(text, language="text")
    else:
        st.caption("Günlük yok.")
    files = [(name, folder / name) for name in ("scores.csv", "summary.csv", "by_family.csv", runner.RECORDS_FILE)]
    columns = st.columns(len(files))
    for column, (name, path) in zip(columns, files):
        if path.exists():
            column.download_button(name, path.read_bytes(), f"{folder.name}_{name}", key=f"mon_dl_{name}",
                                   icon=":material/download:", width="stretch")
