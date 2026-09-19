"""Silver writes one spelling per value (docs/lakehouse/kurallar.md, Kural 7), chosen by rule."""
import duckdb
import pandas as pd

from kkb_agent.lakehouse.silver import spellings


def test_spellings_of_one_value_share_a_key_in_python_and_sql():
    groups = [["SEKTÖR", "Sektör"], ["KATILIM", "Katılım"], ["KALKINMA VE YATIRIM", "Kalkınma ve Yatırım"],
              ["YERLİ ÖZEL", "Yerli Özel"], ["Mevduat - Kamu", "Mevduat-Kamu"], ["TOPLAM", "Toplam"],
              ["İkiyüzelli Bin -Bir Milyon  TL Arası", "İkiyüzelli Bin-Bir Milyon TL Arası"]]
    con = duckdb.connect()
    for group in groups:
        keys = {spellings.key(v) for v in group} | {con.execute(f"SELECT {spellings.key_sql('?')}", [v]).fetchone()[0]
                                                   for v in group}
        assert len(keys) == 1, group
    assert spellings.key("Kamu") != spellings.key("Katılım")


def test_the_spelling_used_by_most_series_wins_and_capitals_lose_a_tie():
    con = duckdb.connect()
    con.execute("""CREATE TABLE src AS SELECT * FROM (VALUES
        ('a', 'Sektör', 'Toplam', NULL), ('b', 'Sektör', 'TOPLAM', NULL), ('c', 'SEKTÖR', 'Toplam', NULL),
        ('d', 'Mevduat - Kamu', 'TP', NULL), ('e', 'KAMU', 'TP', NULL), ('f', 'Kamu', 'TP', NULL))
        t(series_id, bank_group, breakdown, unit)""")
    chosen = dict(con.execute(f"WITH {spellings.ctes('src').strip()} SELECT value, spelling FROM spelling").fetchall())
    assert chosen["SEKTÖR"] == "Sektör" and chosen["TOPLAM"] == "Toplam"
    assert chosen["KAMU"] == "Kamu"                       # tie (one series each): not all capitals
    assert chosen["Mevduat - Kamu"] == "Mevduat-Kamu"     # single spelling only loses stray spaces


def test_raw_values_take_the_silver_spelling():
    raw = pd.Series(["SEKTÖR", "Mevduat - Kamu", "ANKARA", None])
    assert spellings.to_silver(raw, ["Sektör", "Mevduat-Kamu"]).tolist()[:3] == ["Sektör", "Mevduat-Kamu", "ANKARA"]


def test_names_and_titles_are_cleaned_without_changing_words():
    con = duckdb.connect()
    text = lambda value, period=False: con.execute(f"SELECT {spellings.text_sql('?', period)}", [value]).fetchone()[0]
    assert text("1.3.Sosyal  Güvenlik ") == "1.3. Sosyal Güvenlik"
    assert text("Bilanço - Öz Kaynaklar.", True) == "Bilanço - Öz Kaynaklar"
    assert text("Yurt Dışında Yerleşik Ger. Kişi.") == "Yurt Dışında Yerleşik Ger. Kişi."   # names keep their period
    assert text("1.5 Milyar TL") == "1.5 Milyar TL" and text("SOSYAL GÜVENLIK") == "SOSYAL GÜVENLIK"
