"""STAB 采样判定回归：合成伤害记录，不依赖真实 pcap。

覆盖：
- 同威力异系、同克制、重复一致 → 比值 = 本系倍率
- 方向（--stab-skill 为 B 端）自动取倒数
- 重复伤害漂移 / 护盾 / 暴击 → 样本作废
- 克制类型不同时按 2×/1×/0.5× 折算
- source_id 解码（技能 id×100；buff id 不能误认）
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    if "verify_stab_sample" in sys.modules:
        return sys.modules["verify_stab_sample"]
    path = ROOT / "data_import" / "verify_stab_sample.py"
    spec = importlib.util.spec_from_file_location("verify_stab_sample", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["verify_stab_sample"] = mod
    spec.loader.exec_module(mod)
    return mod


M = _load()


def rec(seq, skill, damage, *, element="光", power=80, restraint=0,
        crit=False, shield=False, hp_after=100, caster=1, target=2):
    return M.Dmg(seq=seq, caster=caster, target=target, skill_id=skill,
                 skill_name=skill, element=element, category="magic",
                 power=power, restraint=restraint, crit=crit, shield=shield,
                 damage=damage, hp_after=hp_after)


def test_ratio_is_stab():
    recs = [rec(0, "111", 150), rec(2, "111", 150),
            rec(4, "222", 100, element="地"), rec(6, "222", 100, element="地")]
    samples = M.analyze(recs, stab_skill="111")
    assert len(samples) == 1
    s = samples[0]
    assert s.valid and s.a == "111" and s.b == "222"
    assert abs(s.ratio - 1.5) < 1e-9
    assert s.matches == [1.5]
    assert M.verdict(samples)["stab"] == 1.5


def test_orientation_inverts_ratio():
    recs = [rec(0, "111", 100), rec(2, "111", 100),          # 异系
            rec(4, "222", 150, element="地"), rec(6, "222", 150, element="地")]  # 本系
    samples = M.analyze(recs, stab_skill="222")
    s = samples[0]
    assert s.a == "222" and s.b == "111"
    assert abs(s.ratio - 1.5) < 1e-9


def test_drift_invalidates():
    recs = [rec(0, "111", 150), rec(2, "111", 160),
            rec(4, "222", 100, element="地"), rec(6, "222", 100, element="地")]
    samples = M.analyze(recs, stab_skill="111")
    assert samples and not samples[0].valid
    assert M.verdict(samples)["status"] == "no_sample"
    assert any("不一致" in w for w in samples[0].warnings)


def test_shield_and_crit_excluded():
    for kwargs in ({"shield": True}, {"crit": True}):
        recs = [rec(0, "111", 150, **kwargs), rec(2, "111", 150),
                rec(4, "222", 100, element="地"), rec(6, "222", 100, element="地")]
        samples = M.analyze(recs, stab_skill="111")
        assert samples and not samples[0].valid


def test_mixed_restraint_corrected():
    recs = [rec(0, "111", 300, restraint=1), rec(2, "111", 300, restraint=1),
            rec(4, "222", 100, element="地", restraint=0),
            rec(6, "222", 100, element="地", restraint=0)]
    assert M.analyze(recs, stab_skill="111") == []      # 默认不允许混克制
    samples = M.analyze(recs, stab_skill="111", allow_mixed=True)
    s = samples[0]
    assert s.mixed and abs(s.ratio - 1.5) < 1e-9
    assert M.verdict(samples)["stab"] == 1.5


def test_floor_band_and_candidates():
    lo, hi = M._floor_band([150, 150], [100, 100])
    assert lo < 1.5 < hi
    assert M._candidates(1.5, (lo, hi)) == [1.5]


def test_skill_from_source():
    skills = {"7150190": {"skill_id": "7150190"}, "7170200": {"skill_id": "7170200"}}
    assert M.skill_from_source(715019000, skills)["skill_id"] == "7150190"
    assert M.skill_from_source(7170200, skills)["skill_id"] == "7170200"
    assert M.skill_from_source(20070010, skills) is None


def test_pet_enhance_from_petbase():
    # PETBASE 的 E0 字段：迪莫 light_enhance=2500 / 恶魔叮 wing+demon=2500
    assert M.pet_enhance("迪莫").get("光") == 1.25
    assert M.pet_enhance("恶魔叮").get("翼") == 1.25
    assert M.pet_enhance("恶魔叮").get("恶") == 1.25


def test_verdict_separates_known_enhance():
    # 实测总倍率 1.25 = PETBASE 元素强化 → 额外本系加成 1.0
    samples = M.analyze([rec(0, "111", 125), rec(2, "111", 125),
                         rec(4, "222", 100, element="地"), rec(6, "222", 100, element="地")],
                        stab_skill="111")
    v = M.verdict(samples, known_enhance=1.25)
    assert abs(v["extra_stab"] - 1.0) < 1e-9
    assert v["extra_candidates"] == [1.0]


def test_verdict_detects_extra_stab():
    # 总倍率 1.5 / 已知强化 1.25 = 额外 1.2
    samples = M.analyze([rec(0, "111", 150), rec(2, "111", 150),
                         rec(4, "222", 100, element="地"), rec(6, "222", 100, element="地")],
                        stab_skill="111")
    v = M.verdict(samples, known_enhance=1.25)
    assert abs(v["extra_stab"] - 1.2) < 1e-9


def test_extract_records_dedupes_protocol_duplicate():
    """实测：同一 Perform 会从 0x1324/0x13FC 各解一遍，完全相同的记录要去重。"""
    skills = {"7150190": {"skill_id": "7150190", "power_params": [60],
                          "category": "physical", "element": "翼"}}

    def ev(hp_after):
        return {"type": "damage", "caster_id": 4, "target_id": 403,
                "source_id": 715019000, "restraint_type": 0,
                "is_critical": 0, "has_shield": 0,
                "sync": [{"pet_id": 403, "hp_change": -131, "hp_result": hp_after}]}

    class Cap:
        events = [ev(379), ev(379), ev(248)]      # 前两条重复，第三条是真第二段

    recs = M.extract_records(Cap(), skills)
    assert [(r.damage, r.hp_after) for r in recs] == [(131, 379), (131, 248)]
