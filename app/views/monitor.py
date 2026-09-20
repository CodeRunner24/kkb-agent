"""Benchmark izleme: a run's live progress and its results so far. Read-only; no model is called.

Everything comes from files the runner writes (kkb_agent.benchmark.runner): status.json for where the run is,
records.jsonl for finished items, errors.jsonl for endpoint failures, tests/ for the test phase and
console.log for the log. The live part refreshes itself every few seconds.
"""
import html
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from app import ui
from kkb_agent import evaluation
from kkb_agent.benchmark import progress, runner, scoring
from kkb_agent.benchmark.build import OUTPUT
from kkb_agent.benchmark.schema import CAPABILITIES, FAMILIES
from kkb_agent.tools import group_name, tool_name

REFRESH_SECONDS = 5
COLORS = {0: "#E07A2F", 1: "#94A3B8", 2: "#4F9CF9", 3: "#7B5CFA", 4: "#14B8A6", 5: "#E11D48", 6: "#CA8A04"}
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
    if not (runner.OUTPUT / 'questions.jsonl').exists():
        return {}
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
               "koşunun yazdığı dosyaları okur (yalnız İnceleme etiketlerini kaydeder); hiçbir model çağrısı yapmaz.", "KKB / CANLI KOŞU")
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

    tabs = st.tabs(["Karne", "Bileşenler", "Grafikler", "İnceleme", "Beklenen ↔ Model",
                    "Hatalar ve yeniden denemeler", "Testler", "Günlük"])
    with tabs[0]:
        scorecard_tab(scores, items)
    with tabs[1]:
        components_tab(folder, scores, records, items)
    with tabs[2]:
        charts_tab(scores, records)
    with tabs[3]:
        review_tab(folder, scores, records, items)
    with tabs[4]:
        expected_tab(scores, records, items)
    with tabs[5]:
        errors_tab(folder, records)
    with tabs[6]:
        tests_tab(status, folder)
    with tabs[7]:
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
    # An iteration that has only started (a few turns) is not "the best" yet.
    summary = summary[summary["Tur"] >= summary["Tur"].max() / 2]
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

    with ui.panel("Aileye göre doğru cevap", "Tur: ailenin iterasyon başına tur sayısı; hücrede n: o yüzdenin "
                  "kaç puanlanmış turdan hesaplandığı (koşu sürerken tur sayısından az olabilir)"):
        ui.table(family_table(scores, items, iterations))


def components_tab(folder: Path, scores: pd.DataFrame, records: list[dict], items: dict):
    """End-to-end slices for the three model-backed parts of the application."""
    if scores.empty:
        st.info("İlk cevap tamamlandığında Qwen, embedding ve OCR dilimleri burada görünür.")
        return
    iterations = sorted(int(i) for i in scores["iteration"].unique())
    default = iterations.index(5) if 5 in iterations else len(iterations) - 1
    iteration = st.selectbox("İterasyon", iterations, index=default, key="component_iteration",
                             format_func=lambda i: f"İter {i}")
    meta_path = folder / "run.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    models = meta.get("models") or _current_models()
    source = "koşu kaydı" if meta.get("models") else "mevcut config (eski koşuda model snapshot'ı yok)"
    st.caption(f"Model kimlikleri · {source}: chat `{models.get('chat_model', '—')}` · embedding "
               f"`{models.get('embedding_model', '—')}` · OCR `{models.get('ocr_model', '—')}`")
    ui.table(component_table(scores, records, items, iteration, models))
    st.caption("Doğru cevap, bileşenin tek başına laboratuvar doğruluğu değil; o bileşeni gerektiren sorulardaki "
               "uçtan uca agent başarısıdır. Embedding satırındaki kullanım oranı, uygun turlarda başarılı "
               "search_catalog çağrısını; OCR satırındaki oran başarılı belge okuma çağrısını gösterir.")

    retrieval = evaluation.load_latest("retrieval")
    with ui.panel("Embedding retrieval testi", "Katalog sorgularında doğru serinin ilk k sonuçta bulunması"):
        if retrieval:
            st.caption(f"Son bağımsız retrieval koşusu: {retrieval.get('created_at', '—')}")
            ui.table(pd.DataFrame(retrieval.get("summary") or []))
        else:
            st.info("Bağımsız hit@k raporu henüz yok. İndeksi kurduktan sonra çalıştırın: "
                    "`python scripts/50_evaluate.py retrieval`")


def _current_models() -> dict:
    from kkb_agent.llm_client import load_llm_config
    config = load_llm_config()
    return {key: config.get(key) for key in ("chat_model", "embedding_model", "ocr_model")}


def component_table(scores: pd.DataFrame, records: list[dict], items: dict, iteration: int,
                    models: dict) -> pd.DataFrame:
    """One comparable row per model-backed pipeline slice."""
    subset = scores[scores["iteration"] == iteration].copy()
    records_by_key = {(r["item"], r["turn"], r["iteration"]): r for r in records}

    def turn_for(row):
        turns = items.get(row.item, {}).get("turns", [])
        return turns[row.turn] if row.turn < len(turns) else {}

    def has_expected(row, tool):
        return tool in (turn_for(row).get("expected_tools") or [])

    slices = [
        ("Qwen agent", models.get("chat_model"), subset,
         lambda record: not record.get("error"), "Tamamlanan tur", "Setin her turu"),
        ("Embedding → katalog", models.get("embedding_model"),
         subset[[has_expected(row, "Lakehouse Tool") for row in subset.itertuples()]],
         lambda record: any(call.get("tool") == "search_catalog" and not call.get("error")
                            for call in record.get("tool_calls") or []), "search_catalog kullanımı",
         "Lakehouse Tool bekleyen turlar"),
        ("OCR → görsel tablo", models.get("ocr_model"), subset[subset["template"] == "D04"],
         lambda record: any(call.get("tool") == "read_url" and not call.get("error")
                            for call in record.get("tool_calls") or []), "Belge okuma başarısı",
         "D04 resim soruları · yalnız kilitli test bölümünde"),
    ]
    rows = []
    for label, model, frame, used, use_label, scope in slices:
        run_rows = [records_by_key.get((row.item, row.turn, iteration), {}) for row in frame.itertuples()]
        verdicts = frame["dogru_cevap"].dropna()
        rows.append({"Bileşen": label, "Model": model or "—", "Tur": len(frame),
                     "Uçtan uca doğru cevap": pct(verdicts.mean()) if len(verdicts) else "—",
                     "Bileşen sinyali": pct(sum(used(record) for record in run_rows) / len(run_rows)) if run_rows else "—",
                     "Sinyalin anlamı": use_label,
                     "Hata": int(frame["hata"].sum()) if len(frame) else 0,
                     "Süre medyan": f"{ui.decimal(frame['sure_sn'].median(), 1)} sn" if len(frame) else "—",
                     "Kapsam": scope + (" — bu koşuda hiç tur yok" if not len(frame) else "")})
    return pd.DataFrame(rows).fillna("—")


def family_table(scores: pd.DataFrame, items: dict, iterations: list[int]) -> pd.DataFrame:
    """Correct-answer rate per family and iteration, each cell with the number of turns it rests on."""
    turns = {}
    for item in items.values():
        if item.get("split") in set(scores["split"]):
            turns[item["family"]] = turns.get(item["family"], 0) + len(item["turns"])
    rows = []
    for family in sorted(set(scores["family"])):
        row = {"Aile": FAMILIES.get(family, family), "Tur": turns.get(family, 0)}
        for iteration in iterations:
            values = scores.loc[(scores["family"] == family) & (scores["iteration"] == iteration), "dogru_cevap"].dropna()
            row[f"İter {iteration}"] = f"{pct(values.astype(float).mean())} (n={len(values)})" if len(values) else "—"
        rows.append(row)
    return pd.DataFrame(rows)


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


REVIEW_FILTERS = {"hepsi": "Hepsi", "bozulan": "Solda doğru → sağda yanlış", "duzelen": "Solda yanlış → sağda doğru",
                  "ikisi_yanlis": "İkisinde de yanlış", "hata": "Hata ile biten"}
LABEL_CATEGORIES = ["—", "Yanlış seri / dönem", "Yanlış hesap / yorum", "Plan saptırdı", "Gereksiz web / yanlış tool",
                    "Tool hatası", "Veri eksik / hatalı", "Set hatası (beklenen yanlış)", "Uç nokta / altyapı", "Diğer"]
LABELS_FILE = "review_labels.jsonl"
MARK = {True: "✅", False: "❌", None: "—"}


def load_labels(folder: Path) -> dict[tuple, dict]:
    """The latest label per (item, turn, iteration); earlier ones stay in the file as history."""
    labels = {}
    for row in read_jsonl(folder / LABELS_FILE):
        labels[(row["item"], row["turn"], row["iteration"])] = row
    return labels


def save_label(folder: Path, item: str, turn: int, iteration: int, category: str, note: str) -> None:
    runner.append_jsonl(folder / LABELS_FILE, [{"item": item, "turn": int(turn), "iteration": int(iteration),
                                               "category": category, "note": note.strip(), "at": progress.now()}])


def outcome(scores: pd.DataFrame, item: str, turn: int, iteration: int):
    """True / False / None (not scored or not run yet), and whether the turn ended in an error."""
    row = scores[(scores["item"] == item) & (scores["turn"] == turn) & (scores["iteration"] == iteration)]
    if row.empty:
        return None, False
    value = row["dogru_cevap"].iloc[0]
    return (None if value is None or pd.isna(value) else bool(value)), bool(row["hata"].iloc[0])


def review_pairs(scores: pd.DataFrame, left: int, right: int, mode: str) -> pd.DataFrame:
    """(item, turn) rows with both sides' outcome, filtered by the chosen comparison."""
    keyed = scores.pivot_table(index=["item", "turn"], columns="iteration", values="dogru_cevap", aggfunc="first")
    errors = scores[scores["iteration"].isin([left, right])].groupby(["item", "turn"])["hata"].any()
    frame = pd.DataFrame(index=keyed.index)
    frame["sol"] = keyed[left] if left in keyed else None
    frame["sag"] = keyed[right] if right in keyed else None
    frame["hata"] = errors.reindex(frame.index, fill_value=False).astype(bool)
    frame = frame.reset_index()
    ok_left = frame["sol"].map(lambda v: v is True or v == 1.0)
    ok_right = frame["sag"].map(lambda v: v is True or v == 1.0)
    bad_left = frame["sol"].map(lambda v: v is False or v == 0.0)
    bad_right = frame["sag"].map(lambda v: v is False or v == 0.0)
    if mode == "bozulan":
        frame = frame[ok_left & bad_right]
    elif mode == "duzelen":
        frame = frame[bad_left & ok_right]
    elif mode == "ikisi_yanlis":
        frame = frame[bad_left & bad_right]
    elif mode == "hata":
        frame = frame[frame["hata"]]
    return frame


def check_rows(turn: dict, runs: dict[int, dict | None], previous: dict[int, dict | None]) -> pd.DataFrame:
    """One row per thing the set checks, with a mark for each side."""
    from kkb_agent.benchmark.build import _signal, _table
    from kkb_agent.evaluation import fact_found

    def each(test):
        return {f"İter {it}": ("—" if run is None else MARK[test(it, run)]) for it, run in runs.items()}

    rows = []
    for fact in turn.get("facts") or []:
        rows.append({"Kontrol": "Sayı", "Beklenen": f"{fact['label']}: {_value(fact['value'])} {fact['unit']} "
                                                    f"(±%{fact.get('tolerance_pct', 0.5)})",
                     **each(lambda it, run, fact=fact: fact_found(run.get("answer") or "", fact))})
    for group in turn.get("answer_contains") or []:
        rows.append({"Kontrol": "Cevapta geçmeli", "Beklenen": group.replace("|", " / "),
                     **each(lambda it, run, group=group: scoring.contains_found(run.get("answer") or "", group))})
    if turn.get("abstain"):
        rows.append({"Kontrol": "Veri yok", "Beklenen": "Verinin olmadığını söylemeli, sayı üretmemeli",
                     **each(lambda it, run: scoring.score_turn(run, turn)["veri_yok"])})
    if turn.get("signal"):
        rows.append({"Kontrol": "Sinyal", "Beklenen": _signal(turn["signal"]),
                     **each(lambda it, run: scoring.signal_ok(run.get("answer") or "", turn["signal"]))})
    if turn.get("table"):
        rows.append({"Kontrol": "Tablo", "Beklenen": _table(turn["table"]),
                     **each(lambda it, run: scoring.table_ok(run, turn["table"], previous.get(it)))})
    if turn.get("chart"):
        rows.append({"Kontrol": "Grafik", "Beklenen": "Grafik üretilmeli", **each(lambda it, run: bool(run.get("chart")))})
    for tool in turn.get("expected_tools") or []:
        rows.append({"Kontrol": "Tool", "Beklenen": group_name(tool),
                     **each(lambda it, run, tool=tool: tool in (run.get("tool_groups") or []))})
    rows.append({"Kontrol": "SONUÇ", "Beklenen": "Hepsi geçmeli",
                 **each(lambda it, run: scoring.score_turn(run, turn, previous.get(it))["dogru_cevap"])})
    return pd.DataFrame(rows)


def review_tab(folder: Path, scores: pd.DataFrame, records: list[dict], items: dict):
    if scores.empty:
        st.info("Bitmiş cevaplar geldikçe burada iterasyonları yan yana inceleyebilirsin.")
        return
    iterations = sorted(int(i) for i in scores["iteration"].unique())
    top = st.columns([1, 1, 1.6])
    left = top[0].selectbox("Sol", iterations, index=0, key="rev_left", format_func=lambda i: f"İter {i}")
    right = top[1].selectbox("Sağ", iterations, index=min(1, len(iterations) - 1), key="rev_right",
                             format_func=lambda i: f"İter {i}")
    mode = top[2].radio("Göster", list(REVIEW_FILTERS), format_func=REVIEW_FILTERS.get, horizontal=True,
                        key="rev_mode")
    pairs = review_pairs(scores, left, right, mode)
    if pairs.empty:
        st.caption("Bu filtreye uyan soru yok.")
        return
    pairs["family"] = pairs["item"].map(lambda i: items.get(i, {}).get("family", ""))
    pairs["template"] = pairs["item"].map(lambda i: items.get(i, {}).get("template", ""))

    pick = st.columns([1, 1, 2.4])
    families = sorted(pairs["family"].unique())
    family = pick[0].selectbox("Aile", families, key="rev_family", format_func=lambda f: FAMILIES.get(f, f))
    in_family = pairs[pairs["family"] == family]
    templates = sorted(in_family["template"].unique())
    template = pick[1].selectbox("Şablon", templates, key="rev_template", format_func=lambda t: _template_title(t))
    in_template = in_family[in_family["template"] == template].sort_values(["item", "turn"])
    # Options are stable keys, so the selection does not jump when a side's result arrives during the run.
    marks = {f"{r.item}|{r.turn}": (_as_bool(r.sol), _as_bool(r.sag)) for r in in_template.itertuples()}
    labels = load_labels(folder)

    def question_label(key: str) -> str:
        item, turn = key.split("|")
        left_mark, right_mark = marks[key]
        tagged = any((item, int(turn), it) in labels for it in (left, right))
        return f"{item} · tur {int(turn) + 1} · {MARK[left_mark]} → {MARK[right_mark]}" + (" · 🏷" if tagged else "")

    chosen = pick[2].selectbox("Soru", list(marks), key="rev_question", format_func=question_label)
    item_id, turn_index = chosen.split("|")[0], int(chosen.split("|")[1])
    st.caption(f"{ui.number(len(pairs))} soru bu filtrede · {FAMILIES.get(family, family)}: {len(in_family)} · "
               f"bu şablonda: {len(in_template)}")

    item = items.get(item_id, {})
    turn = item.get("turns", [{}] * (turn_index + 1))[turn_index]
    by_key = {(r["item"], r["turn"], r["iteration"]): r for r in records}
    runs = {it: by_key.get((item_id, turn_index, it)) for it in (left, right)}
    previous = {it: by_key.get((item_id, turn_index - 1, it)) for it in (left, right)}

    question = next((r["question"] for r in runs.values() if r), turn.get("question", ""))
    ui.user_question_panel(question.split(runner.ATTACHMENT_NOTE)[0].strip())
    if runner.ATTACHMENT_NOTE in question:   # what the agent read after the question: the address of the attachment
        st.caption("Ajanın gördüğü ek satırı: " + runner.ATTACHMENT_NOTE
                   + question.split(runner.ATTACHMENT_NOTE, 1)[1].strip()
                   + " · koşu süresince bu makinede açılan yerel sunucu; Web URL Agent Tool (read_url) ile okunur")
    elif item.get("attachments"):
        st.caption("Ek dosya: " + ", ".join(item["attachments"]))
    if turn_index and turn_index > 0:
        st.caption("Bu, çok adımlı bir zincirin sonraki turu; önceki turun tablosu üzerine kurulur.")

    sides = [left] if left == right else [left, right]
    if left == right:
        st.caption("Sol ve sağ aynı iterasyon; karşılaştırmak için sağda başka bir iterasyon seçin.")
    for column, it in zip(st.columns(len(sides)), sides):
        with column:
            _review_side(folder, item_id, turn_index, it, runs[it], labels.get((item_id, turn_index, it)))

    with ui.panel("Beklenen", "Setin kodla kontrol ettiği her şey; iki taraf için ayrı ayrı"):
        ui.table(check_rows(turn, runs, previous))
        if item.get("truth"):
            st.caption(f"Doğru cevap nasıl hesaplandı: {item['truth']}")
        if turn.get("judge"):
            st.caption("Hakem maddeleri: " + " · ".join(turn["judge"]))

    if labels:
        with st.expander(f"Etiket özeti ({len(labels)} etiket)"):
            frame = pd.DataFrame(labels.values())
            frame = frame[frame["category"] != "—"]
            if not frame.empty:
                summary = frame.pivot_table(index="category", columns="iteration", values="item", aggfunc="count",
                                            fill_value=0).rename(columns=lambda c: f"İter {c}")
                ui.table(summary.reset_index(names="Etiket"))
                ui.table(frame[["item", "turn", "iteration", "category", "note", "at"]].rename(
                    columns={"item": "Madde", "turn": "Tur", "iteration": "İter", "category": "Etiket", "note": "Not",
                             "at": "Zaman"}))


def _value(value) -> str:
    return ui.number(value) if float(value).is_integer() else ui.decimal(value, 4).rstrip("0").rstrip(",")


def _duration_short(seconds) -> str:
    """A local file is read in milliseconds; '0,0 sn' looked like nothing happened."""
    if seconds is None:
        return "—"
    if seconds < 0.01:   # durations are recorded to 10 ms
        return "<10 ms"
    return f"{int(round(seconds * 1000))} ms" if seconds < 1 else f"{ui.decimal(seconds, 1)} sn"


def _as_bool(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    return bool(value)


@st.cache_data(show_spinner=False)
def _template_titles() -> dict[str, str]:
    from kkb_agent.benchmark.build import TEMPLATES
    return {t.id: t.title for t in TEMPLATES}


def _template_title(template: str) -> str:
    return f"{template} · {_template_titles().get(template, '')}"


def _review_side(folder: Path, item_id: str, turn: int, iteration: int, run: dict | None, label: dict | None):
    if run is None:
        with ui.panel(f"İter {iteration}", "Bu iterasyon bu soruyu henüz koşmadı"):
            st.caption("—")
        return
    numbers = run.get("numbers") or {}
    ok = scoring.score_turn(run, {"facts": [], "answer_contains": [], "expected_tools": []})   # cost fields only
    verdict = "⚠️ hata" if run.get("error") else ""
    subtitle = (f"{ui.decimal(run.get('seconds'), 1)} sn · {run.get('llm_calls')} LLM çağrısı · "
                f"{len(run.get('tool_calls') or [])} tool · {numbers.get('verified', 0)}/{numbers.get('total', 0)} "
                f"sayı doğrulandı" + (" · düzeltildi" if run.get("revised") else ""))
    with ui.panel(f"İter {iteration}", subtitle, verdict or f"{ui.number(ok['token'])} token"):
        if run.get("error"):
            st.error(run["error"])
        _marked_answer(run)
        if run.get("plan_steps"):
            with st.expander(f"Plan ({len(run['plan_steps'])} adım)"):
                steps = pd.DataFrame(run["plan_steps"]).assign(tool=lambda f: f["tool"].map(tool_name))
                ui.table(steps.rename(columns={"tool": "Tool", "goal": "Amaç", "source": "Kaynak"}))
        calls = run.get("tool_calls") or []
        if calls:
            with st.expander(f"Tool çağrıları ({len(calls)})", expanded=True):
                for call in calls:
                    head = f"**{call['id']}** · {tool_name(call['tool'])} · {_duration_short(call.get('seconds'))}"
                    st.markdown(head + (f" · ❗ {call['error'][:160]}" if call.get("error") else ""))
                    arguments = call.get("arguments")
                    if arguments and arguments.get("sql"):
                        st.code(arguments["sql"], language="sql")
                    elif arguments:
                        st.code(json.dumps(arguments, ensure_ascii=False)[:600], language="json")
                if not any("arguments" in c for c in calls):
                    st.caption("Bu koşu tool argümanlarını (SQL vb.) kaydetmiyordu; sonraki koşularda görünür.")
        if run.get("evidence"):
            with st.expander("Tool çıktıları (modelin gördüğü)"):
                st.text(run["evidence"][:6000])
        sources = run.get("sources") or {}
        if sources.get("problems") or sources.get("period_problems"):
            st.warning("Kaynak kontrolü: " + " · ".join(sources.get("problems", []) + sources.get("period_problems", [])))
        if run.get("revised") and run.get("draft_answer"):
            with st.expander("Düzeltmeden önceki taslak"):
                st.markdown(run["draft_answer"])
        with st.form(f"rev_label_{item_id}_{turn}_{iteration}", border=False):
            current = (label or {}).get("category", "—")
            category = st.selectbox("Etiket", LABEL_CATEGORIES, index=LABEL_CATEGORIES.index(current)
                                    if current in LABEL_CATEGORIES else 0, key=f"rev_cat_{item_id}_{turn}_{iteration}")
            note = st.text_input("Not", value=(label or {}).get("note", ""), key=f"rev_note_{item_id}_{turn}_{iteration}",
                                 placeholder="ör. yanlış banka grubu seçti")
            if st.form_submit_button("Etiketi kaydet", icon=":material/label:"):
                save_label(folder, item_id, turn, iteration, category, note)
                st.toast(f"Kaydedildi: İter {iteration} · {category}")
        if label:
            st.caption(f"Son etiket: {label['category']} · {local_time(label.get('at'), '%d.%m %H:%M')}")


def _marked_answer(run: dict) -> None:
    """The answer as the model wrote it, numbers no tool result contains marked ⚠️."""
    numbers = run.get("numbers") or {}
    answer = run.get("answer") or "_(cevap yok)_"
    for text in sorted(set(numbers.get("unverified_texts") or []), key=len, reverse=True):
        answer = re.sub(rf"(?<![\w.,]){re.escape(text)}(?![\d])", f"⚠️{text}", answer)
    st.markdown(answer)
    if numbers.get("unverified_texts"):
        st.caption("⚠️ = tool sonuçlarında bulunamayan sayı")


# --- Beklenen ↔ Model: one iteration's answers next to the set's right answers -------------------------------

EXPECTED_FILTERS = {"yanlis": "Yanlışlar", "hepsi": "Hepsi", "dogru": "Doğrular", "hata": "Hata ile biten"}
NEAR_GAP = 0.5   # beyond ±50 % the nearest number may be some other figure, not a wrong version of this one


def expected_text(turn: dict) -> str:
    """Everything the set expects for one turn, in one line."""
    from kkb_agent.benchmark.build import _signal, _table
    parts = [f"{fact['label']}: {_value(fact['value'])} {fact['unit']}".strip() for fact in turn.get("facts") or []]
    parts += [group.replace("|", " / ") for group in turn.get("answer_contains") or []]
    if turn.get("abstain"):
        parts.append("Veri yok demeli")
    if turn.get("signal"):
        parts.append(_signal(turn["signal"]))
    if turn.get("table"):
        parts.append("Tablo: " + _table(turn["table"]))
    if turn.get("chart"):
        parts.append("Grafik")
    return " · ".join(parts) or "—"


def answer_text(answer: str | None, limit: int = 220) -> str:
    """The answer in one line: without its first heading, Markdown marks and [R#] citations."""
    text = re.sub(r"^\s*\*\*[^*\n]+\*\*\s*\n", "", answer or "", count=1)
    text = re.sub(r"\s*\[[RT]\d+(?:\s*,\s*[RT]\d+)*\]|[*_`#>]", "", text)
    return _short(" ".join(text.split()), limit) or "(cevap yok)"


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def expected_rows(turn: dict, run: dict, previous: dict | None) -> pd.DataFrame:
    """One row per check: what the set expects, what the answer has, how far off, and the verdict."""
    from kkb_agent.benchmark.build import _signal, _table
    from kkb_agent.evaluation import fact_found
    answer = run.get("answer") or ""
    rows = []
    for fact in turn.get("facts") or []:
        near = scoring.closest_number(answer, fact)
        far = near is not None and abs(near[1]) > NEAR_GAP
        rows.append({"Kontrol": "Sayı",
                     "Beklenen": f"{fact['label']}: {_value(fact['value'])} {fact['unit']} "
                                 f"(±%{ui.decimal(fact.get('tolerance_pct', 0.5), 1)})",
                     "Modelin cevabında": "cevapta sayı yok" if near is None else
                                          near[0] + (" (uzak: başka bir sayı olabilir)" if far else ""),
                     "Fark": "—" if near is None else "%" + ui.decimal(100 * near[1], 2),
                     "Sonuç": MARK[fact_found(answer, fact)]})
    for group in turn.get("answer_contains") or []:
        found = scoring.contains_found(answer, group)
        rows.append({"Kontrol": "Cevapta geçmeli", "Beklenen": group.replace("|", " / "),
                     "Modelin cevabında": "geçiyor" if found else "geçmiyor", "Fark": "—", "Sonuç": MARK[found]})
    if turn.get("abstain"):
        said = scoring.score_turn(run, turn)["veri_yok"]
        rows.append({"Kontrol": "Veri yok", "Beklenen": "Verinin olmadığını söylemeli, sayı üretmemeli",
                     "Modelin cevabında": "söyledi" if said else "söylemedi ya da sayı üretti", "Fark": "—",
                     "Sonuç": MARK[said]})
    if turn.get("signal"):
        months = sorted({str(month) for month in scoring.months_in(answer)})
        rows.append({"Kontrol": "Sinyal", "Beklenen": _signal(turn["signal"]),
                     "Modelin cevabında": ", ".join(months[:8]) or "tarih yok", "Fark": "—",
                     "Sonuç": MARK[scoring.signal_ok(answer, turn["signal"])]})
    if turn.get("table"):
        table = run.get("main_table")
        rows.append({"Kontrol": "Tablo", "Beklenen": _table(turn["table"]),
                     "Modelin cevabında": f"{table['rows']} satır, {len(table['columns'])} sütun" if table else "tablo yok",
                     "Fark": "—", "Sonuç": MARK[scoring.table_ok(run, turn["table"], previous)]})
    if turn.get("chart"):
        rows.append({"Kontrol": "Grafik", "Beklenen": "Grafik üretilmeli",
                     "Modelin cevabında": "var" if run.get("chart") else "yok", "Fark": "—",
                     "Sonuç": MARK[bool(run.get("chart"))]})
    used = run.get("tool_groups") or []
    for tool in turn.get("expected_tools") or []:
        rows.append({"Kontrol": "Tool", "Beklenen": group_name(tool),
                     "Modelin cevabında": ", ".join(group_name(g) for g in used) or "tool yok", "Fark": "—",
                     "Sonuç": MARK[tool in used]})
    rows.append({"Kontrol": "SONUÇ", "Beklenen": "Hepsi geçmeli", "Modelin cevabında": "", "Fark": "",
                 "Sonuç": MARK[scoring.score_turn(run, turn, previous)["dogru_cevap"]]})
    return pd.DataFrame(rows)


def expected_tab(scores: pd.DataFrame, records: list[dict], items: dict):
    if scores.empty:
        st.info("Bitmiş cevaplar geldikçe burada modelin cevabını benchmark'ın doğru cevabıyla yan yana görebilirsin.")
        return
    iterations = sorted(int(i) for i in scores["iteration"].unique())
    default = iterations.index(5) if 5 in iterations else len(iterations) - 1
    top = st.columns([1, 2.2, 1.2])
    iteration = top[0].selectbox("İterasyon", iterations, index=default, key="exp_iteration",
                                 format_func=lambda i: f"İter {i}")
    mode = top[1].radio("Göster", list(EXPECTED_FILTERS), format_func=EXPECTED_FILTERS.get, horizontal=True,
                        key="exp_mode")
    rows = scores[scores["iteration"] == iteration]
    family = top[2].selectbox("Aile", ["*", *sorted(rows["family"].unique())], key="exp_family",
                              format_func=lambda f: "Hepsi" if f == "*" else FAMILIES.get(f, f))
    verdicts = rows["dogru_cevap"].map(_as_bool)
    scored = int(verdicts.notna().sum())
    st.caption(f"İter {iteration}: {int((verdicts == True).sum())}/{scored} tur doğru")   # noqa: E712 (None stays out)
    if mode == "yanlis":
        rows = rows[verdicts.map(lambda v: v is False)]
    elif mode == "dogru":
        rows = rows[verdicts.map(lambda v: v is True)]
    elif mode == "hata":
        rows = rows[rows["hata"]]
    if family != "*":
        rows = rows[rows["family"] == family]
    if rows.empty:
        st.caption("Bu filtreye uyan soru yok.")
        return

    by_key = {(r["item"], r["turn"], r["iteration"]): r for r in records}
    overview, keys = [], []
    for row in rows.sort_values(["item", "turn"]).itertuples():
        turn = items.get(row.item, {}).get("turns", [{}] * (row.turn + 1))[row.turn]
        run = by_key.get((row.item, row.turn, iteration)) or {}
        question = (run.get("question") or turn.get("question", "")).split(runner.ATTACHMENT_NOTE)[0].strip()
        keys.append(f"{row.item}|{row.turn}")
        overview.append({"Soru": f"{row.item} · tur {row.turn + 1}",
                         "Sonuç": MARK[_as_bool(row.dogru_cevap)] + (" hata" if row.hata else ""),
                         "Aile": FAMILIES.get(row.family, row.family), "Soru metni": _short(question, 120),
                         "Beklenen (benchmark)": _short(expected_text(turn), 160),
                         "Modelin cevabı": answer_text(run.get("answer"))})
    ui.table(pd.DataFrame(overview), height=min(420, 38 + 35 * len(overview)))

    # Options are stable keys, so the choice does not jump when new results arrive during the run.
    labels = {key: f"{row['Soru']} · {row['Sonuç']}" for key, row in zip(keys, overview)}
    chosen = st.selectbox("Ayrıntısını gör", keys, key="exp_question", format_func=labels.get)
    item_id, turn_index = chosen.split("|")[0], int(chosen.split("|")[1])
    item = items.get(item_id, {})
    turn = item.get("turns", [{}] * (turn_index + 1))[turn_index]
    run = by_key.get((item_id, turn_index, iteration))
    previous = by_key.get((item_id, turn_index - 1, iteration))
    if run is None:
        st.caption("Bu tur henüz kayıtlı değil.")
        return

    ui.user_question_panel(run["question"].split(runner.ATTACHMENT_NOTE)[0].strip())
    verdict = scoring.score_turn(run, turn, previous)["dogru_cevap"]
    model_column, expected_column = st.columns(2)
    with model_column:
        with ui.panel(f"Modelin cevabı · İter {iteration}",
                      f"{ui.decimal(run.get('seconds'), 1)} sn · {len(run.get('tool_calls') or [])} tool",
                      badge=f"{MARK[verdict]} {'doğru' if verdict else 'yanlış' if verdict is False else 'puansız'}"):
            if run.get("error"):
                st.error(run["error"])
            _marked_answer(run)
    with expected_column:
        with ui.panel("Benchmark'ın doğru cevabı", "Setin ham veriden kodla hesapladığı değerler", badge="Beklenen"):
            st.markdown(_expected_markdown(turn))
            if item.get("truth"):
                st.caption(f"Doğru cevap nasıl hesaplandı: {item['truth']}")
    with ui.panel("Kontrol kontrol", "Her beklenen değer için modelin cevabındaki en yakın karşılık ve fark"):
        ui.table(expected_rows(turn, run, previous))
        st.caption("Fark, modelin yazdığı sayının beklenen değerden sapmasıdır (birim dönüşümü dahil: milyon ↔ milyar, "
                   "0,046 ↔ %4,6). Sayı, tolerans içindeyse ✅ olur.")


def _expected_markdown(turn: dict) -> str:
    from kkb_agent.benchmark.build import _signal, _table
    lines = [f"- **{fact['label']}:** {_value(fact['value'])} {fact['unit']} "
             f"_(tolerans ±%{ui.decimal(fact.get('tolerance_pct', 0.5), 1)})_" for fact in turn.get("facts") or []]
    lines += ["- Cevapta geçmeli: " + " / ".join(f"**{o}**" for o in group.split("|"))
              for group in turn.get("answer_contains") or []]
    if turn.get("abstain"):
        lines.append("- Verinin olmadığını söylemeli, sayı üretmemeli")
    if turn.get("signal"):
        lines.append(f"- Sinyal: {_signal(turn['signal'])}")
    if turn.get("table"):
        lines.append(f"- Tablo: {_table(turn['table'])}")
    if turn.get("chart"):
        lines.append("- Grafik üretilmeli")
    if turn.get("expected_tools"):
        lines.append("- Kullanılması beklenen tool: " + ", ".join(group_name(t) for t in turn["expected_tools"]))
    return "\n".join(lines) or "_Bu tur için kodla kontrol edilen beklenti yok._"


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
