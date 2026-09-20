# Veri kökünü seçmek: KKB_DATA_DIR

Uygulama, İter 5 ve diğer iterasyonlar ham veriyi, lakehouse'u ve arama indeksini tek bir veri
kökünün altından okur. Kök `kkb_agent/lakehouse/paths.py` içinde belirlenir ve varsayılanı
`data`'dır. Yenilenmiş bir kopyayla çalışmak için ortam değişkenini ayarlayın:

```powershell
$env:KKB_DATA_DIR = "data_new"
```

Böylece `data_new/raw/full_202101_202606`, `data_new/lakehouse` ve `data_new/index` kullanılır;
varsayılan `data` klasörüyle çalışan kurulumlar etkilenmez. Veri klasörlerinin kendisi depoya
gönderilmez.

Kopyalanan bir katalogdaki `data/raw/...` kaynak izleri olduğu gibi korunur; kaynak önizlemesi bu
dosyaları aktif kökün altından açar. Veri doğrulaması iki yol yazımını aynı kaynak kimliği sayar,
dosya içeriklerinin ve değerlerin karşılaştırılması değişmez.

Benchmark seti aktif köke göre `evals/benchmark_v1_<kök>` altına yazılır, manifesto `data_root`
alanını taşır ve bir koşu başka bir veri kökünden sürdürülemez; yeni bir `--run-dir` gerekir:

```powershell
python scripts/49_build_benchmark.py
python scripts/51_run_benchmark.py --split dev --iterations 5 --limit 5 --run-dir outputs/benchmark/data_new_smoke
```

Arama indeksi, belge metinleri aktif lakehouse ile uyuşmadığında sessizce kullanılmaz; sorgu
gömmesinden önce hata verir. Yenilemek için:

```powershell
python scripts/40_build_search_index.py
```

İndeks yenilendikten sonra uygulamayı yeniden başlatıp yeni sohbet açın.
