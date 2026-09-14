"""Resumable official-data downloads. Raw responses are immutable within a run."""
import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from timeit import default_timer

import truststore
truststore.inject_into_ssl()
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from kkb_agent.lakehouse.paths import RAW_DIR as BASE

LOCAL = threading.local()


def session():
    if not hasattr(LOCAL, "session"):
        s = requests.Session()
        s.mount("https://", HTTPAdapter(max_retries=Retry(
            total=5, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "POST"], respect_retry_after_header=True)))
        LOCAL.session = s
    return LOCAL.session


def save_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def download(relative, url, *, form=None, body=None, validator=None):
    path = BASE / relative
    meta_path = path.with_suffix(path.suffix + ".metadata.json")
    method = "POST" if form is not None or body is not None else "GET"
    params = body if body is not None else form
    if path.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        content = path.read_bytes()
        if (meta.get("valid") and meta["url"] == url and meta["parameters"] == params
                and hashlib.sha256(content).hexdigest() == meta["sha256"]):
            if validator:
                validator(content)
            return content, meta
    start = default_timer()
    r = session().request(method, url, data=form, json=body, timeout=(20, 90))
    meta = {"url": url, "final_url": r.url, "method": method, "parameters": params,
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "status": r.status_code, "content_type": r.headers.get("Content-Type"),
            "bytes": len(r.content), "sha256": hashlib.sha256(r.content).hexdigest(),
            "elapsed_seconds": default_timer() - start, "valid": False}
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        r.raise_for_status()
        if validator:
            validator(r.content)
        meta["valid"] = True
    except Exception as error:
        meta["error"] = str(error)
        failure = path.with_name(path.name + ".failed." + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f"))
        failure.write_bytes(r.content)
        save_json(failure.with_suffix(failure.suffix + ".metadata.json"), meta)
        raise
    path.write_bytes(r.content)
    save_json(meta_path, meta)
    return r.content, meta


def json_value(content):
    return json.loads(content)
