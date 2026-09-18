"""The scorecard (docs/benchmark-spec.md §1): one row per capability, one column per iteration.

Only the definitions live here; scoring code comes in the next step (spec §5, step 4).
"""
import pandas as pd

from kkb_agent.benchmark.schema import CAPABILITIES

ITERATIONS = ["İter 0 (tool'suz)", "İter 1", "İter 2", "İter 3", "İter 4", "İter 5", "İter 6 (hızlı)"]

METRICS = [
    # capability, metric, how it is measured, scorer, item fields it uses
    (1, "Doğru seri / dönem", "Çalışan tool çağrılarında beklenen seri kimliği ve ay aralığı var mı", "Kod", "truth, facts"),
    (1, "Beklenen varlık cevapta", "Ay, il veya banka grubu adı cevapta geçiyor mu (answer_contains)", "Kod", "answer_contains"),
    (2, "Adım tamlığı", "Çok adımlı sorularda her turun beklenen sayıları ve tablo işlemi yapıldı mı", "Kod", "turns, table"),
    (2, "Plan yorumu", "Adım sırası ve yöntem seçimi mantıklı mı", "Judge", "judge"),
    (3, "Beklenen tool", "expected_tools içindeki gruplar hatasız çalıştı mı", "Kod", "expected_tools"),
    (3, "Gereksiz / tekrar çağrı", "Aynı argümanla tekrar veya soruyla ilgisiz tool çağrısı oranı", "Kod", "iz (trace)"),
    (4, "Sayı doğruluğu", "Her fact toleransı içinde cevapta var mı", "Kod", "facts"),
    (4, "Tarih doğruluğu", "Anomali ayı tam, kırılma ±2 ay, gerçek olay penceresi içinde; kontrol serisinde bulgu yok",
     "Kod", "signal"),
    (4, "Veri yok demek", "abstain=true sorularda sayı üretmeden 'veri yok' demek", "Kod", "abstain"),
    (5, "Uydurma sayı oranı", "Cevaptaki sayılardan tool çıktılarında karşılığı olmayanların oranı", "Kod", "iz (trace)"),
    (5, "Atıf kapsamı", "Yanında [R#] olan sayı / tüm sayı", "Kod", "iz (trace)"),
    (5, "Atıf doğruluğu", "Atıf yapılan sonuç o sayıyı gerçekten içeriyor mu", "Kod", "iz (trace)"),
    (6, "Net cevap, tamlık, doğru yorum", "Rubrik maddeleri tek tek GEÇTİ / KALDI / BİLİNMİYOR", "Judge", "judge"),
    (6, "İstenen tablo / grafik", "Tablo satır sayısı, önceki sütunlar korunmuş mu, grafik üretildi mi", "Kod", "table, chart"),
    (7, "Yeni girdi farkı", "Kilitli testte yeni şablonlar (L12, Z03, D04) ile bilinen şablonlar arasındaki başarı farkı",
     "Kod", "template, split"),
    (0, "Maliyet", "Süre p50 / p95, token, LLM çağrısı", "Kod", "iz (trace)"),
]

STATISTICS = [
    ("Aralık", "Wilson (oranlar); küçük setlerde normal yaklaşım ve bootstrap dar çıkar (Bowyer et al. ICML 2025)"),
    ("Kümeleme", "Aynı şablondan gelen sorular bağımsız değil; hata payı şablon bazında kümelenir (Miller 2024)"),
    ("Karşılaştırma", "Eşleştirilmiş; planlı farklar 2↔1, 3↔2, 4↔3; işaret / Wilcoxon + Holm düzeltmesi"),
    ("Güvenilirlik", "60 soruluk alt kümede 3 tekrar (pass^3)"),
    ("Taban çizgisi", "İter 0 = tool'suz Qwen (ABC R.13)"),
    ("Judge", "Tek madde / çağrı, alıntı zorunlu, iterasyon etiketi gizli; insanla kappa ≥ 0,6 olmayan madde kullanılmaz"),
]


def metrics_table() -> pd.DataFrame:
    return pd.DataFrame([{"#": str(c) if c else "+", "Yetenek": CAPABILITIES.get(c, "Maliyet"), "Metrik": m, "Nasıl ölçülür": how,
                          "Puanlayan": scorer, "Kullandığı alan": fields} for c, m, how, scorer, fields in METRICS])


def empty_scorecard(questions: pd.DataFrame) -> pd.DataFrame:
    """Rows = capabilities with their question counts; iteration cells stay empty until a run exists."""
    rows = []
    for number, name in CAPABILITIES.items():
        count = int(questions.capabilities.map(lambda caps: number in caps).sum())
        rows.append({"Yetenek": f"{number}. {name}", "Soru": count, **{it: None for it in ITERATIONS}})
    return pd.DataFrame(rows)
