"""Fail unless the latest eval passed for exactly this code. Used by the pre-push hook and by GitHub before a deploy."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV = next((p for p in (ROOT / ".venv/Scripts/python.exe", ROOT / ".venv/bin/python") if p.exists()), None)
if VENV and Path(sys.executable).resolve() != VENV.resolve() and Path(sys.prefix) != ROOT / ".venv":
    sys.exit(subprocess.call([str(VENV), __file__]))
sys.path.insert(0, str(ROOT / "backend"))

from app.evals import gate, jobs_gate, load_runs  # noqa: E402

runs = load_runs()
problems = [(gate(runs), "run_kb.py"), (jobs_gate(runs), "run_jobs.py")]
for problem, script in problems:
    if problem:
        print(f"Eval gate: closed. {problem} Run: python evals/{script}")
closed = any(p for p, _ in problems)
if not closed:
    print("Eval gate: open.")
sys.exit(closed)
