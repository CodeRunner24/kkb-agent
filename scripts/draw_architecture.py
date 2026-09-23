"""Draw the end-to-end architecture of iteration 8 as a 16:9 slide: docs/diagrams/mimari_akis.svg and .png.

    python scripts/draw_architecture.py

The SVG is written by hand (fixed coordinates) so the slide stays readable; Playwright turns it into a 2x PNG.
The scenario results are the connected demo questions on iteration 8; the rehearsal score is iteration 7's (puanlama.json).
"""
import json
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "diagrams"
SCORES = ROOT / "outputs" / "demo_prova_hizli" / "kiyas_v3dizin_iter2567" / "puanlama.json"
# The demo's connected scenarios, asked word for word on iteration 8 (outputs/sohbet_kayitlari/test_iter8_*).
SCENARIOS = (("Mevduat → reel → faiz → TEFAS", "5/5"), ("Taşıt kredisi → faiz", "2/2"))
W, H = 1920, 1080
FONT = "Segoe UI, Arial, sans-serif"

# (stroke, fill) per role; the legend uses the same pairs
CODE = ("#047857", "#ECFDF5")
MODEL = ("#4338CA", "#EEF2FF")
DATA = ("#1D4ED8", "#EFF6FF")
WEB = ("#0F766E", "#F0FDFA")
ANALYSIS = ("#475569", "#F8FAFC")
OUTPUT = ("#B45309", "#FFFBEB")
USER = ("#6D28D9", "#F5F3FF")
LAYERS = {"Raw": ("#6B7280", "#F3F4F6"), "Bronze": ("#B45309", "#FEF3C7"),
          "Silver": ("#475569", "#E2E8F0"), "Gold": ("#A16207", "#FEF08A")}
INK, MUTED, LINE = "#0F172A", "#475569", "#64748B"

parts: list[str] = []


def text(x, y, value, size=15, weight=400, color=INK, anchor="start", italic=False):
    style = ' font-style="italic"' if italic else ""
    parts.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" '
                 f'text-anchor="{anchor}"{style}>{escape(value)}</text>')


def box(x, y, w, h, colors, radius=10, dashed=False, width=2):
    stroke, fill = colors
    dash = ' stroke-dasharray="6 5"' if dashed else ""
    parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" '
                 f'stroke="{stroke}" stroke-width="{width}"{dash}/>')


def card(x, y, w, h, colors, title, lines=(), size=14, title_size=17, tag=None, center=False):
    box(x, y, w, h, colors)
    tx, anchor = (x + w / 2, "middle") if center else (x + 14, "start")
    text(tx, y + 27, title, title_size, 600, colors[0], anchor)
    for i, line in enumerate(lines):
        text(tx, y + 50 + i * (size + 5), line, size, 400, INK, anchor)
    if tag:
        label, tag_colors = tag
        tw = 9 + len(label) * 7.4
        parts.append(f'<rect x="{x + w - tw - 8}" y="{y + h - 26}" width="{tw}" height="19" rx="9" '
                     f'fill="{tag_colors[0]}"/>')
        text(x + w - tw / 2 - 8, y + h - 12, label, 11.5, 700, "#FFFFFF", "middle")


def arrow(path, color=LINE, dashed=False, both=False, width=2):
    dash = ' stroke-dasharray="7 6"' if dashed else ""
    start = ' marker-start="url(#head)"' if both else ""
    parts.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{width}"{dash}{start} '
                 f'marker-end="url(#head)"/>')


def section(x, y, value):
    text(x, y, value.upper(), 13, 700, MUTED)


def scores() -> dict:
    runs = json.loads(SCORES.read_text(encoding="utf-8"))["kosular"]
    return {(run["model"], run["iterasyon"]): run for run in runs}


def draw() -> str:
    parts.clear()
    runs = scores()
    deepseek, qwen = runs[("deepseek", 7)], runs[("qwen", 7)]

    # title
    text(40, 62, "KKB Agentic Analiz · uçtan uca akış (İter 8)", 34, 700)
    text(40, 98, "Model rakam uydurmaz: model planlar ve araç seçer, veriyi DuckDB getirir, hesabı SQL yapar, "
                 "cevaptaki her sayıyı kod kaynağında arar.", 18, 400, MUTED)

    # 1 sources
    section(40, 200, "Kaynaklar")
    card(40, 215, 230, 95, DATA, "BDDK", ["haftalık · aylık", "FinTürk (il bazında)"])
    card(40, 330, 230, 80, DATA, "TCMB EVDS", ["faiz · TÜFE · konut"])
    card(40, 640, 230, 125, WEB, "Sohbette verilen URL", ["PDF · Excel · CSV", "HTML · PNG / JPG", "dosya yükleme yok"])

    # 2 lakehouse
    section(320, 200, "Lakehouse")
    box(320, 215, 260, 310, DATA, radius=12)
    text(336, 243, "DuckDB + DuckLake", 17, 600, DATA[0])
    layers = [("Raw", "özgün dosyalar"), ("Bronze", "hücre ve gözlem"),
              ("Silver", "temiz seri + katalog"), ("Gold", "konut finansmanı")]
    for i, (name, note) in enumerate(layers):
        y = 260 + i * 58
        box(336, y, 228, 44, LAYERS[name], radius=8, width=1.5)
        text(350, y + 28, name, 15, 700, LAYERS[name][0])
        text(420, y + 28, note, 13.5, 400, INK)
        if i:
            arrow(f"M450 {y - 14} L450 {y - 1}", width=1.5)
    text(336, 512, "31.464 seri · 9,2 milyon gözlem", 13, 400, MUTED)
    card(320, 545, 260, 78, DATA, "Arama dizini", ["Qwen3-Embedding-8B · 31.488 dok."], size=13.5)
    card(320, 800, 260, 100, CODE, "✓ Veri doğrulama", ["Ham → Gold 32,7 milyon değer", "bağımsız hesap · 0 hata"],
         size=13.5)
    arrow("M270 262 C295 262 300 282 334 282")
    arrow("M270 370 C300 370 300 290 334 286")

    # 3 agent
    section(752, 200, "Agent · İter 8 · DeepSeek-V4.1-Flash")
    box(630, 215, 980, 700, ("#94A3B8", "#FFFFFF"), radius=14, width=1.5)
    box(650, 128, 560, 58, USER, radius=29)
    text(930, 153, "💬 Kullanıcı sorusu", 17, 600, USER[0], "middle")
    text(930, 175, "+ sohbet hafızası: son 6 tur, veri seti soru soru büyür (T1, T2 …)", 13.5, 400, INK, "middle")
    arrow("M736 186 L736 238")

    steps = [
        ("① Kurulum kontrolü", ["dizin v1, kırılım", "eşleştirme, reranker", "açık değilse durur"],
         ("KOD", CODE)),
        ("② Katalog araması", ["60 aday → il / banka", "grubu öne → reranker", "ilk 10 = R1"],
         ("KOD + RERANKER", CODE)),
        ("③ Analiz planı", ["JSON: araç, seri,", "dönem, kontrol,", "çıktı türü"], ("MODEL", MODEL)),
        ("④ Araç döngüsü", ["araç çağır → sonucu", "gör → yeterse yaz", "en fazla 10 tur"], ("MODEL", MODEL)),
        ("⑤ Kod kontrolü", ["önceki tabloyla tutarlı", "istenen adres kullanıldı", "her sayı araç sonucunda"],
         ("KOD", CODE)),
    ]
    for i, (title, lines, tag) in enumerate(steps):
        x = 650 + i * 192
        card(x, 240, 172, 165, tag[1], title, lines, size=13.5, title_size=16, tag=tag)
        if i:
            arrow(f"M{x - 20} 310 L{x - 2} 310")

    # tools, under step 4
    arrow("M1290 407 L1290 458", MODEL[0], both=True)
    text(1300, 438, "çağrı ⇄ sonuç", 13, 600, MODEL[0])
    box(650, 460, 690, 435, ("#CBD5E1", "#F8FAFC"), radius=12, width=1.5)
    text(668, 488, "6 araç grubu · JSON şemalı function calling", 16, 600, INK)
    card(668, 505, 320, 110, DATA, "Lakehouse Tool", ["search_catalog · get_series (+ gruplar)",
                                                     "run_sql (salt okunur) · extend_table",
                                                     "to_real: reel hesap kodda"], size=13.5)
    card(668, 628, 320, 176, WEB, "Web URL Agent Tool *", ["read_url: ucuzdan pahalıya", "metin → OCR → görsel model",
                                                          "inspect / interact_page: formu", "doldur → JSON · CSV · tablo",
                                                          "to_monthly · read_bddk_monthly"], size=13.5)
    card(668, 816, 320, 68, WEB, "Web Search Tool *", ["güncel bilgi, belge adresi"], size=13.5)
    card(1008, 505, 314, 86, ANALYSIS, "Anomali Tool", ["STL + robust z-skoru"], size=13.5)
    card(1008, 605, 314, 86, ANALYSIS, "Change Detection Tool", ["kırılma, rejim değişikliği (ruptures)"], size=13.5)
    card(1008, 705, 314, 86, ANALYSIS, "Causality Tool", ["Toda–Yamamoto Granger", ], size=13.5)
    text(1010, 822, "* Web araçları yalnızca soruda adres", 13, 400, MUTED, italic=True)
    text(1010, 842, "  ya da web ifadesi varsa sunulur;", 13, 400, MUTED, italic=True)
    text(1010, 862, "  hangi araçların sunulacağına kod karar verir.", 13, 400, MUTED, italic=True)

    # rules the code enforces
    box(1360, 460, 230, 435, CODE, radius=12)
    text(1376, 488, "Kodda, promptta değil", 16, 600, CODE[0])
    rules = [("run_sql yalnızca", "SELECT, salt okunur"), ("web içeriği", "“untrusted” veri"),
             ("kırılım grupları", "toplamı = Toplam"), ("reel = nominal ×", "TÜFE(baz) ÷ TÜFE(ay)"),
             ("veri bilgisi (birim,", "dönem) araç sonucunda"), ("promptta 3 genel ilke,", "hataya göre kural yok")]
    for i, (first, second) in enumerate(rules):
        y = 522 + i * 62
        text(1378, y, "•", 15, 700, CODE[0])
        text(1392, y, first, 14)
        text(1392, y + 19, second, 14)

    # data into the tools
    arrow("M580 440 C625 440 620 545 666 545", DATA[0])
    arrow("M580 590 C620 590 625 575 666 575", DATA[0])
    arrow("M270 702 C470 702 470 700 666 700", WEB[0])
    text(598, 690, "indir · oku", 12.5, 600, WEB[0], "middle")

    # 4 output
    section(1660, 200, "Çıktı")
    card(1660, 240, 220, 170, OUTPUT, "📊 Cevap", ["Özet · tablo · grafik", "kaynak [R1, R2 …]",
                                                 "sayı kontrolü: Doğrulama", "çıktı türünü kod seçer"], size=13.5)
    arrow("M1590 322 L1658 322")
    card(1660, 440, 220, 80, OUTPUT, "Rapor ajanı", ["Markdown rapor · .md .zip"], size=13.5)
    arrow("M1770 410 L1770 438")
    card(1660, 550, 220, 125, USER, "Streamlit arayüzü", ["sohbet · numaralı adımlar", "araç girdi / çıktısı",
                                                          "veri gezgini · kıyas"], size=13.5)
    arrow("M1770 520 L1770 548")
    # the answer's table comes back as T1, T2 … in the next question
    arrow("M1880 612 L1902 612 L1902 112 L1180 112 L1180 126", USER[0], dashed=True)
    text(1540, 104, "sonraki soru: önceki tablolar T1, T2 … SQL ile", 13, 600, USER[0], "middle")

    box(1660, 705, 220, 210, ("#CBD5E1", "#F8FAFC"), radius=12, width=1.5)
    text(1676, 732, "Bağlı demo senaryoları", 15, 600, INK)
    for i, (name, result) in enumerate(SCENARIOS):
        y = 770 + i * 58
        text(1676, y, name, 13.5, 600, MUTED)
        text(1676, y + 28, result, 24, 700, CODE[0])
        text(1760, y + 28, "soru doğru", 14, 600, INK)
    accuracy = f"%{deepseek['dogruluk']:.1f}".replace(".", ",")
    text(1676, 888, f"İter 7 provası (28 soru): {accuracy}", 12.5, 400, MUTED)
    text(1676, 905, "İter 8 · DeepSeek", 12.5, 400, MUTED)

    # legend
    legend = [("kod karar verir", CODE), ("model karar verir", MODEL), ("veri", DATA), ("web / belge", WEB),
              ("analiz", ANALYSIS), ("çıktı", OUTPUT), ("kullanıcı", USER)]
    x = 40
    for label, colors in legend:
        box(x, 962, 22, 16, colors, radius=4)
        text(x + 30, 975, label, 14, 400, MUTED)
        x += 50 + len(label) * 7.6
    text(1880, 975, "Kod: kkb_agent/agents/iter8/ · araçlar: kkb_agent/tools/", 13, 400, MUTED, "end")

    defs = (f'<defs><marker id="head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="context-stroke"/></marker></defs>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
            f'font-family="{FONT}">{defs}<rect width="{W}" height="{H}" fill="#FFFFFF"/>' + "".join(parts) + "</svg>")


def main() -> None:
    from playwright.sync_api import sync_playwright
    svg = draw()
    (OUT / "mimari_akis.svg").write_text(svg, encoding="utf-8")
    html = f'<html><body style="margin:0">{svg}</body></html>'
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=2)
        page.set_content(html)
        page.screenshot(path=str(OUT / "mimari_akis.png"), clip={"x": 0, "y": 0, "width": W, "height": H})
        browser.close()
    print(OUT / "mimari_akis.png")


if __name__ == "__main__":
    main()
