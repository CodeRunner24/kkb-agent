"""Start the benchmark monitor (app/monitor_app.py), reachable only over Tailscale by default.

    python scripts/54_monitor.py                     # binds to this machine's Tailscale IPv4
    python scripts/54_monitor.py --address 127.0.0.1 # local only

The Tailscale address is looked up at start (it changes when the machine joins another tailnet) and waited for,
because at logon the Tailscale service may come up after this task. Output goes to outputs/monitor/monitor.log,
so the script also works under pythonw (no console).
"""
import argparse
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "outputs" / "monitor" / "monitor.log"
TAILSCALE_PATHS = (r"C:\Program Files\Tailscale\tailscale.exe", "/Applications/Tailscale.app/Contents/MacOS/Tailscale")
WAIT_SECONDS = 300


def tailscale_ip(wait: float = WAIT_SECONDS) -> str:
    executable = shutil.which("tailscale") or next((p for p in TAILSCALE_PATHS if Path(p).exists()), None)
    if executable is None:
        raise SystemExit("tailscale bulunamadı; --address ile adres verin.")
    deadline = time.monotonic() + wait
    while True:
        try:
            result = subprocess.run([executable, "ip", "-4"], capture_output=True, text=True, timeout=20,
                                    creationflags=0x08000000 if sys.platform == "win32" else 0)
            address = result.stdout.strip().splitlines()[0] if result.returncode == 0 and result.stdout.strip() else ""
            if address.startswith("100."):
                return address
        except (OSError, subprocess.SubprocessError, IndexError):
            pass
        if time.monotonic() > deadline:
            raise SystemExit("Tailscale adresi alınamadı (Tailscale bağlı mı?).")
        time.sleep(5)


def main() -> None:
    parser = argparse.ArgumentParser(description="KKB benchmark izleme sayfası")
    parser.add_argument("--address", default="tailscale", help="'tailscale' (varsayılan), 127.0.0.1 veya bir IP")
    parser.add_argument("--port", type=int, default=8501)
    args = parser.parse_args()

    LOG.parent.mkdir(parents=True, exist_ok=True)
    log = LOG.open("a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = log
    address = tailscale_ip() if args.address == "tailscale" else args.address
    print(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} · http://{address}:{args.port} =====", flush=True)

    from streamlit.web import cli
    sys.argv = ["streamlit", "run", str(ROOT / "app" / "monitor_app.py"),
                "--server.address", address, "--server.port", str(args.port),
                "--server.headless", "true", "--browser.gatherUsageStats", "false",
                "--server.fileWatcherType", "none", "--client.toolbarMode", "viewer"]
    sys.exit(cli.main())


if __name__ == "__main__":
    main()
