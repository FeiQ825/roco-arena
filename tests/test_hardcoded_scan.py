"""土办法扫描器回归：能跑、产物结构稳定、不把规则号当官方常量。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "game" / "official" / "hardcoded_scan.json"


def test_hardcoded_scan_reproducible():
    proc = subprocess.run([sys.executable, "data_import/audit_hardcoded.py"],
                          cwd=ROOT, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    rep = json.loads(OUT.read_text(encoding="utf-8"))
    assert "values" in rep and isinstance(rep["values"], dict)
    # 41 只出现在规则号 / handler 键里，不应被当成 dam_param 硬编码
    assert "41" not in rep["values"]
