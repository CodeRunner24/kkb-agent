"""Stage 0: does the raw archive still equal what the publishers serve? Re-download a random sample.

The same request (URL + parameters from .metadata.json) is sent again and every value in the new
response is compared with the archived file. Responses are kept under outputs/verification/source_sample/
— data/raw is never touched. A difference can be a genuine source revision, so it is marked for review.
"""
import random
import time

import orjson
import requests
import truststore
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from kkb_agent.lakehouse.paths import RAW_DIR, ROOT
from kkb_agent.verification import raw_reader
from kkb_agent.verification.result import Check

OUT = ROOT / "outputs" / "verification" / "source_sample"


def _evds_values(document: dict) -> dict:
    return {(item["Tarih"], column): raw_reader.to_number(value) for item in document["items"]
            for column, value in item.items() if column not in ("Tarih", "UNIXTIME", "YEARWEEK") and raw_reader.is_value(value)}


def _grid_values(document: dict, labels: int) -> dict:
    report = document["Json"]
    names = [c["name"] for c in report["colModels"]]
    return {(tuple(record["cell"][:labels]), names[i]): raw_reader.to_number(record["cell"][i])
            for record in report["data"]["rows"] for i in range(labels, len(record["cell"])) if raw_reader.is_value(record["cell"][i])}


def _fetch(session, meta: dict) -> bytes:
    params = meta["parameters"]
    if isinstance(params, dict):
        response = session.post(meta["url"], json=params, timeout=(20, 120))
    else:
        response = session.post(meta["url"], data=[tuple(p) for p in params], timeout=(20, 120))
    response.raise_for_status()
    return response.content


def run(evds_files: int = 40, monthly_files: int = 25, finturk_files: int = 10, seed: int = 2026) -> list[Check]:
    truststore.inject_into_ssl()
    session = requests.Session()
    # Same politeness as the original downloader: back off on rate limits and server errors.
    session.mount("https://", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=2, status_forcelist=[429, 500, 502, 503, 504],
                                                           allowed_methods=["POST"], respect_retry_after_header=True)))
    generator = random.Random(seed)
    plans = [
        ("EVDS", raw_reader.payloads(RAW_DIR / "evds" / "observations", "*/*.json"), evds_files, _evds_values),
        ("BDDK aylık", raw_reader.payloads(RAW_DIR / "bddk" / "monthly", "*/*/table_*.json"), monthly_files,
         lambda d: _grid_values(d, 4)),
        ("FinTürk", raw_reader.payloads(RAW_DIR / "bddk" / "finturk", "*/*/table_*.json"), finturk_files,
         lambda d: _grid_values(d, 5)),
    ]
    checks = []
    for name, files, count, values_of in plans:
        chosen = generator.sample(files, count)
        compared = changed = missing = added = failed = 0
        examples = []
        for path in chosen:
            meta = raw_reader.metadata(path)
            time.sleep(1)
            try:
                content = _fetch(session, meta)
            except Exception as error:  # network or source error: reported, not hidden
                failed += 1
                examples.append({"dosya": raw_reader.relative(path), "sorun": f"indirilemedi: {str(error)[:120]}"})
                continue
            target = OUT / path.relative_to(RAW_DIR)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            archived, fresh = values_of(orjson.loads(path.read_bytes())), values_of(orjson.loads(content))
            for key, value in archived.items():
                compared += 1
                if key not in fresh:
                    missing += 1
                elif abs(fresh[key] - value) > 1e-9 * max(1, abs(value)):
                    changed += 1
                    if len(examples) < 10:
                        examples.append({"dosya": raw_reader.relative(path), "anahtar": str(key), "arşiv": value, "şimdi": fresh[key]})
            added += len(set(fresh) - set(archived))
        checks.append(Check(
            "0 Kaynak", f"{name}: arşiv bugünkü kaynakla aynı ({count} rastgele dosya)", compared, 0,
            "Aynı istek (URL + parametreler) yeniden gönderildi, yanıttaki her değer arşivle karşılaştırıldı; "
            "kaynağın bugün hata verdiği dosya doğrulanamadı sayılır (hata değil, incelenecek)",
            examples, review=changed + missing + failed,
            note=f"değişen {changed} · kaynakta artık olmayan {missing} · yeni eklenen {added} · indirilemeyen dosya {failed}"))
    return checks
