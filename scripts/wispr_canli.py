"""Follow a Wispr Flow Notetaker meeting while it is still being recorded.

Wispr writes every finished sentence of a meeting to  meetings/<id>/live.ndjson  on this machine. This script looks at
those files once a second and prints only what is new, one line per sentence. It never writes to Wispr's folder and
never contacts Wispr's servers.

    python -u scripts/wispr_canli.py                     # print each sentence as soon as it is written
    python -u scripts/wispr_canli.py --paket 5           # collect sentences, print them after 5 s of silence
    python -u scripts/wispr_canli.py --gecikme           # also show how long after being spoken a sentence arrived
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

MEETINGS_DIR = Path(os.environ.get("APPDATA", "")) / "Wispr Flow" / "meetings"
SPEAKERS = {"mic": "Ben", "system": "Karşı taraf"}
MARKERS = {"paused": "KAYIT DURDU", "resumed": "KAYIT DEVAM EDİYOR"}
# a meeting whose file changed this recently and has no closing pause counts as still running when we start
STILL_RUNNING_S = 30 * 60


def read_records(path: Path) -> list[dict]:
    """All complete JSON lines of the file; a half-written last line is left for the next look."""
    records = []
    for line in path.read_bytes().splitlines():
        try:
            records.append(json.loads(line))
        except ValueError:
            continue
    return [r for r in records if "id" in r]


def signature(path: Path) -> tuple[int, int] | None:
    """Changes whenever the file does; None while it does not exist."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


class Meeting:
    """What has already been printed for one meeting folder."""

    def __init__(self, folder: Path):
        self.live = folder / "live.ndjson"
        self.refined = folder / "refined.ndjson"
        self.live_signature = None
        self.refined_signature = None
        self.printed: dict[str, str] = {}

    def skip_existing(self) -> None:
        """Treat everything recorded so far as printed, unless the meeting is still running."""
        self.refined_signature = signature(self.refined)
        current = signature(self.live)
        if current is None:
            return
        records = read_records(self.live)
        ended = bool(records) and records[-1].get("marker") == "paused"
        if ended or time.time() - current[0] / 1e9 > STILL_RUNNING_S:
            self.live_signature = current
            self.printed = {r["id"]: r.get("text", "") for r in records}

    def new_lines(self, show_delay: bool) -> list[str]:
        lines = []
        current = signature(self.live)
        if current is not None and current != self.live_signature:
            for record in read_records(self.live):
                text = record.get("text", "")
                if self.printed.get(record["id"]) != text:
                    lines.append(format_record(record, record["id"] in self.printed, show_delay))
                    self.printed[record["id"]] = text
            self.live_signature = current

        current = signature(self.refined)
        if current is not None and current != self.refined_signature:
            lines.append("--- DÜZELTİLMİŞ METİN HAZIR ---")
            self.refined_signature = current
        return lines


def format_record(record: dict, corrected: bool, show_delay: bool) -> str:
    if "marker" in record:
        return f"--- {MARKERS.get(record['marker'], record['marker'])} ---"
    speaker = record.get("speaker") or {}
    name = speaker.get("name") or SPEAKERS.get(speaker.get("source"), "?")
    spoken_at = record.get("endEpochMs")
    clock = datetime.fromtimestamp(spoken_at / 1000).strftime("%H:%M:%S") if spoken_at else "--:--:--"
    delay = f" (+{time.time() - spoken_at / 1000:.1f} sn)" if show_delay and spoken_at else ""
    note = " [düzeltme]" if corrected else ""
    return f"[{clock}]{delay} {name}{note}: {record.get('text', '').strip()}"


def follow(root: Path, interval: float, quiet: float, show_delay: bool) -> None:
    meetings = {folder: Meeting(folder) for folder in root.iterdir() if folder.is_dir()}
    for meeting in meetings.values():
        meeting.skip_existing()
    print("--- DİNLİYORUM ---", flush=True)

    waiting: list[str] = []
    first_at = last_at = 0.0
    while True:
        for folder in root.iterdir():
            if folder.is_dir() and folder not in meetings:
                meetings[folder] = Meeting(folder)
                waiting.append("--- KAYIT BAŞLADI ---")
                first_at, last_at = first_at or time.monotonic(), time.monotonic()
        for meeting in meetings.values():
            try:
                lines = meeting.new_lines(show_delay)
            except OSError:  # Wispr is writing the file right now: look again in the next round
                continue
            if lines:
                waiting += lines
                first_at, last_at = first_at or time.monotonic(), time.monotonic()

        # with --paket, wait for a pause in the talk, but never hold a sentence longer than four such pauses
        now = time.monotonic()
        if waiting and (now - last_at >= quiet or now - first_at >= 4 * quiet):
            print("\n".join(waiting), flush=True)
            waiting, first_at = [], 0.0
        time.sleep(interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="Wispr Flow toplantısını canlı izler")
    parser.add_argument("--klasor", type=Path, default=MEETINGS_DIR, help="Wispr'ın toplantı klasörü")
    parser.add_argument("--aralik", type=float, default=1.0, help="kaç saniyede bir bakılsın")
    parser.add_argument("--paket", type=float, default=0.0, help="cümleleri bu kadar saniye sessizlikten sonra toplu bas")
    parser.add_argument("--gecikme", action="store_true", help="cümlenin söylendikten kaç saniye sonra geldiğini yaz")
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    if not args.klasor.is_dir():
        sys.exit(f"Wispr toplantı klasörü bulunamadı: {args.klasor}")
    try:
        follow(args.klasor, args.aralik, args.paket, args.gecikme)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
