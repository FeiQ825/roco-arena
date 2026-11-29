"""Buff 族驱动（buffbase_order = 客户端 Enum.BuffType）测试。

BFT_DAMNUM_CHANGE（order 11）：params[4] = 伤害变化万分比
- -9000 减伤 90%（灵质化 desc"减伤90%"）
- -5000 减伤 50%（风墙 desc"减伤50%"）
- 正数 = 增伤（受击方受伤加重）
覆盖 147 个 buff（旧手工表仅 17）。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from roco_arena.engine import EngineData, StatBlock
from tests.helpers import make_battle, make_pet
from roco_arena.engine import buff_orders as bford
from roco_arena.engine import buffs as bufmod
from roco_arena.engine.damage import DamageContext


@pytest.fixture(scope="module")
def data() -> EngineData:
    return EngineData.load()


def _pet(data, uid, hp=9999, speed=100):
    return make_pet(
        data, "3001", uid, ["7020360"],
        stats=StatBlock(hp=hp, atk=100, defense=100,
                        spatk=100, spdef=100, speed=speed),
        hp=hp,
    )


def _engine(data):
    p, f = _pet(data, "p"), _pet(data, "f")
    st, eng = make_battle(data, p, f, mode_id="pvp_ranked")
    return st, eng, p, f


def _apply(data, pet, buff_id):
    bdef = data.buffs[buff_id]
    base = data.buff_bases[str(bdef["buff_base_ids"][0])]
    bufmod.apply_buff(pet, bdef, base, stacks=1, source_uid="x")


def _dmg(data, eng, st, p, f):
    ctx = DamageContext(attacker=p, defender=f, move=data.moves["7020360"],
                        slot=p.move_slots[0], field=st.field, data=data,
                        rng=eng.rng, enemy_team=[p], first_strike=True)
    return eng.damage_model.compute(ctx).damage


def test_family_covers_far_more_than_old_table(data):
    """order 11 覆盖 ≥100 个 buff（旧手工表 17）。"""
    n = 0
    for bid, b in data.buffs.items():
        for x in b.get("buff_base_ids") or []:
            row = data.buff_bases.get(str(x)) or {}
            if row.get("buffbase_order") == 11:
                n += 1
                break
    assert n >= 100, f"order 11 只覆盖 {n}"


def test_90pct_reduction(data):
    """灵质化（order 11, params[4]=-9000）：减伤 90%。"""
    st, eng, p, f = _engine(data)
    base = _dmg(data, eng, st, p, f)
    _apply(data, f, "20110020")     # 绝对防御（order 11, -9000）
    assert abs(_dmg(data, eng, st, p, f) / base - 0.10) < 0.03


def test_50pct_reduction(data):
    """风墙族（order 11, -5000）：减伤 50%。"""
    st, eng, p, f = _engine(data)
    base = _dmg(data, eng, st, p, f)
    _apply(data, f, "20231380")     # order 11 base 2011162 params[4]=-5000
    assert abs(_dmg(data, eng, st, p, f) / base - 0.50) < 0.05


def test_positive_change_amplifies(data):
    """正数 params[4] = 增伤（受击方受伤加重）。"""
    st, eng, p, f = _engine(data)
    base = _dmg(data, eng, st, p, f)
    # 找一个 order 11 且 params[4] > 0 的 buff
    target = None
    for bid, b in data.buffs.items():
        for x in b.get("buff_base_ids") or []:
            row = data.buff_bases.get(str(x)) or {}
            if row.get("buffbase_order") != 11:
                continue
            grp = [(q.get("params") or [None])[0] for q in row.get("buffbase_param") or []]
            if len(grp) > 4 and isinstance(grp[4], int) and grp[4] > 0:
                target = bid
                break
        if target:
            break
    assert target, "应存在增伤类 order 11 buff"
    _apply(data, f, target)
    assert _dmg(data, eng, st, p, f) > base


def test_skill_power_add_order64(data):
    """order 64 op=1：指定技能威力+20（共鸣"携带的虫鸣技能威力+20"，E0）。"""
    st, eng, p, f = _engine(data)
    from roco_arena.engine import buff_orders as bo
    move = data.moves["7130160"]     # 虫鸣
    assert bo.skill_power_add(data, p, move) == 0
    _apply(data, p, "20640540")      # 共鸣 buff（含 base 2064054）
    assert bo.skill_power_add(data, p, move) == 20
    assert bo.skill_power_add(data, p, data.moves["7020360"]) == 0, "非目标技能不受影响"


def test_skill_cost_add_order64(data):
    """order 64 op=2：能耗 -1（能量守恒"两侧技能能耗永久-1"，E0）。"""
    st, eng, p, f = _engine(data)
    from roco_arena.engine import buff_orders as bo
    move = data.moves["7000320"]     # 防御（系别无关，用 scope=8 水系匹配不到）
    assert bo.skill_cost_add(data, p, move) == 0
    _apply(data, p, "20640730")
    # scope=8 系别 5(水)：对水系技能生效
    water = next((m for m in data.moves.values()
                  if m.element == "水" and m.energy_cost > 0), None)
    assert water is not None
    assert bo.skill_cost_add(data, p, water) == -1
