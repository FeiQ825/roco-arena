"""PVP 随机技能与 23/24 特殊血脉装配（设计补全，E3）。

官方表只给出 `PVP_RANDOM_SKILL_LIST_CONF` 的 61 组技能池和
`PVP_RANDOM_SKILL_LIBRARY_CONF` 的 battle_type 索引，服务器选池算法未随客户端
发布。这里采用可复现的自研口径，所有池子仍只取官方表：

1. 命运对决（2001/9001）每只精灵 4 个技能按「攻击 / 防御 / 变化 / 通用」四槽
   从官方池抽取：
   - 攻击槽：`1<主系别码>0001`（缺池回落 `1001`）
   - 防御槽：`2<副系别码/主系别码>0001`（缺池回落 `2001`）
   - 变化槽：`3<主系别码>0001`（缺池回落 `3001`）
   - 通用槽：`4001`，冲突时用其他通用池补足
2. 23 号污染血脉：4 个技能全部从上述随机池抽取（对应官方
   `PET_BLOOD_CONF[23].tips_desc`「拥有4个随机技能，无法更换」）。
3. 24 号奇异血脉：保留 3 个自身合法池技能，另 1 个从随机池中抽一个
   「不在自身常规技能池内」的技能（对应 tips_desc「拥有1个常规状态无法
   学习的技能」）。
4. 手动建队 / 开战入口校验同一口径；23 号必须 4 个均来自随机池且不重复，
   24 号最多 1 个自身池外技能且必须来自随机池。

以上数值与池子选择为 E3 设计补全，不冒充官方服务器实现；随机源由调用方
（`TeamService.generate` 的 seed RNG）提供，保证同 seed 可复现。
"""

from __future__ import annotations

import random
from typing import Any, Callable, Iterable

RANDOM_SKILL_MODES = frozenset({"2001", "9001"})
SPECIAL_BLOODLINES = frozenset({23, 24})
BLOOD_POLLUTION = 23
BLOOD_FANTASTIC = 24


def mode_uses_random_skills(mode: dict[str, Any] | None) -> bool:
    """2001/9001 是否使用随机技能（官方描述：2001 随机精灵与技能；9001 随机精灵）。"""
    if not mode:
        return False
    mode_id = str(mode.get("pvp_mode_id")
                  or ((mode.get("raw") or {}).get("id"))
                  or "")
    return mode_id in RANDOM_SKILL_MODES


def _primary_codes(data, petbase_id: str) -> list[int]:
    elems = list((getattr(data, "pet_elements", {}) or {}).get(str(petbase_id)) or [])
    zh2code = getattr(data, "element_zh2code", {}) or {}
    out: list[int] = []
    for zh in elems:
        try:
            code = int(zh2code.get(zh))
        except (TypeError, ValueError):
            continue
        if code not in out:
            out.append(code)
    return out


def _pool_ids(data, pool_id: str, allowed: Callable[[str], bool] | None = None) -> list[str]:
    pools = getattr(data, "pvp_random_skill_pools", {}) or {}
    moves = getattr(data, "moves", {}) or {}
    out: list[str] = []
    for raw in pools.get(str(pool_id)) or []:
        sid = str(raw)
        if sid not in moves or sid in out:
            continue
        if allowed is not None and not allowed(sid):
            continue
        out.append(sid)
    return out


def _draw_from_chain(data, pool_chain: Iterable[str], used: set[str],
                     rng: random.Random,
                     allowed: Callable[[str], bool] | None = None) -> str | None:
    for pool_id in pool_chain:
        if not pool_id:
            continue
        cands = sorted(sid for sid in _pool_ids(data, str(pool_id), allowed)
                       if sid not in used)
        if cands:
            return rng.choice(cands)
    return None


def _draw_from_all_pools(data, used: set[str], rng: random.Random,
                         allowed: Callable[[str], bool] | None = None) -> str | None:
    pools = getattr(data, "pvp_random_skill_pools", {}) or {}
    for pool_id in sorted(pools, key=str):
        cands = sorted(sid for sid in _pool_ids(data, str(pool_id), allowed)
                       if sid not in used)
        if cands:
            return rng.choice(cands)
    flat = sorted(str(sid) for sid in (getattr(data, "pvp_random_skills", []) or [])
                  if str(sid) in (getattr(data, "moves", {}) or {})
                  and str(sid) not in used
                  and (allowed is None or allowed(str(sid))))
    return rng.choice(flat) if flat else None


def random_skill_roster(data, petbase_id: str, rng: random.Random, *,
                        allowed: Callable[[str], bool] | None = None) -> list[str]:
    """按四槽设计从官方随机池抽 4 个不重复技能（可能不足 4 个，由调用方处理）。"""
    codes = _primary_codes(data, str(petbase_id))
    if codes:
        atk_code = codes[0]
        def_code = codes[1] if len(codes) > 1 else codes[0]
        specs = [
            (f"1{atk_code:02d}0001", "1001"),
            (f"2{def_code:02d}0001", "2001"),
            (f"3{atk_code:02d}0001", "3001"),
            ("4001", None),
        ]
    else:
        specs = [("1001", None), ("2001", None), ("3001", None), ("4001", None)]
    chosen: list[str] = []
    used: set[str] = set()
    fallback_pools = ("3001", "1001", "2001", "4001")
    for primary, fallback in specs:
        chain = [primary]
        if fallback and fallback != primary:
            chain.append(fallback)
        chain.extend(p for p in fallback_pools if p not in chain)
        sid = _draw_from_chain(data, chain, used, rng, allowed)
        if sid is None:
            sid = _draw_from_all_pools(data, used, rng, allowed)
        if sid is None:
            continue
        used.add(sid)
        chosen.append(sid)
    return chosen


def special_fantastic_skill(data, petbase_id: str, rng: random.Random, *,
                            used: Iterable[str] = (),
                            allowed: Callable[[str], bool] | None = None) -> str | None:
    """24 号奇异血脉：抽 1 个不在自身常规技能池内的官方随机技能。"""
    pb = str(petbase_id)
    moves = getattr(data, "moves", {}) or {}
    own = {str(x) for x in
           (getattr(data, "pet_skill_pools", {}) or {}).get(pb, [])}
    used_set = {str(x) for x in used}
    codes = _primary_codes(data, pb)
    pool_chain: list[str] = []
    if codes:
        c = codes[0]
        pool_chain.extend([f"3{c:02d}0001", f"1{c:02d}0001", f"2{c:02d}0001"])
    pool_chain.extend(["4001", "3001", "1001", "2001"])
    for pool_id in pool_chain:
        cands = sorted(sid for sid in _pool_ids(data, pool_id, allowed)
                       if sid not in own and sid not in used_set)
        if cands:
            return rng.choice(cands)
    flat = sorted(
        str(sid) for sid in (getattr(data, "pvp_random_skills", []) or [])
        if str(sid) in moves and str(sid) not in own
        and str(sid) not in used_set
        and (allowed is None or allowed(str(sid)))
    )
    return rng.choice(flat) if flat else None


def special_bloodline_move_error(data, petbase_id: str, bloodline: int | str | None,
                                 move_ids: Iterable[str]) -> str | None:
    """校验 23/24 特殊血脉技能；合法返回 None，否则返回中文原因。"""
    try:
        blood = int(bloodline or 0)
    except (TypeError, ValueError):
        return None
    if blood not in SPECIAL_BLOODLINES:
        return None
    pb = str(petbase_id)
    moves = [str(x) for x in move_ids]
    pool = {str(x) for x in (getattr(data, "pvp_random_skills", []) or [])}
    if len(set(moves)) != len(moves):
        return f"血脉 {blood} 的技能不能重复"
    if blood == BLOOD_POLLUTION:
        bad = [sid for sid in moves if sid not in pool]
        if bad:
            return (f"污染血脉需要 4 个 PVP 随机技能，以下技能不在随机池："
                    f"{', '.join(bad)}")
        return None
    own = {str(x) for x in
           (getattr(data, "pet_skill_pools", {}) or {}).get(pb, [])}
    outside = [sid for sid in moves if own and sid not in own]
    if len(outside) > 1:
        return (f"奇异血脉最多携带 1 个常规状态无法学习的技能，"
                f"当前有 {len(outside)} 个：{', '.join(outside)}")
    bad = [sid for sid in outside if sid not in pool]
    if bad:
        return (f"奇异血脉的特殊技能必须来自 PVP 随机技能池："
                f"{', '.join(bad)}")
    return None
