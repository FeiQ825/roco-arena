"""buff 时间线提取：从 25 回合样本 module 输出重建每精灵的 buff 层数变化。

用法：python3 data_import/buff_timeline.py [--target 401] [--family 20010010]
输出按目标精灵汇总的 buff_change 序列（事件序号/buff_id/名称/层数变化），
用于伤害标定的攻防等级层闭合（见台账第十四节）。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "data" / "protocol" / "battle_1128_module.json"
BUFFS = ROOT / "data" / "raw" / "current_version" / "BUFF_CONF.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default="", help="只看该目标 pet_id")
    ap.add_argument("--family", default="", help="只看该 buff id 前缀")
    args = ap.parse_args()

    events = json.loads(MODULE.read_text(encoding="utf-8"))["events"]
    buf_names = {str(k): v.get("name") for k, v in
                 json.loads(Path(BUFFS).read_text(encoding="utf-8"))["RocoDataRows"].items()}

    rows = []
    for i, e in enumerate(events):
        if e.get("type") != "buff_change":
            continue
        for d in e.get("details") or []:
            tgt = str(d.get("target_id"))
            bid = str(d.get("buff_id"))
            if args.target and tgt != args.target:
                continue
            if args.family and not bid.startswith(args.family):
                continue
            sync = e.get("sync") or [{}]
            sc = next((s.get("buff_stack_change") for s in sync
                       if str(s.get("buff_id")) == bid), None)
            rows.append({"event_idx": i, "target": tgt, "buff_id": bid,
                         "name": buf_names.get(bid), "stack_change": sc,
                         "change_type": d.get("change_type")})

    print(f"buff_change 事件: {len(rows)} 条")
    for r in rows:
        print(f"  ev[{r['event_idx']:>3}] 目标{r['target']:>4} buff {r['buff_id']} "
              f"{r['name'] or '?'} stack_change={r['stack_change']} ct={r['change_type']}")
    return 0


if __name__ == "__main__":
    sys_exit = main()
    raise SystemExit(sys_exit)
