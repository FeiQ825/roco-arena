"""形态切换工具：萌化退化 / 首领化 / 进化。

官方锚点：
* 萌化 21020040 desc「退化到上一阶，种族资质相应降低」
  → ``PETBASE.degenerate_pet_id``；
* 首领化 7800250 desc「恢复100%生命并进化为首领形态」
  → ``PETBASE.bosspetbase_id_arry[0]``。

HP 按当前比例保留，面板按目标形态的种族值重算；技能槽/性格/血脉不变。
"""

from __future__ import annotations

from typing import Any, Callable

from .panel import panel_from_petbase
from .state import StatBlock

PVP_EFFORT = {
    "hp": 100, "attack": 50, "defense": 50,
    "special_attack": 50, "special_defense": 50, "speed": 50,
}


def apply_petbase(target: Any, data: Any, new_pb: str | int,
                  kind: str = "form_changed",
                  log: Callable[[dict], None] | None = None) -> bool:
    """把 target 切换到 new_pb 形态；返回是否发生切换。"""
    row = (getattr(data, "petbase", None) or {}).get(str(new_pb)) or {}
    if not row:
        return False
    hp_before = target.hp
    panel = panel_from_petbase(row, int(target.level or 60), talent={},
                               effort=PVP_EFFORT)
    old = target.species_id
    target.species_id = str(new_pb)
    target.base_stats = StatBlock(
        hp=panel["hp"], atk=panel["attack"], defense=panel["defense"],
        spatk=panel["special_attack"], spdef=panel["special_defense"],
        speed=panel["speed"],
    )
    target.max_hp = panel["hp"]
    # 保持绝对 HP（E2 抓包：化茧 96→0→96，形态变化后仍是 96），不按比例缩放
    target.hp = max(1, min(panel["hp"], hp_before))
    target.ability_id = str(row.get("pet_feature") or "") or None
    if log:
        log({"kind": kind, "target": target.instance_id,
             "from": old, "to": str(new_pb), "hp": target.hp,
             "max_hp": target.max_hp,
             "evidence": "E0 PETBASE.degenerate_pet_id / bosspetbase_id_arry"})
    return True


def degenerate(target: Any, data: Any,
               log: Callable[[dict], None] | None = None) -> bool:
    """萌化：退化到 PETBASE.degenerate_pet_id。"""
    row = (getattr(data, "petbase", None) or {}).get(str(target.species_id)) or {}
    deg = row.get("degenerate_pet_id")
    if not deg:
        return False
    return apply_petbase(target, data, str(deg), "form_degenerated", log)


def boss_form(target: Any, data: Any,
              log: Callable[[dict], None] | None = None) -> bool:
    """首领化：进化为 PETBASE.bosspetbase_id_arry[0]。"""
    row = (getattr(data, "petbase", None) or {}).get(str(target.species_id)) or {}
    boss = (row.get("bosspetbase_id_arry") or [None])[0]
    if not boss:
        return False
    return apply_petbase(target, data, str(boss), "form_changed", log)
