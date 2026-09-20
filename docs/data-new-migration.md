# Aktif veri: data_new

Uygulama, İter 5 ve diğer iterasyonlar artık `data_new/raw/full_202101_202606`,
`data_new/lakehouse` ve `data_new/index` kullanır. Ana yollar `kkb_agent/lakehouse/paths.py`
içindedir. Eski `data` klasörüne otomatik dönüş yapılmaz; klasör silinmedi.

Taşınan katalogdaki `data/raw/...` kaynak izleri korunur, ancak kaynak önizlemesi bu dosyaları
`data_new/raw/...` içinden açar. Veri doğrulaması iki yol yazımını aynı kaynak kimliği olarak
karşılaştırır; dosya içeriklerinin ve değerlerin doğrulanması devam eder.

Yeni benchmark `evals/benchmark_v1_data_new` altında tutulur. Eski `evals/benchmark_v1` ve
önceki koşu sonuçları korunur. Yeni bir sonuç diziniyle çalıştırın:

```powershell
python scripts/49_build_benchmark.py
python scripts/51_run_benchmark.py --split dev --iterations 5 --limit 5 --run-dir outputs/benchmark/data_new_smoke
```

Arama indeksinde 7.423 belge metni mevcut lakehouse ile farklı bulundu. Eski vektörlerin
sessizce kullanılmasını önleyen kontrol eklendi. Yenileme, katalog açıklamalarını yapılandırılmış
embedding servisine gönderir; dış gönderim onayı beklenmektedir:

```powershell
python scripts/40_build_search_index.py
```

İndeks yenilendikten sonra uygulamayı yeniden başlatıp yeni sohbet açın. Bu geçişte tüm ham
verinin değer bazında yeniden denetimi veya ücretli agent benchmark koşusu yapılmadı.
