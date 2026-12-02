"""端到端运行交接脚本，校验落盘产物与关键结论可复现。"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND_ROOT / "scripts" / "run_shift_commitment.py"
OUT_DIR = BACKEND_ROOT / "demo" / "shift_commitment"


@pytest.mark.skipif(not SCRIPT.exists(), reason="交接脚本缺失")
def test_cli_run_produces_readback_artifacts():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=str(BACKEND_ROOT), capture_output=True, text=True, timeout=180,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]

    readback_path = OUT_DIR / "shift_commitment_readback.json"
    assert readback_path.exists()
    report = json.loads(readback_path.read_text(encoding="utf-8"))

    seq = {row["order_id"]: row for row in report["execution"]["acceptance_sequence"]}
    assert seq["NEW-01"]["status"] == "accepted"
    assert seq["NEW-01"]["covered_scenarios"] == 39
    assert seq["NEW-03"]["status"] == "accepted"
    assert seq["NEW-03"]["covered_scenarios"] == 37
    assert seq["NEW-04"]["status"] == "rejected"
    assert seq["NEW-04"]["covered_scenarios"] == 33
    assert seq["NEW-06"]["status"] == "rejected"
    assert seq["NEW-06"]["covered_scenarios"] == 17

    issue = report["execution"]["successful_issuance"]
    assert issue["garment_id"] == "EMG-01"
    assert issue["order_id"] == "NEW-03"
    assert issue["post_gate_coverage"]["covered_scenarios"] == 37
    assert report["execution"]["issue_replay_check"]["replayed"] is True
    assert report["execution"]["accept_replay_check"]["replayed"] is True

    rb = report["readback"]
    assert rb["counts"] == {"old": 6, "accepted": 2, "written_off": 1, "rejected": 3}
    assert rb["emergency_stock"]["available"] == 5
    assert rb["emergency_stock"]["issued"] == 1

    assert (OUT_DIR / "READBACK.md").exists()
    assert (BACKEND_ROOT.parent / "SHIFT_COMMITMENT_READBACK.md").exists()
    md = (OUT_DIR / "READBACK.md").read_text(encoding="utf-8")
    assert "按单回读报告" in md and "NEW-03" in md and "requirement" not in md.lower()
    assert (OUT_DIR / "order_readback.csv").exists()
    assert (OUT_DIR / "joint_scenarios.csv").exists()
    assert "requirement_support" in report
    assert len(report["requirement_support"]) == 12
