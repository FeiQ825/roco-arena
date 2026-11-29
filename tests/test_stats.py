from __future__ import annotations

from roco_arena.core.stats import apply_nature, load_natures


def test_all_30_natures_are_valid():
    natures, rules = load_natures()
    assert len(natures) == 30
    assert len({n.name_zh for n in natures.values()}) == 30
    assert rules.pvp_positive == 0.20
    assert rules.pvp_negative == -0.10


def test_pvp_nature_positive_20_negative_10():
    """NATURE_CONF：正向 1000+200*5=2000bp，负向 1000bp（PVP 同样生效）。"""
    panel = {"hp": 100, "atk": 100, "defense": 100, "spatk": 100, "spdef": 100, "speed": 100}
    out = apply_nature(panel, "固执", pvp=True)
    assert abs(out["atk"] - 120) < 1e-9
    assert abs(out["spatk"] - 90) < 1e-9
    assert panel["atk"] == 100  # input untouched


def test_nature_directions_match_nature_conf():
    """官方 30 性格方向（NATURE_CONF 79..84 = hp/atk/spatk/def/spdef/speed）。"""
    natures, _ = load_natures()
    by_name = {n.name_zh: (n.up, n.down) for n in natures.values()}
    assert by_name["固执"] == ("atk", "spatk")
    assert by_name["稳重"] == ("defense", "atk")
    assert by_name["胆小"] == ("speed", "atk")
    assert by_name["沉默"] == ("hp", "atk")
    assert by_name["聪明"] == ("spatk", "atk")
    # 30 个有序 (up, down) 组合互不重复
    assert len({v for v in by_name.values()}) == 30


def test_normal_nature_negative_10_and_star_scaling():
    panel = {"hp": 100, "atk": 100, "defense": 100, "spatk": 100, "spdef": 100, "speed": 100}
    out0 = apply_nature(panel, "固执", pvp=False, star=0)
    assert abs(out0["atk"] - 110) < 1e-9
    assert abs(out0["spatk"] - 90) < 1e-9
    out5 = apply_nature(panel, "固执", pvp=False, star=5)
    assert abs(out5["atk"] - 120) < 1e-9


def test_hp_nature():
    panel = {"hp": 100, "atk": 100, "defense": 100, "spatk": 100, "spdef": 100, "speed": 100}
    out = apply_nature(panel, "沉默", pvp=True)
    assert abs(out["hp"] - 120) < 1e-9
    assert abs(out["atk"] - 90) < 1e-9
    # 勇敢 raises atk, lowers speed
    out2 = apply_nature(panel, "勇敢", pvp=True)
    assert abs(out2["atk"] - 120) < 1e-9
    assert abs(out2["speed"] - 90) < 1e-9
