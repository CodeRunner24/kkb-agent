"""Unattended run for a machine nobody is watching: tests first, then the benchmark, then the reports.

    python scripts/52_remote_run.py --run-dir outputs/benchmark/dev_v1 --split dev --iterations 1 2 3 4

Meant to be started by the Windows task in scripts/windows/kkb_tasks.ps1 (pythonw, no console window), so:
- everything printed also goes to <run_dir>/console.log;
- the machine is kept awake while it runs (Windows);
- a second start on the same run directory exits while the first one is alive, and continues the run when the
  first one is gone (after a reboot, a stop, an endpoint outage);
- the tests run once per commit; a failing test stops the run before any model call is made.

Progress is in <run_dir>/status.json; the monitor (scripts/54_monitor.py) shows it.
"""
import argparse
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ElementTree
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from kkb_agent.benchmark import progress, runner, scoring  # noqa: E402

TEST_TIMEOUT_SECONDS = 30 * 60


def parse_args():
    parser = argparse.ArgumentParser(description="KKB: testler + benchmark, gözetimsiz")
    parser.add_argument("--run-dir", help="Koşu klasörü; aynı klasörle tekrar başlatınca devam eder")
    parser.add_argument("--split", default="dev", choices=["dev", "test", "all"])
    parser.add_argument("--iterations", nargs="+", type=int, default=[1, 2, 3, 4], choices=[0, 1, 2, 3, 4, 5, 6],
                        help="0 = tool'suz taban çizgisi")
    parser.add_argument("--templates", nargs="+")
    parser.add_argument("--families", nargs="+")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--thinking", action="store_true")
    parser.add_argument("--confirm-test", action="store_true", help="Kilitli test seti için zorunlu")
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--tests-only", action="store_true")
    return parser.parse_args()


# --- console, sleep, single instance --------------------------------------------------------------------

class Tee:
    """Write to the log file and, when there is one, to the console."""

    def __init__(self, *streams):
        self.streams = [s for s in streams if s is not None]

    def write(self, text):
        for stream in self.streams:
            stream.write(text)
            stream.flush()
        return len(text)

    def flush(self):
        for stream in self.streams:
            stream.flush()


def log_to(path: Path) -> None:
    handle = path.open("a", encoding="utf-8", buffering=1)
    sys.stdout, sys.stderr = Tee(handle, sys.__stdout__), Tee(handle, sys.__stderr__)


def keep_awake() -> None:
    """Windows: no sleep while this process runs (the setting ends with the process)."""
    if os.name == "nt":
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)


def take_lock(run_dir: Path) -> Path | None:
    """The run directory belongs to one process. A lock left by a process that is gone is taken over."""
    lock = run_dir / "run.lock"
    status = progress.read_status(run_dir)
    if lock.exists() and status and not progress.is_stale(status) and status.get("state") in ("running", "waiting"):
        return None
    lock.write_text(str(os.getpid()), encoding="utf-8")
    return lock


def git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              timeout=20).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


# --- tests ----------------------------------------------------------------------------------------------

def junit_summary(path: Path) -> dict:
    root = ElementTree.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    counts = {key: sum(int(s.get(key, 0)) for s in suites) for key in ("tests", "failures", "errors", "skipped")}
    failed = []
    for case in root.iter("testcase"):
        problem = case.find("failure") if case.find("failure") is not None else case.find("error")
        if problem is not None:
            failed.append({"test": f"{case.get('classname')}::{case.get('name')}",
                           "message": (problem.get("message") or problem.text or "")[:600]})
    counts["passed"] = counts["tests"] - counts["failures"] - counts["errors"] - counts["skipped"]
    counts["seconds"] = round(sum(float(s.get("time", 0)) for s in suites), 1)
    return {**counts, "failed": failed}


def run_tests(run_dir: Path, tracker: progress.Progress, commit: str | None) -> dict:
    folder = run_dir / "tests"
    folder.mkdir(exist_ok=True)
    junit, log = folder / "junit.xml", folder / "pytest.log"
    tracker.meta["tests"] = {"state": "running", "commit": commit, "started_at": progress.now()}
    tracker.message = "Testler çalışıyor"
    tracker.write()
    print(f"[{datetime.now():%H:%M:%S}] testler başladı", flush=True)
    flags = 0x08000000 if os.name == "nt" else 0   # CREATE_NO_WINDOW under pythonw
    with log.open("w", encoding="utf-8") as out, tracker.heartbeat():
        try:
            code = subprocess.run([sys.executable, "-m", "pytest", "-q", f"--junitxml={junit}"], cwd=ROOT,
                                  stdout=out, stderr=subprocess.STDOUT, timeout=TEST_TIMEOUT_SECONDS,
                                  creationflags=flags).returncode
        except subprocess.TimeoutExpired:
            code = -1
    summary = junit_summary(junit) if junit.exists() else {"tests": 0, "passed": 0, "failures": 0, "errors": 1,
                                                          "skipped": 0, "seconds": 0, "failed": []}
    summary.update(state="passed" if code == 0 else "failed", exit_code=code, commit=commit,
                   finished_at=progress.now())
    tracker.meta["tests"] = summary
    tracker.message = ""
    tracker.write()
    print(f"[{datetime.now():%H:%M:%S}] testler: {summary['passed']} geçti, "
          f"{summary['failures'] + summary['errors']} kaldı ({summary['seconds']} sn)", flush=True)
    return summary


# --- main -----------------------------------------------------------------------------------------------

def main() -> int:
    args = parse_args()
    if args.split in ("test", "all") and not args.confirm_test:
        raise SystemExit("Kilitli test seti: --confirm-test ver. Geliştirme için --split dev kullan.")
    run_dir = Path(args.run_dir) if args.run_dir else runner.RUNS / f"{args.split}_{datetime.now():%Y%m%d_%H%M%S}"
    run_dir = run_dir if run_dir.is_absolute() else ROOT / run_dir
    run_dir.mkdir(parents=True, exist_ok=True)
    log_to(run_dir / "console.log")
    print(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} · başlatıldı · pid {os.getpid()} · {run_dir} =====",
          flush=True)

    lock = take_lock(run_dir)
    if lock is None:
        print("Bu klasörde çalışan bir koşu var; bu başlatma bir şey yapmadan çıkıyor.", flush=True)
        return 0
    keep_awake()
    commit = git_commit()
    items = runner.select(runner.questions(), split=args.split, templates=args.templates,
                          families=args.families, limit=args.limit)
    if not items:
        raise SystemExit("Seçime uyan soru yok.")
    meta = {"split": args.split, "commit": commit, "thinking": args.thinking,
            "command": " ".join(sys.argv[1:])}
    plan = runner.plan(items, args.iterations)
    print(plan.text(), flush=True)

    try:
        done = runner.repair(run_dir / runner.RECORDS_FILE, items, run_dir / runner.ERRORS_FILE)
        # A tests-only run has no questions to count; the monitor then shows only the test phase.
        tracker = progress.Progress(run_dir, [] if args.tests_only else items, [] if args.tests_only else args.iterations,
                                    done, {**meta, "phase": "tests", "tests_only": args.tests_only})
        previous = tracker.meta.get("tests") or {}
        already = previous.get("state") == "passed" and previous.get("commit") == commit and commit
        if not args.skip_tests and not already:
            tests = run_tests(run_dir, tracker, commit)
            if tests["state"] != "passed":
                tracker.close("failed", f"Testler geçmedi ({tests['failures'] + tests['errors']} test); "
                                        "benchmark başlatılmadı. Ayrıntı: tests/pytest.log")
                return 1
        elif already:
            print("Testler bu commit için zaten geçmiş; atlanıyor.", flush=True)
        if args.tests_only:
            tracker.meta["phase"] = "done"
            tracker.close("finished", "Yalnızca testler istendi.")
            return 0

        print(f"[{datetime.now():%H:%M:%S}] benchmark başladı", flush=True)

        def on_item(item, iteration):
            print(f"[{datetime.now():%H:%M:%S}] iter {iteration} · {item['id']} bitti", flush=True)

        try:
            runner.run(items, args.iterations, run_dir, thinking=args.thinking, on_item=on_item,
                       meta={**meta, "phase": "benchmark", "tests": tracker.meta.get("tests")})
        except runner.EndpointUnavailable as error:
            print(f"DURDU: {error}", flush=True)
            return 2

        print(f"[{datetime.now():%H:%M:%S}] puanlanıyor", flush=True)
        frames = scoring.write_reports(run_dir, runner.read_records(run_dir / runner.RECORDS_FILE), items)
        status = progress.read_status(run_dir) or {}
        progress.write_json(run_dir / progress.STATUS_FILE,
                            {**status, "phase": "done", "reports_at": progress.now(), "updated_at": progress.now()})
        print(frames["summary"].to_string(index=False), flush=True)
        print(f"[{datetime.now():%H:%M:%S}] bitti", flush=True)
        return 0
    finally:
        if lock.exists() and lock.read_text(encoding="utf-8").strip() == str(os.getpid()):
            lock.unlink(missing_ok=True)


if __name__ == "__main__":
    started = time.monotonic()
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as error:  # the log must say why an unattended run ended
        import traceback
        traceback.print_exc()
        print(f"HATA ({time.monotonic() - started:.0f} sn sonra): {type(error).__name__}: {error}", flush=True)
        sys.exit(3)
