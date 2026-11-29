"""已迁移到模式驱动抽取器：`data_import/extract_desc_tables.py`。

本脚本保留为兼容入口（旧的命令仍可用）。新机制只需在
`data/game/official/desc_patterns.yaml` 加一个 pattern，不再写新脚本。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from extract_desc_tables import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
