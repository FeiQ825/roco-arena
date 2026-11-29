"""测试公用构造器（不参与 pytest 收集）。

新测试优先复用：
    from tests.helpers import make_pet, make_battle
避免每个测试文件重复写 `_mk/_battle`（历史文件保留原写法，逐步迁移）。

约定：
* `make_pet` 用官方 PETBASE 面板（60 级、默认零努力），可覆盖 HP/能量/系别；
* `make_battle` 建 1v1 的 BattleState + BattleEngine，并跑 `battle_start`。
"""

from __future__ import annotations

from typing import Iterable

from roco_arena.engine import (BattleEngine, BattleState, CombatantState,
                               EngineData, FieldState, MoveSlot, SideState,
                               StatBlock)
from roco_arena.engine.panel import panel_from_petbase


def make_pet(data: EngineData, pid: str, iid: str,
             moves: Iterable[str], *, hp: int | None = None,
             energy: int = 10, elements: list[str] | None = None,
             stats: StatBlock | None = None, level: int = 60,
             ability_id: str | None = None,
             weight_kg: float | None = None) -> CombatantState:
    """构造一只战斗精灵。

    * 默认用官方 PETBASE 面板（60 级）；
    * `stats` 覆盖整块六维（旧测试的固定 StatBlock 场景）；
    * `hp` 覆盖当前/最大 HP（沙包场景）；
    * `ability_id` 覆盖特性（默认取 PETBASE.pet_feature）。
    """
    row = data.petbase[pid]
    panel = panel_from_petbase(row, level)
    block = stats or StatBlock(hp=panel["hp"], atk=panel["attack"],
                               defense=panel["defense"],
                               spatk=panel["special_attack"],
                               spdef=panel["special_defense"],
                               speed=panel["speed"])
    max_hp = hp if hp is not None else block.hp
    return CombatantState(
        instance_id=iid, species_id=pid, name=row.get("name") or pid, level=level,
        elements=list(elements or []),
        ability_id=str(ability_id or row.get("pet_feature") or "") or None,
        base_stats=block,
        hp=max_hp, max_hp=max_hp, energy=energy, weight_kg=weight_kg,
        move_slots=[MoveSlot(data.moves[m], i) for i, m in enumerate(moves)],
    )


def make_battle(data: EngineData, player: CombatantState,
                opponent: CombatantState, *, mode_id: str = "1001",
                seed: int = 1,
                pvp_config=None) -> tuple[BattleState, BattleEngine]:
    st = BattleState(battle_id="test", mode_id=mode_id)
    st.sides["player"] = SideState("player", "A", [player], 0, 4)
    st.sides["opponent"] = SideState("opponent", "B", [opponent], 0, 4)
    st.field = FieldState()
    eng = BattleEngine(st, data, seed=seed, pvp_config=pvp_config)
    eng.battle_start()
    return st, eng
