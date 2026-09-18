# KKB veri incelemesi ve benchmark başlangıcı

> Not (18.09.2026): Bu metin agent kodu bu klasöre gelmeden önce yazıldı ve o sırada README'ydi; ekibin README'si
> geri konunca buraya taşındı. `data/kaynaklara_gore/` ve `.tools/python` yerel klasörlerdir, git'e girmez.

Veriler incelendi; kaynak ve dönem isimleriyle 25 Parquet dosyası üretildi. Konut finansmanı için ham kaynaktan bağımsız hesaplanan 46 soruluk benchmark hazırlandı. Agent kodu ve çalıştırma uç noktası bu klasörde bulunmadığı için **agent doğruluğu henüz ölçülmedi**.

- [Veri incelemesi ve öneriler](veri_incelemesi_ve_yol_haritasi.md)
- Kaynaklara göre adlandırılmış veriler: `data/kaynaklara_gore/README.md` (yerel)
- [Benchmark kullanımı ve sınırları](../benchmark/README.md)
- [Agent için KKB veri sözlüğü](kkb_veri_sozlugu.md)

Eski `data/lakehouse` ve `data/raw` yapısı, önceki kodların bağımlılıklarını ve kaynak kanıtlarını korumak için tutuldu. Yeni analiz giriş noktası `data/kaynaklara_gore/dosya_katalogu.json` olmalı. Kodlar geldiğinde kaynak yolları buraya bağlanmalı; eski DuckLake fiziksel dosyalarının isimleri elle değiştirilmemeli.

## Kontroller

```powershell
python scripts/test_benchmark.py
python scripts/evaluate_benchmark.py --split dev --predictions benchmark/runs/agent_dev.json --output benchmark/runs/agent_dev_report.json
```

İkinci komuttaki tahmin dosyasını agent üretmelidir; şu anda mevcut değildir. Örnek JSON sözleşmesi benchmark klasöründedir.

`prepare_data.py` ve `build_benchmark.py` mevcut Python ortamındaki PyArrow/Pandas paketlerini kullanır. `read_catalog.py` için DuckDB 1.5.5 proje içindeki `.tools/python` alanına kuruldu. Bu Windows ortamında indirilen paket dizini sandbox içinden okunamadığından katalog okuması yükseltilmiş izinle yapıldı. Hazır benchmark değerlendirmesi yalnızca Python standart kütüphanesi kullanır.
