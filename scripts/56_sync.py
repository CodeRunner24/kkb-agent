"""Bring this checkout up to date with GitHub: fetch, then fast-forward the current branch. Never merges or resets.

    python scripts/56_sync.py

On the Windows PC it is started by `scripts/windows/kkb_tasks.ps1 -Action sync`, as the logged-in user, because
Git's credential store is only available in that session (not over SSH). The result is written to
outputs/sync.log. A running benchmark is not disturbed: it has its code in memory; only new starts use the update.
"""
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "outputs" / "sync.log"
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def git(*arguments: str) -> tuple[int, str]:
    result = subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True, timeout=300,
                            creationflags=NO_WINDOW)
    return result.returncode, (result.stdout + result.stderr).strip()


def main() -> int:
    lines = [f"===== {datetime.now():%Y-%m-%d %H:%M:%S} · {ROOT} ====="]

    def step(*arguments: str) -> int:
        code, output = git(*arguments)
        lines.append(f"$ git {' '.join(arguments)}  (çıkış {code})" + (f"\n{output}" if output else ""))
        return code

    try:
        code, branch = git("rev-parse", "--abbrev-ref", "HEAD")
        code, changed = git("status", "--porcelain", "--untracked-files=no")
        if changed:
            lines.append("DURDU: izlenen dosyalarda kaydedilmemiş değişiklik var; önce commit edin ya da geri alın.\n"
                         + changed)
            return 1
        if step("fetch", "--prune", "origin") != 0:
            lines.append("DURDU: GitHub'a ulaşılamadı.")
            return 1
        if step("pull", "--ff-only", "origin", branch) != 0:
            lines.append("DURDU: hızlı ileri alma mümkün değil (iki tarafta farklı commit var).")
            return 1
        step("status", "-sb")
        step("log", "--oneline", "-3")
        lines.append("TAMAM")
        return 0
    finally:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(lines))


if __name__ == "__main__":
    sys.exit(main())
