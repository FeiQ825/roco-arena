"""批量生成族 schema 草案：从参数位类型 + desc 抽样自动推导 op。

输入：data/family_param_types.json（type 识别结果）
输出：data/game/official/draft_family_schemas.yaml（草案，需人工确认后并入正式表）

推导规则（保守，只推有把握的）：
- 只有 buff_ref/effect_ref 一类的族 → apply_payload（施加该 buff/effect）
- buff_ref + element_code → 系别条件成立时 apply_payload
- buff_ref + small_count → 施加 buff × count
- 触发时机：desc 出现"使用…技能后" → after_skill；"回合结束" → turn_end；
  "入场/登场" → on_enter；否则 passive（由持有者状态决定）

不确定的族不生成，列在"待人工确认"。
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from roco_arena.engine import EngineData

TRIGGER_PATTERNS = [
    ("after_skill", re.compile(r"使用.{0,6}(技能|攻击).{0,4}(后|时)")),
    ("turn_end", re.compile(r"回合结束")),
    ("on_enter", re.compile(r"入场|登场")),
    ("on_hit", re.compile(r"受到.{0,4}(攻击|伤害)")),
    ("on_faint", re.compile(r"击败|力竭")),
]


def main() -> int:
    data = EngineData.load()
    types_path = ROOT / "data" / "family_param_types.json"
    if not types_path.exists():
        print("先跑 auto_identify_param_types.py")
        return 1
    types = json.loads(types_path.read_text(encoding="utf-8"))

    sk_raw = json.loads((ROOT / "data/raw/current_version/SKILL_CONF.json")
                        .read_text(encoding="utf-8"))["RocoDataRows"]
    desc_of_effect: dict[str, str] = {}
    for sid, row in sk_raw.items():
        for r in row.get("skill_result") or []:
            desc_of_effect.setdefault(str(r.get("effect_id")), row.get("desc") or "")

    # base → 挂载者 buff → desc
    base_to_buff: dict[str, list[str]] = defaultdict(list)
    for bid, b in data.buffs.items():
        for x in b.get("buff_base_ids") or []:
            base_to_buff[str(x)].append(bid)

    drafts: dict[str, dict] = {}
    pending: dict[str, str] = {}
    for order_s, info in types.items():
        if not info.get("automatable"):
            continue
        pos = {int(k): v for k, v in info["pos"].items()}
        kinds = {v["type"] for v in pos.values()}
        payload_pos = [i for i, v in pos.items() if v["type"] in ("buff_ref", "effect_ref")]
        elem_pos = [i for i, v in pos.items() if v["type"] == "element_code"]
        count_pos = [i for i, v in pos.items() if v["type"] == "small_count"]

        # 只处理"简单族"：≤2 个 payload 引用 且 非 payload 位 ≤ 2
        if len(payload_pos) > 2 or len(pos) > 6:
            pending[order_s] = f"参数位过多（{len(pos)} 位，payload {len(payload_pos)}）"
            continue
        if not payload_pos:
            pending[order_s] = "无 payload 引用"
            continue

        # 抽 desc 定触发时机
        trigger = "passive"
        samples: list[str] = []
        for base_id in base_to_buff:
            base = data.buff_bases.get(base_id)
            if not base or int(base.get("buffbase_order") or 0) != int(order_s):
                continue
            for bid in base_to_buff[base_id]:
                d = desc_of_effect.get(bid)
                if d:
                    samples.append(d[:60])
                    for name, pat in TRIGGER_PATTERNS:
                        if pat.search(d):
                            trigger = name
                            break
            if len(samples) >= 3:
                break
        if not samples:
            pending[order_s] = "无 desc 样本，无法定触发时机"
            continue


        op = {
            "op": "apply_payload",
            "payload_params": payload_pos,
        }
        if elem_pos:
            op["element_param"] = elem_pos[0]
        if count_pos and not elem_pos:
            op["count_param"] = count_pos[0]

        # 目标推断（desc 投票）：敌方获得 / 自己获得
        votes = {"self": 0, "enemy": 0}
        for d in samples:
            if re.search(r"敌方(获得|受到|失去|被)|给对方|使敌方", d):
                votes["enemy"] += 1
            elif re.search(r"自己获得|自身获得|自己回复|回复自己", d):
                votes["self"] += 1
        if votes["enemy"] > votes["self"]:
            op["target"] = "enemy"
        elif votes["self"] > votes["enemy"]:
            op["target"] = "self"
        else:
            pending[order_s] = "目标无法判定（票数相同或无目标词）"
            continue
        drafts[order_s] = {
            "name": f"BFT_auto_{order_s}",
            "mode": "auto",
            "trigger": trigger,
            "arity": max(pos) + 1,
            "ops": [op],
            "rows": info["rows"],
            "signature": info["signature"],
            "samples": samples[:3],
            "evidence": "E2 参数位类型自动识别（buff/effect 引用自证）+ desc 抽样定时机；待交叉验证",
        }

    out = ROOT / "data" / "game" / "official" / "draft_family_schemas.yaml"
    import yaml
    out.write_text(yaml.safe_dump(
        {"schema_version": 1, "status": "draft（需人工确认后并入 buff_family_schemas.yaml）",
         "families": drafts, "pending": pending},
        allow_unicode=True, sort_keys=False), encoding="utf-8")

    print(f"生成草案 {len(drafts)} 族；待人工确认 {len(pending)} 族\n")
    for order_s, d in sorted(drafts.items(), key=lambda x: -x[1]["rows"]):
        print(f"order {order_s:>4} ({d['rows']:>2}行) trigger={d['trigger']:<11}"
              f" {d['signature'][:52]}")
        if d["samples"]:
            print(f"       例: {d['samples'][0]}")
    print(f"\n→ {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
