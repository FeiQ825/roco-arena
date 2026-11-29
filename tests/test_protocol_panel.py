"""协议 Enter 六维面板解析（不需要 pcap；手工构造 protobuf wire）。"""

from __future__ import annotations

from roco_arena.protocol.battle import _parse_enter_pet


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _fld(num: int, wire: int, payload: bytes) -> bytes:
    return _varint((num << 3) | wire) + payload


def _var(num: int, value: int) -> bytes:
    return _fld(num, 0, _varint(value))


def _msg(num: int, payload: bytes) -> bytes:
    return _fld(num, 2, _varint(len(payload)) + payload)


def test_enter_pet_panel_from_wire():
    # attribute_info: 1=hp / 2=attack / 3=special_attack / 4=defense /
    # 5=special_defense / 6=speed；每维 2=talent / 3=base_value / 6=effort
    values = {
        1: (125, 48, 323, 100),
        2: (58, 0, 74, 50),
        3: (127, 48, 176, 50),
        4: (94, 0, 113, 50),
        5: (132, 48, 182, 50),
        6: (85, 0, 104, 50),
    }
    attr = b"".join(
        _msg(idx, _var(1, race) + _var(2, talent) + _var(3, base) + _var(6, effort))
        for idx, (race, talent, base, effort) in values.items())
    common = (_var(15, 3005) + _var(7, 11) + _var(47, 4) + _msg(14, attr))
    inside = _var(1, 401) + _var(2, 1)
    pet = _msg(1, inside) + _msg(2, common)

    parsed = _parse_enter_pet(pet)
    assert parsed["petbase_id"] == 3005
    assert parsed["nature"] == 11
    assert parsed["blood_id"] == 4
    assert parsed["panel"] == {
        "hp": 323, "attack": 74, "special_attack": 176,
        "defense": 113, "special_defense": 182, "speed": 104,
    }
    assert parsed["talent"]["hp"] == 48
    assert parsed["effort"]["speed"] == 50


def test_round_start_pet_skill_from_wire():
    from roco_arena.protocol.battle import BattleCapture, _parse_round_start
    # 4 个 type=1 已装备技能 + 1 个 type=2 特性/默认技（应被忽略）
    skills = b"".join(
        _msg(2, _var(1, sid) + _var(3, typ))
        for sid, typ in ((717021000, 1), (705017000, 1),
                         (703024000, 1), (709024000, 1), (20021600, 2)))
    pet_skill = _var(1, 401) + skills
    du = _var(1, 100000001) + _msg(7, pet_skill)
    info = _var(1, 35) + _msg(44, du)
    cmd = _msg(2, info) + _var(3, 1)
    pb = _msg(3, cmd)

    cap = BattleCapture()
    _parse_round_start(pb, cap)
    assert cap.pet_skills[401] == ["717021", "705017", "703024", "709024"]


def _opponent_state(pet_id=6, max_hp=514, hp=121, speed=134,
                    defense=201, petbase=3013, nature=29, blood=13):
    vals = [0] * 97
    vals[1] = max_hp
    vals[25] = hp
    state = (_var(1, pet_id) + _var(21, 410013) + _var(22, petbase)
             + _var(71, speed) + _var(72, defense) + _var(91, 60)
             + b"".join(_var(6, v) for v in vals))
    common = (_var(2, 410013) + _var(7, nature) + _var(10, 60)
              + _var(15, petbase) + _var(47, blood))
    return _msg(1, state) + _msg(2, common)


def test_opponent_unit_from_wire():
    """对手单位：field1.6[1]=最大HP、[25]=当前HP、71=速度、72=防御。"""
    from roco_arena.protocol.battle import _parse_opponent_unit
    u = _parse_opponent_unit(_opponent_state())
    assert u["pet_id"] == 6
    assert u["petbase_id"] == 3013
    assert u["max_hp"] == 514
    assert u["hp"] == 121
    assert u["speed"] == 134
    assert u["defense"] == 201
    assert u["nature"] == 29
    assert u["blood_id"] == 13


def test_opponent_units_620_from_wire():
    """观战 6.20：1=uid，3=repeated unit。"""
    from roco_arena.protocol.battle import (BattleCapture,
                                            _parse_opponent_units_620)
    blob = _var(1, 100000003) + _msg(3, _opponent_state())
    cap = BattleCapture()
    _parse_opponent_units_620([(20, 2, blob)], cap)
    assert cap.opponent_units[6]["max_hp"] == 514
    assert cap.opponent_units[6]["uid"] == 100000003


def test_finish_units_from_wire():
    """finish 1.8：每只的 petbase / 剩余 HP / 最大 HP / 伤害。"""
    from roco_arena.protocol.battle import _parse_finish_units
    unit = (_var(2, 3) + _var(3, 60) + _var(4, 39741) + _var(8, 0)
            + _var(9, 0) + _var(10, 1) + _var(11, 410746)
            + _var(12, 3753) + _var(13, 582006)
            + _var(19, 427) + _var(20, 469))
    units = _parse_finish_units([(1, 2, _msg(8, unit))])
    assert units[0]["petbase_id"] == 3753
    assert units[0]["player_uid"] == 582006
    assert units[0]["hp_left"] == 427
    assert units[0]["hp_max"] == 469
    assert units[0]["damage"] == 39741
    assert units[0]["alive"] == 3


def test_finish_rosters_equipped_four(data=None):
    """finish 1.5.7：技能槽位 1-4 = 对手已装备的 4 技能。"""
    from roco_arena.protocol.battle import _parse_finish_rosters

    def skill(sid, slot):
        return _msg(1, _var(1, sid) + _var(2, 1) + _var(5, slot))

    skills = b"".join(skill(sid, slot) for sid, slot in
                      ((7021090, 1), (7160270, 2), (7180260, 3),
                       (7180160, 4), (7020510, 0)))
    pet = (_var(2, 410465) + _var(10, 60) + _var(15, 3469)
           + _msg(12, skills))
    out = _parse_finish_rosters([(1, 2, _msg(5, _msg(7, pet)))])
    assert out[0]["uid"] == 410465
    assert out[0]["petbase_id"] == 3469
    assert out[0]["equipped"] == [7021090, 7160270, 7180260, 7180160]
    assert len(out[0]["skills"]) == 5


def test_perform_skill_id_is_x100():
    """perform 的 skill_id/source_id 在 wire 上是 ×100（713011000→7130110）。"""
    from roco_arena.protocol.battle import _decode_perform_item
    cast = _var(1, 401) + _var(2, 6) + _var(3, 713011000)
    ev = _decode_perform_item([(1, 0, 1), (2, 0, 1), (39, 0, 1), (3, 2, cast)])
    assert ev["type"] == "skill_cast"
    assert ev["skill_id"] == 7130110

    dmg = (_var(1, 6) + _var(2, 401) + _var(3, 713011000)
           + _var(5, 0) + _var(6, 1))
    ev2 = _decode_perform_item([(1, 0, 4), (2, 0, 1), (39, 0, 2), (6, 2, dmg)])
    assert ev2["type"] == "damage"
    assert ev2["source_id"] == 7130110
