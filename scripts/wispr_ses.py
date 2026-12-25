"""Transcribe a running Wispr Flow meeting on this machine's GPU, without waiting for Wispr's own text.

While a meeting is recorded Wispr keeps two growing audio files (16 kHz, 16 bit, mono): mic.pcm is the user, system.pcm
is everybody else. This script reads what was added once a second, cuts it at pauses in the speech and prints every
piece with Whisper large-v3-turbo. Nothing is written to Wispr's folder and no audio leaves the machine.
wispr_canli.py is the light alternative: it prints Wispr's own text, but only after the speakers have been quiet.

Needs a Python with faster-whisper, CUDA torch and the model in the Hugging Face cache:

    <python> -u scripts/wispr_ses.py
"""
from __future__ import annotations

import argparse
import msvcrt
import os
import site
import sys
import time
from datetime import datetime
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
for _base in site.getsitepackages():  # ctranslate2 finds the CUDA libraries that ship with torch
    _lib = Path(_base) / "torch" / "lib"
    if _lib.is_dir():
        os.add_dll_directory(str(_lib))
        os.environ["PATH"] = f"{_lib}{os.pathsep}{os.environ['PATH']}"

import _winapi  # noqa: E402
import numpy as np  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402
from faster_whisper.vad import VadOptions, get_speech_timestamps  # noqa: E402

MEETINGS_DIR = Path(os.environ.get("APPDATA", "")) / "Wispr Flow" / "meetings"
MODEL = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
CHANNELS = {"mic.pcm": "Ben", "system.pcm": "Karşı taraf"}
RATE = 16_000
BYTES = 2
PAUSE_S = 0.6        # this much silence ends a sentence
LONGEST_S = 10.0     # somebody who never pauses is still printed this often
OLD_AUDIO_S = 5.0    # a file already longer than this when first seen holds a past or resumed recording
SHARE_ALL = 0x1 | 0x2 | 0x4  # read | write | delete: Wispr can still delete the file while we read it
INVENTED = ("altyazı m.k", "izlediğiniz için teşekkür", "abone ol")  # what Whisper makes up from noise


def read_from(path: Path, offset: int) -> bytes:
    handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, SHARE_ALL, 0, _winapi.OPEN_EXISTING, 0, 0)
    with os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb") as file:
        file.seek(offset)
        data = file.read()
    return data[:len(data) // BYTES * BYTES]


class Transcriber:
    def __init__(self):
        self.model = WhisperModel(MODEL, device="cuda", compute_type="float16")
        self.vad = VadOptions(min_silence_duration_ms=300, speech_pad_ms=150)
        self.text(np.zeros(RATE, dtype=np.float32))  # the first call is slow: spend it before anybody speaks

    def speech(self, audio: np.ndarray) -> list[dict]:
        return get_speech_timestamps(audio, self.vad)

    def text(self, audio: np.ndarray) -> str:
        segments, _ = self.model.transcribe(audio, language="tr", beam_size=5, temperature=0.0,
                                            condition_on_previous_text=False)
        text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.8)
        plain = text.replace("İ", "i").lower()  # "İ".lower() alone leaves a stray dot behind
        return "" if any(phrase in plain for phrase in INVENTED) else text


class Channel:
    """One growing audio file and the part of it that has not been printed yet."""

    def __init__(self, path: Path, speaker: str):
        self.path, self.speaker = path, speaker
        size = path.stat().st_size
        self.offset = size // BYTES * BYTES if size > OLD_AUDIO_S * RATE * BYTES else 0
        self.audio = np.zeros(0, dtype=np.float32)
        self.talking = False  # somebody is in the middle of a sentence right now

    def listen(self, transcriber: Transcriber) -> list[str]:
        data = read_from(self.path, self.offset)
        self.offset += len(data)
        self.audio = np.concatenate([self.audio, np.frombuffer(data, "<i2").astype(np.float32) / 32768])
        return self.finished(transcriber)

    def finished(self, transcriber: Transcriber, closing: bool = False) -> list[str]:
        lines = []
        spans = transcriber.speech(self.audio) if len(self.audio) else []
        self.talking = False
        if not spans:
            self.audio = self.audio[-RATE:]  # silence: keep one second, a word may just be starting
            return lines
        # join spans into sentences: a gap shorter than PAUSE_S belongs to the same sentence
        begin, end, cut = spans[0]["start"], spans[0]["end"], 0
        sentences = []
        for span in spans[1:]:
            if span["start"] - end >= PAUSE_S * RATE or end - begin >= LONGEST_S * RATE:
                sentences.append((begin, end))
                begin = span["start"]
            end = span["end"]
        silent_after = len(self.audio) - end
        if closing or silent_after >= PAUSE_S * RATE or end - begin >= LONGEST_S * RATE:
            sentences.append((begin, end))
        else:
            self.talking = True
        for begin, end in sentences:
            text = transcriber.text(self.audio[begin:end])
            ago = (len(self.audio) - end) / RATE
            if text:
                clock = datetime.fromtimestamp(time.time() - ago).strftime("%H:%M:%S")
                lines.append(f"[{clock}] {self.speaker}: {text}")
            cut = end
        self.audio = self.audio[cut:]
        return lines


def follow(root: Path, interval: float, quiet: float, longest_hold: float) -> None:
    transcriber = Transcriber()
    channels: dict[Path, Channel] = {}
    print("--- DİNLİYORUM (yerel model) ---", flush=True)
    waiting: list[str] = []
    first_at = last_at = 0.0
    while True:
        started = time.monotonic()
        for path in [p for name in CHANNELS for p in root.glob(f"*/{name}")]:
            if path not in channels:
                try:
                    channels[path] = Channel(path, CHANNELS[path.name])
                except OSError:
                    continue
                if path.name == "mic.pcm":
                    print("--- KAYIT SÜRÜYOR ---", flush=True)
        for path, channel in list(channels.items()):
            try:
                lines = channel.listen(transcriber)
            except FileNotFoundError:  # Wispr deletes the audio when the recording is stopped
                lines = channel.finished(transcriber, closing=True)
                del channels[path]
                if path.name == "mic.pcm":
                    lines.append("--- KAYIT DURDU ---")
            except OSError:
                continue
            if lines:
                first_at, last_at = first_at if waiting else time.monotonic(), time.monotonic()
                waiting += lines
        # hand over when everybody has finished talking; if nobody ever pauses, hand over every longest_hold seconds
        now = time.monotonic()
        talking = any(channel.talking for channel in channels.values())
        if waiting and ((not talking and now - last_at >= quiet) or (quiet and now - first_at >= longest_hold)):
            print("\n".join(waiting), flush=True)
            waiting = []
        time.sleep(max(0.0, interval - (time.monotonic() - started)))


def main() -> None:
    parser = argparse.ArgumentParser(description="Wispr Flow toplantısını yerel modelle canlı yazıya çevirir")
    parser.add_argument("--klasor", type=Path, default=MEETINGS_DIR, help="Wispr'ın toplantı klasörü")
    parser.add_argument("--aralik", type=float, default=1.0, help="kaç saniyede bir bakılsın")
    parser.add_argument("--paket", type=float, default=0.0,
                        help="konuşma bu kadar saniye susunca biriken cümleleri toplu bas")
    parser.add_argument("--en-gec", type=float, default=10.0,
                        help="--paket ile: kimse susmasa da en geç bu kadar saniyede bir bas")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if not args.klasor.is_dir():
        sys.exit(f"Wispr toplantı klasörü bulunamadı: {args.klasor}")
    try:
        follow(args.klasor, args.aralik, args.paket, args.en_gec)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
