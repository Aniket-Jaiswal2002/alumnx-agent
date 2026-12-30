"""Fail unless the latest eval passed for exactly this code. Used by the pre-push hook and by GitHub before a deploy."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV = next((p for p in (ROOT / ".venv/Scripts/python.exe", ROOT / ".venv/bin/python") if p.exists()), None)
if VENV and Path(sys.executable).resolve() != VENV.resolve() and Path(sys.prefix) != ROOT / ".venv":
    sys.exit(subprocess.call([str(VENV), __file__]))
sys.path.insert(0, str(ROOT / "backend"))

from app.evals import gate, load_runs  # noqa: E402

problem = gate(load_runs())
print(f"Eval gate: closed. {problem} Run: python evals/run_kb.py" if problem else "Eval gate: open.")
sys.exit(bool(problem))
