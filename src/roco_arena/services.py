"""Service layer: validation + orchestration. No SQL here."""

from __future__ import annotations

import json
import random
import sqlite3
import uuid

from . import repositories as repo
from .config import ROOT
from .core.stats import apply_nature, load_natures, resolve_nature_name
from .engine.state import BattleState, CombatantState, FieldState, SideState

NATURES = [n.name_zh for n in load_natures()[0].values()]
STAT_KEYS = ("hp", "atk", "def", "spatk", "spdef", "speed")
_DEFAULT_MODE_KEYS = ("pvp_ranked", "ranked", "default")


class ValidationError(ValueError):
    pass


def _team_id() -> str:
    return "t-" + uuid.uuid4().hex[:10]


class DataService:
    """只保留运行状态；精灵/技能/官方表的读取统一走 `dex.py`（官方 PETBASE）。"""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def health(self) -> dict:
        return repo.health(self.conn)


@staticmethod
def _pick_official_variant(cands, row):
    """同名官方技能里选与 NRC 行同型的变体（重名 407 组，不能按首条取）。"""
    want_cat = row.get("category")
    want_cost = int(row.get("energy_cost") or 0)
    want_power = int(row.get("power") or 0)

    def score(move) -> tuple:
        cat = move.category
        cat_ok = cat == want_cat or {str(cat), str(want_cat)} <= {"status", "defense"}
        cost_ok = int(move.energy_cost or 0) == want_cost
        power_ok = int((move.power_params or [0])[0] or 0) == want_power
        sid = str(move.skill_id)
        # 700xxxx 是系统/占位变体、788xxxx 是 boss/测试段；同分时优先正式技能
        return (int(cat_ok), int(cost_ok), int(power_ok),
                -int(sid.startswith("700")), -int(sid.startswith("788")),
                -len(sid), sid)

    return max(cands, key=score)

def _move_from_db(conn, move_id: str, data, pool: list[str] | None = None):
    from .engine.state import MoveDef
    # 官方 skill id 直接命中（合法队伍可以直接携带官方 id，避免重名歧义）
    direct = (getattr(data, "moves", {}) or {}).get(str(move_id))
    if direct is not None:
        return direct
    row = repo.one(conn, "SELECT * FROM moves WHERE id=?", (move_id,))
    if not row:
        return None
    name = row["name_zh"]
    cands = []
    if pool:
        cands = [data.moves[x] for x in pool
                 if x in data.moves and data.moves[x].name_zh == name]
    if not cands:
        cands = [m for m in data.moves.values() if m.name_zh == name]
    if cands:
        return _pick_official_variant(cands, row)
    raw = {}
    if row.get("raw_json"):
        try:
            raw = json.loads(row["raw_json"])
        except json.JSONDecodeError:
            raw = {}
    return MoveDef(
        skill_id=row["id"],
        name_zh=row["name_zh"],
        element=row["element"],
        category=row["category"],
        power_params=[row["power"] or 0],
        energy_cost=row["energy_cost"],
        priority=row["priority"],
        accuracy_bp=10000,
        target_code=None,
        damage_rule=None,
        effects=[],
        plugin_effects=list(raw.get("effects") or []),
    )


def blood_skill_allowed(data, petbase_id: str, bloodline: int, skill_id: str) -> bool:
    """普通 1..18 系血脉只能携带对应系的 blood_skill_*；19..22 不带该池技能。

    LEVEL_SKILL_CONF 的 18 个 blood_skill_COMMON/GRASS/... 字段是「按当前血脉
    可学习」的血脉技能；`PetUtils.GetSkillBloodData(blood_id, LevelSkillConf)`
    每次只返回当前血脉 1..18 对应那一条，`GetHelpPetEquipSkills` 也只自动加入
    这一条；19..22（首领/巨兽/黑魔法/异核）无映射，不会从该池自动装配。
    23/24（污染/奇异）有独立特殊技能规则，暂保持原口径不猜。
    """
    try:
        blood = int(bloodline or 0)
    except (TypeError, ValueError):
        return True
    if blood == 0:
        return True
    bmap = (getattr(data, "pet_blood_skills", {}) or {}).get(str(petbase_id)) or {}
    blood_ids = {str(v) for v in bmap.values() if v}
    sid = str(skill_id)
    if not 1 <= blood <= 18:
        # 19..22 无 blood_skill 映射；23/24 特殊血脉留给专门规则/协议样本。
        if blood > 22:
            return True
        return sid not in blood_ids
    if sid not in blood_ids:
        return True
    return sid == str(bmap.get(str(blood)) or "")


class TeamService:
    def __init__(self, conn: sqlite3.Connection, data=None):
        self.conn = conn
        self._data = data

    def _engine_data(self):
        if self._data is None:
            from .engine.data import EngineData
            self._data = EngineData.load()
        return self._data

    def _player_magic_pool(self, pvp_config=None) -> list[str]:
        """玩家可选魔法；自定义配置 allow_unreleased 时并入 allowed。"""
        data = self._engine_data()
        from .engine import player_magic as pm
        ids = {str(o["skill_id"]) for o in pm.selectable_options(data)}
        if pvp_config is not None:
            ids |= {str(x) for x in (pvp_config.get("magic.allowed") or [])}
        return sorted(x for x in ids if x in data.moves)

    def _validate_magic(self, magic_skill: str | None,
                        members: list[dict] | None = None,
                        pvp_config=None) -> str | None:
        if not magic_skill:
            return None
        data = self._engine_data()
        from .engine import player_magic as pm
        row = pm.option_for(data, magic_skill)
        if not row:
            raise ValidationError(f"unknown player magic: {magic_skill}")
        allowed = (pvp_config.magic_allowed(data, row["skill_id"])
                   if pvp_config is not None else row.get("selectable"))
        if not allowed:
            raise ValidationError(
                f"magic {magic_skill} 不被当前 PVP 配置允许 "
                f"(可选: {', '.join(self._player_magic_pool(pvp_config))})")
        if members is not None and not any(
                self._member_can_use_magic(data, row["skill_id"], m)
                for m in members):
            raise ValidationError(
                f"magic {row['skill_id']} 没有合法目标："
                f"{pm.requirement_text(data, row['skill_id'])}")
        return str(row["skill_id"])

    def _member_can_use_magic(self, data, magic_skill: str, m: dict) -> bool:
        """队伍成员（species/bloodline/elements）是否满足魔法目标限制。"""
        from .engine import player_magic as pm
        mapping = getattr(data, "species_petbase_map", {}) or {}
        pb = str((mapping.get(str(m.get("species_id"))) or {}).get(
            "petbase_id") or m.get("species_id"))
        return pm.rule_ok(data, magic_skill,
                          blood_id=m.get("bloodline_id") or m.get("blood_id"),
                          elements=data.pet_elements.get(pb) or [],
                          species_id=pb)

    def _evolution_chain_map(self) -> dict[str, str]:
        """官方 PET_EVOLUTION_CONF：petbase → 进化链 key（同链只能带 1 只）。

        NRC 的 alternate form 各自有独立 chain 字符串（如蹦蹦种子海神球/彩玉球），
        不能直接用来去重；官方链把 3299/3302/3305 放在同一条。
        """
        cached = getattr(self, "_evo_map", None)
        if cached is None:
            path = ROOT / "data" / "game" / "official" / "evolution.json"
            cached = {}
            if path.exists():
                rows = (json.loads(path.read_text(encoding="utf-8")) or {}).get("rows") or {}
                for rid, row in rows.items():
                    for item in row.get("evolution_chain") or []:
                        pid = item.get("petbase_id")
                        if pid:
                            cached[str(pid)] = str(rid)
            self._evo_map = cached
        return cached

    def _pick_moves(self, species_id: str, rng: random.Random) -> list[str]:
        pool = [r["move_id"] for r in repo.rows(
            self.conn, "SELECT move_id FROM learnsets WHERE species_id=?", (species_id,))]
        if len(pool) < 4:
            raise ValidationError(f"species {species_id} has fewer than 4 learnable moves")
        # Prefer damaging moves so generated teams can actually fight.
        strong = [r["move_id"] for r in repo.rows(self.conn, """
            SELECT l.move_id FROM learnsets l JOIN moves m ON m.id=l.move_id
            WHERE l.species_id=? AND m.power IS NOT NULL AND m.power > 0
        """, (species_id,))]
        chosen: list[str] = []
        for mid in rng.sample(strong, min(len(strong), 2)):
            if mid not in chosen:
                chosen.append(mid)
        rest = [m for m in pool if m not in chosen]
        rng.shuffle(rest)
        for mid in rest:
            if len(chosen) >= 4:
                break
            chosen.append(mid)
        return chosen[:4]

    def generate(self, seed: int, size: int | None = None, name: str | None = None,
                 magic_skill: str | None = None,
                 config_id: str | None = None,
                 mode: str | None = None) -> dict:
        """随机合法队：官方 legal_petbase + PetSkillIndex 技能池 + 合法性格。

        旧实现只按 NRC learnsets 抽，可能抽到非玩家形态（如首领/NPC 形态 8107）
        和官方池外技能，违反“原版可携带”。这里以官方池为准：
        - 精灵：species→PETBASE 映射且 legal_petbase=1；
        - 技能：PetSkillIndex.move_pool_ids，且能在官方 SKILL_CONF 找到；
        - 特性：该形态 PETBASE.pet_feature（默认合法特性）。
        """
        rng = random.Random(seed)
        data = self._engine_data()
        from .pvp import mode_rules as _mode_rules
        _mode_key = str(mode or "").strip()
        if not _mode_key or _mode_key in _DEFAULT_MODE_KEYS:
            # 未指定/默认别名：保持“通用生成”语义（不套具体模式 team_num/限制），
            # 这样测试与调用方仍可生成任意 1..6 人队；真正开战再由 BattleService
            # 落到默认模式校验。
            _mode_obj = None
        else:
            try:
                _mode_obj = _mode_rules.find_mode(data, _mode_key)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            if _mode_obj is None:
                raise ValidationError(f"unknown battle mode: {mode}")
        if size is None:
            # 未显式指定 size 时跟随模式 team_num（3v3/6v6），避免生成一个
            # 走不到开战的队伍（旧 API 默认 6 人，6001 等模式会 400）。
            size = int((_mode_obj or {}).get("team_num") or 6)
        size = int(size)
        if not 1 <= size <= 6:
            raise ValidationError("team size must be 1..6")
        _mode_team = int((_mode_obj or {}).get("team_num") or 0)
        if _mode_team and size != _mode_team:
            _mode_name = (_mode_obj or {}).get("name_zh") or (_mode_obj or {}).get("pvp_mode_id")
            raise ValidationError(
                f"{_mode_name} requires {_mode_team} members, got {size}")
        from .pvp.config import DEFAULT_CONFIG_ID, load_config
        pvp_config = load_config(config_id or DEFAULT_CONFIG_ID)
        chosen_magic = self._validate_magic(magic_skill, pvp_config=pvp_config)
        from .engine import player_magic as pm
        _magic_rule = (pm.option_for(data, chosen_magic) or {}).get("target_rule") or {}
        legal_pb = {pid for pid, row in data.petbase.items()
                    if int(row.get("legal_petbase") or 0) == 1}
        mapping = getattr(data, "species_petbase_map", {}) or {}
        species_rows = {r["id"]: dict(r) for r in repo.rows(
            self.conn, "SELECT id,name_zh,evolution_chain_id FROM species")}
        nrc_move_by_name = {r["name_zh"]: r["id"] for r in repo.rows(
            self.conn, "SELECT id,name_zh FROM moves")}
        candidates = []
        for sid, row in mapping.items():
            pb = str(row.get("petbase_id") or "")
            sp = species_rows.get(sid)
            if not sp or pb not in legal_pb:
                continue
            usable = []
            for mid in dict.fromkeys((data.pet_skill_pools or {}).get(pb) or []):
                mv = data.moves.get(str(mid))
                nrc = nrc_move_by_name.get(mv.name_zh) if mv else None
                if nrc:
                    usable.append((str(mid), nrc, mv))
            if len(usable) >= 4:
                candidates.append((sid, pb, sp, usable))
        if _magic_rule.get("requires_evolution"):
            # 进化之力只能对 1041001 可进化形态使用；自动队直接只从中抽
            candidates = [c for c in candidates if pm.can_evolve(data, c[1])]
        # 模式阵容限制（PVP_CONF.rule_list + rule_num）：rule1 条件精灵池 /
        # rule3 血脉；至少 rule_num 只同时满足，官方客户端达到数量后其余成员
        # 可自由选择（8001 rule_num=1）。
        _rules = _mode_rules.parse(_mode_obj)
        _rand_pool = _mode_rules.random_pet_pool(_mode_obj, data)
        if _rand_pool:
            candidates = [c for c in candidates if str(c[1]) in _rand_pool]
        _bans = _mode_rules.pet_skill_bans(_mode_obj, data)
        if _bans:
            filtered = []
            for cand in candidates:
                _sid, _pb, _sp, _usable = cand
                _bset = _bans.get(str(_pb), set())
                _u2 = [u for u in _usable if str(u[0]) not in _bset]
                if len(_u2) >= 4:
                    filtered.append((_sid, _pb, _sp, _u2))
            candidates = filtered
        if _rules.get("elements"):
            _need_elems = set(_rules["elements"])
            candidates = [
                c for c in candidates
                if _need_elems & set((data.pet_elements or {}).get(str(c[1])) or [])
            ]
        _rule_pool = _rules["pool"]
        _rule_bloodlines = _rules["bloodlines"]
        _rule_required = (int(_rules.get("required") or 0)
                          if (_rule_pool is not None or _rule_bloodlines is not None)
                          else 0)
        _blood_pool = (sorted(_rule_bloodlines) if _rule_bloodlines
                       else list(range(1, 19)))
        # 显式魔法要求某条血脉时（如进化之力 7010070 需要首领 19），先在首位
        # 选候选中预留该血脉，保证之后不会把已装配的普通血脉技能改到非法血脉上。
        _magic_blood_need = [int(x) for x in (_magic_rule.get("bloodlines") or [])]
        if _rule_bloodlines:
            _magic_blood_need = [x for x in _magic_blood_need
                                 if x in _rule_bloodlines]
        rng.shuffle(candidates)
        evo = self._evolution_chain_map()
        chosen: list[tuple] = []
        chains: set[str] = set()

        def _take(cands: list[tuple], limit: int) -> None:
            for cand in cands:
                if len(chosen) >= limit:
                    break
                sid, pb, sp, _ = cand
                chain = evo.get(pb) or sp["evolution_chain_id"] or sid
                if chain in chains:
                    continue
                chains.add(chain)
                chosen.append(cand)

        if _rule_required > 0:
            _need_rule = min(_rule_required, size)
            _matching = [c for c in candidates
                         if _rule_pool is None or str(c[1]) in _rule_pool]
            _take(_matching, _need_rule)
            if len(chosen) < _need_rule:
                raise ValidationError(
                    f"only {len(chosen)} legal evolution chains satisfy mode rule "
                    f"(need {_need_rule})")
        _take(candidates, size)
        if len(chosen) < size:
            raise ValidationError(f"only {len(chosen)} legal evolution chains available")
        members = []
        from .pvp import random_skills as _random_skills
        _random_mode = _random_skills.mode_uses_random_skills(_mode_obj)
        for sid, pb, sp, usable in chosen:
            bloodline = rng.choice(_blood_pool)
            if _magic_blood_need and not members:
                bloodline = _magic_blood_need[0]
            usable = [u for u in usable
                      if blood_skill_allowed(data, pb, bloodline, u[0])]
            # 2001/9001 随机技能；23 污染血脉 4 个随机技能；24 奇异血脉 3 个
            # 自身合法池技能 + 1 个常规状态无法学习的随机技能（设计口径，E3）。
            if _random_mode or int(bloodline or 0) == _random_skills.BLOOD_POLLUTION:
                _allowed = lambda _sid: blood_skill_allowed(data, pb, bloodline, _sid)
                roster = _random_skills.random_skill_roster(
                    data, pb, rng, allowed=_allowed)
                if len(roster) < 4:
                    raise ValidationError(
                        f"{sp['name_zh']}: 官方 PVP 随机技能池不足 4 个"
                        f"（mode={(_mode_obj or {}).get('pvp_mode_id')}，"
                        f"bloodline={bloodline}）")
                picked_moves = roster
            else:
                damaging = [u for u in usable
                            if (u[2].power_params and (u[2].power_params[0] or 0) > 0)]
                picked: list[tuple] = []
                used_nrc: set[str] = set()
                for u in rng.sample(damaging, min(2, len(damaging))):
                    picked.append(u)
                    used_nrc.add(u[1])
                rest = [u for u in usable if u[1] not in used_nrc]
                rng.shuffle(rest)
                for u in rest:
                    if len(picked) >= 4:
                        break
                    if u[1] in used_nrc:
                        continue
                    picked.append(u)
                    used_nrc.add(u[1])
                if int(bloodline or 0) == _random_skills.BLOOD_FANTASTIC:
                    _allowed = lambda _sid: blood_skill_allowed(data, pb, bloodline, _sid)
                    own_three = [u[0] for u in picked[:3]]
                    special = _random_skills.special_fantastic_skill(
                        data, pb, rng, used=own_three, allowed=_allowed)
                    picked_moves = own_three + ([special] if special else [])
                    if len(picked_moves) < 4:
                        # 极端兜底：没有可抽的池外技能时保留自身第 4 个合法技能
                        picked_moves = [u[0] for u in picked[:4]]
                else:
                    picked_moves = [u[1] for u in picked[:4]]
            form = repo.one(self.conn, "SELECT * FROM forms WHERE species_id=? ORDER BY is_default DESC LIMIT 1",
                            (sid,)) or {}
            weight = None
            height = None
            if form.get("weight_min") is not None and form.get("weight_max") is not None:
                weight = round(rng.uniform(form["weight_min"], form["weight_max"]), 3)
            if form.get("height_min") is not None and form.get("height_max") is not None:
                height = round(rng.uniform(form["height_min"], form["height_max"]), 3)
            aptitude = {k: rng.randint(0, 10) for k in STAT_KEYS}
            row = data.petbase.get(pb) or {}
            members.append({
                "species_id": sid, "form_id": form.get("id"),
                "name": row.get("name") or sp["name_zh"],
                "level": 60, "growth_level": 0, "star": 5,
                "talent_rank": rng.choice(["一般般", "还不错", "相当好", "了不起"]),
                "nature": rng.choice(NATURES), "aptitude": aptitude,
                # 面板 talent 是 0-50 的个体值（ATTR_GLOBAL_CONFIG.talent_random_maximum=50）；
                # 只写 talent_rank 字符串会让 panel_from_petbase 拿到 talent=0。
                "talent": {"hp": rng.randint(0, 50), "attack": rng.randint(0, 50),
                           "defense": rng.randint(0, 50),
                           "special_attack": rng.randint(0, 50),
                           "special_defense": rng.randint(0, 50),
                           "speed": rng.randint(0, 50)},
                "bloodline_id": bloodline,
                "ability_id": str(row.get("pet_feature") or "") or None,
                "moves": picked_moves,
                "weight_kg": weight, "height_m": height,
                "source": "generated", "evidence": "E0 legal_petbase+PetSkillIndex",
            })
        team_id = _team_id()
        rules = {"mode": "ranked", "size": size, "seed": seed,
                 "config_id": pvp_config.id}
        magics = [m for m in self._player_magic_pool(pvp_config) if m in data.moves]
        if chosen_magic:
            rules["magic_skill"] = chosen_magic
            # 自动队要能用所选魔法：若队内没有满足血脉限制的目标，
            # 给第一名成员换成对应血脉（进化→首领 19）。官方血脉是玩家自选，
            # 自动队只是生成一个可用组合，不改变手动队。
            need = [int(x) for x in _magic_rule.get("bloodlines") or []]
            if _rules["bloodlines"]:
                # 模式本身限制血脉时，只在允许集合里挑
                need = [x for x in need if x in _rules["bloodlines"]]
            if need and not any(int(m.get("bloodline_id") or 0) in need
                                for m in members):
                members[0]["bloodline_id"] = need[0]
            # 模式血脉限制可能让显式指定的魔法无合法目标（如 10001 只允许
            # 23/24，而进化之力 7010070 需要 19/可进化形态）→ 生成即报错，
            # 避免产出一个开局必 400 的队伍。
            from .engine import player_magic as pm
            def _magic_target_ok(m: dict) -> bool:
                mapped = mapping.get(str(m.get("species_id"))) or {}
                pb = str(mapped.get("petbase_id") or m.get("species_id"))
                return pm.rule_ok(
                    data, chosen_magic,
                    blood_id=int(m.get("bloodline_id") or 0),
                    elements=(data.pet_elements or {}).get(pb) or [],
                    species_id=pb)
            if not any(_magic_target_ok(m) for m in members):
                raise ValidationError(
                    f"magic {chosen_magic} 在当前模式的阵容中没有满足目标限制的精灵"
                    f"（{pm.requirement_text(data, chosen_magic)}）")
        elif magics:
            from .engine import player_magic as pm
            mapping = getattr(data, "species_petbase_map", {}) or {}

            # 过滤掉队内没有合法目标的魔法（如无污染血脉时的噩梦纠缠），
            # 避免自动队随机到永远无法施放的魔法。
            usable = []
            for mid in magics:
                if (pm.option_for(data, mid) or {}).get("target_rule", {}).get("any"):
                    usable.append(mid)
                    continue
                for m in members:
                    pb = str((mapping.get(str(m.get("species_id"))) or {}).get(
                        "petbase_id") or m.get("species_id"))
                    if pm.rule_ok(data, mid, blood_id=m.get("bloodline_id"),
                                  elements=data.pet_elements.get(pb) or [],
                                  species_id=pb):
                        usable.append(mid)
                        break
            rules["magic_skill"] = rng.choice(usable or magics)
        return repo.team_create(self.conn, team_id, name or f"自动队伍 seed={seed}",
                                rules, members)

    def create(self, data: dict) -> dict:
        members = data.get("members") or []
        if not 1 <= len(members) <= 6:
            raise ValidationError("team must contain 1..6 members")
        from .pvp import random_skills as _random_modes
        _create_mode = str(data.get("mode") or "").strip()
        _mode_random_ok = _create_mode in _random_modes.RANDOM_SKILL_MODES
        engine_data = self._engine_data()
        evo = self._evolution_chain_map()
        chains: set[str] = set()
        normalized = []
        for m in members:
            sid = m.get("species_id")
            sp = repo.one(self.conn, "SELECT * FROM species WHERE id=? OR name_zh=?", (sid, sid))
            if not sp:
                raise ValidationError(f"unknown species: {sid}")
            mapped = (getattr(engine_data, "species_petbase_map", {}) or {}).get(
                str(sp["id"])) or {}
            pb_id = str(mapped.get("petbase_id") or sp["id"])
            # 手动建队同样只允许 legal_petbase=1 的普通形态；首领形态
            # （810x/50xx，legal=None）必须通过首领信物在战斗中变身，不能直接选。
            pb_row = (engine_data.petbase or {}).get(pb_id) or {}
            if int(pb_row.get("legal_petbase") or 0) != 1:
                raise ValidationError(
                    f"{sp['name_zh']}: not a legal PVP form (petbase={pb_id})")
            try:
                bloodline = int(m.get("bloodline_id") or m.get("blood_id") or 0)
            except (TypeError, ValueError):
                raise ValidationError(
                    f"{sp['name_zh']}: invalid bloodline {m.get('bloodline_id')}") from None
            chain = evo.get(pb_id) or sp["evolution_chain_id"] or sp["id"]
            if chain in chains:
                raise ValidationError(f"duplicate evolution chain: {chain}")
            chains.add(chain)
            moves = m.get("moves") or []
            if len(moves) != 4:
                raise ValidationError(f"{sp['name_zh']}: exactly 4 moves are required")
            # 合法性口径必须与自动队同源：官方 PetSkillIndex/LEVEL_SKILL_CONF 池
            # （data.pet_skill_pools）。NRC learnsets 只作无官方池时的历史兜底，
            # 否则手动队可带官方池外技能。
            official_pool = {str(x) for x in
                             (getattr(engine_data, "pet_skill_pools", {}) or {}).get(pb_id, [])}
            if official_pool:
                learnable = official_pool
            else:
                learnable = {str(r["move_id"]) for r in repo.rows(
                    self.conn, "SELECT move_id FROM learnsets WHERE species_id=?", (sp["id"],))}
            from .pvp import random_skills as _random_skills
            _random_pool = {str(x) for x in (engine_data.pvp_random_skills or [])}
            # 自动队回传（source=generated）或显式随机模式建队：允许官方随机池技能；
            # 普通手动队仍只认自身 PetSkillIndex 池，23/24 特殊血脉另按设计校验。
            _random_skill_ok = (_mode_random_ok
                                or str(m.get("source") or "") == "generated")
            resolved_ids: list[str] = []
            for mid in moves:
                # 兼容三种输入：
                #   1) 自动队落库的 NRC 技能 id（如 mv0205）→ 按名称+同型选官方变体；
                #   2) 手动/API 直接给官方 skill_id（如 7020780）；
                #   3) 无官方池时回退 NRC learnsets。
                resolved = _move_from_db(
                    self.conn, str(mid), engine_data,
                    pool=sorted(official_pool) if official_pool else None)
                if resolved is None:
                    raise ValidationError(f"{sp['name_zh']} cannot learn {mid} (official pool)")
                rid = str(resolved.skill_id)
                resolved_ids.append(rid)
                _special_ok = (rid in _random_pool and (
                    bloodline in _random_skills.SPECIAL_BLOODLINES
                    or _random_skill_ok))
                if official_pool:
                    if rid not in learnable and not _special_ok:
                        raise ValidationError(
                            f"{sp['name_zh']} cannot learn {mid} (official pool)")
                    if not blood_skill_allowed(engine_data, pb_id, bloodline, rid):
                        raise ValidationError(
                            f"{sp['name_zh']}: 血脉技能 {resolved.skill_id} 与血脉 "
                            f"{bloodline} 不匹配")
                elif str(mid) not in learnable and not _special_ok:
                    raise ValidationError(
                        f"{sp['name_zh']} cannot learn {mid} (official pool)")
            _blood_err = _random_skills.special_bloodline_move_error(
                engine_data, pb_id, bloodline, resolved_ids)
            if _blood_err:
                raise ValidationError(f"{sp['name_zh']}: {_blood_err}")
            form = repo.one(self.conn, "SELECT * FROM forms WHERE species_id=? ORDER BY is_default DESC LIMIT 1",
                            (sp["id"],)) or {}
            nature = m.get("nature")
            if nature and resolve_nature_name(nature) is None:
                raise ValidationError(f"{sp['name_zh']}: unknown nature {nature}")
            if not 1 <= int(m.get("level", 60)) <= 100:
                raise ValidationError(f"{sp['name_zh']}: level must be 1..100")
            if not 0 <= int(m.get("star", 5)) <= 5:
                raise ValidationError(f"{sp['name_zh']}: star must be 0..5")
            if not 0 <= int(m.get("growth_level", 0)) <= 50:
                raise ValidationError(f"{sp['name_zh']}: growth_level must be 0..50")
            aptitude = m.get("aptitude") or {}
            for k, v in aptitude.items():
                if k not in STAT_KEYS or not 0 <= int(v) <= 10:
                    raise ValidationError(f"{sp['name_zh']}: invalid aptitude {k}={v}")
            weight = m.get("weight_kg")
            if weight is None and form.get("weight_min") is not None and form.get("weight_max") is not None:
                weight = round((form["weight_min"] + form["weight_max"]) / 2, 3)
            height = m.get("height_m")
            if height is None and form.get("height_min") is not None and form.get("height_max") is not None:
                height = round((form["height_min"] + form["height_max"]) / 2, 3)
            _member = {**m, "species_id": sp["id"],
                       "form_id": form.get("id") or m.get("form_id"),
                       "name": m.get("name") or sp["name_zh"],
                       "weight_kg": weight, "height_m": height,
                       "source": "user", "evidence": "E3"}
            # 新队伍必须分配新的 instance_id；直接把已有 team_get 成员回传时，
            # 旧 instance_id 会触发 spirit_instances 主键冲突（服务层 roundtrip）。
            _member.pop("instance_id", None)
            normalized.append(_member)
        team_id = _team_id()
        from .pvp.config import DEFAULT_CONFIG_ID, load_config
        pvp_config = load_config(data.get("config_id") or DEFAULT_CONFIG_ID)
        rules = {"mode": data.get("mode", "ranked"), "size": len(normalized),
                 "config_id": pvp_config.id}
        magic = self._validate_magic(data.get("magic_skill"), normalized,
                                     pvp_config=pvp_config)
        if magic:
            rules["magic_skill"] = magic
        return repo.team_create(self.conn, team_id, data.get("name") or "自定义队伍",
                                rules, normalized)

    def list(self) -> list[dict]:
        return repo.teams_list(self.conn)

    def get(self, team_id: str) -> dict:
        t = repo.team_get(self.conn, team_id)
        if not t:
            raise ValidationError(f"unknown team: {team_id}")
        return t

    def delete(self, team_id: str) -> None:
        if not repo.team_delete(self.conn, team_id):
            raise ValidationError(f"unknown team: {team_id}")


class BattleService:
    """把两队接到 BattleEngine 上跑整场；结果/事件持久化。"""

    def __init__(self, conn: sqlite3.Connection, data=None):
        self.conn = conn
        self._data = data

    def _engine_data(self):
        if self._data is None:
            from .engine.data import EngineData
            self._data = EngineData.load()
        return self._data

    def start(self, payload: dict) -> dict:
        team_a_id = payload.get("team_a")
        team_b_id = payload.get("team_b")
        if not team_a_id or not team_b_id:
            raise ValidationError("team_a and team_b are required (team ids)")
        teams = TeamService(self.conn)
        team_a = teams.get(team_a_id)
        team_b = teams.get(team_b_id)
        try:
            seed = int(payload.get("seed", 0))
        except (TypeError, ValueError):
            raise ValidationError("seed must be an integer") from None
        from .pvp.config import DEFAULT_CONFIG_ID, load_config
        config_id = str(payload.get("config_id") or DEFAULT_CONFIG_ID)
        try:
            pvp_config = load_config(config_id)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        data = self._engine_data()

        mode = self._resolve_mode(payload.get("mode") or "pvp_ranked")
        team_num = int(mode.get("team_num") or 0)
        if team_num:
            for label, team in (("team_a", team_a), ("team_b", team_b)):
                if len(team["members"]) != team_num:
                    raise ValidationError(
                        f"{mode.get('name_zh') or mode.get('pvp_mode_id')} requires "
                        f"{team_num} members, {label} has {len(team['members'])}")
        # 模式阵容限制（PVP_CONF.rule_list + rule_num）：按单队校验，不能把
        # 双方合并计数（否则 8001 required=1 可被另一队多出的御三家抵消）。
        from .pvp import mode_rules as _mode_rules
        for label, team in (("team_a", team_a), ("team_b", team_b)):
            _viol = _mode_rules.validate(
                mode, list(team["members"]),
                getattr(data, "species_petbase_map", {}) or {},
                pet_elements=getattr(data, "pet_elements", {}) or {},
                data=data)
            if _viol:
                raise ValidationError(_viol)
        # 同一条进化链只能上 1 只（TeamService.create 已限制；旧库/外部导入兜底）。
        _evo = teams._evolution_chain_map()
        _mapping = getattr(data, "species_petbase_map", {}) or {}
        for label, team in (("team_a", team_a), ("team_b", team_b)):
            _chains: set[str] = set()
            for m in team["members"]:
                sid = str(m.get("species_id") or "")
                pb = str((_mapping.get(sid) or {}).get("petbase_id") or sid)
                chain = _evo.get(pb) or m.get("evolution_chain_id") or sid
                if chain in _chains:
                    raise ValidationError(
                        f"{label}: duplicate evolution chain: {chain}")
                _chains.add(chain)
        available_hp = (mode.get("battle") or {}).get("player_available_hp") or 4
        # 回合上限由引擎按 mode_id 读官方 BATTLE_CONF.max_round（turn.BattleEngine），
        # 这里不再重复计算。

        # PVP 配置入口约束：team.level/star/growth_level 支持 int 或 [min,max]
        for label, team in (("team_a", team_a), ("team_b", team_b)):
            for m in team["members"]:
                if not pvp_config.team_ok("level", int(m.get("level", 60))):
                    raise ValidationError(
                        f"{label}: PVP 配置 {pvp_config.id} 等级要求不满足，"
                        f"{m.get('name') or m.get('species_id')} 是 {m.get('level')} 级")
                if not pvp_config.team_ok("star", int(m.get("star", 5))):
                    raise ValidationError(
                        f"{label}: PVP 配置 {pvp_config.id} 星级要求不满足，"
                        f"{m.get('name') or m.get('species_id')} 是 {m.get('star')} 星")
                if not pvp_config.team_ok("growth_level", int(m.get("growth_level", 0))):
                    raise ValidationError(
                        f"{label}: PVP 配置 {pvp_config.id} 成长等级要求不满足")

        battle_id = "b-" + uuid.uuid4().hex[:10]
        battle = BattleState(battle_id=battle_id, mode_id=mode.get("pvp_mode_id") or "pvp_ranked",
                             seed=seed, config_id=pvp_config.id)
        sides = {}
        for side_key, team in (("player", team_a), ("opponent", team_b)):
            combatants = [self._combatant_from_member(m, data, side_key=side_key, index=i)
                          for i, m in enumerate(team["members"])]
            side = SideState(side_key, team.get("name") or side_key,
                             combatants, 0, available_hp)
            try:
                rules = json.loads(team.get("rules_json") or "{}")
            except (TypeError, json.JSONDecodeError):
                rules = {}
            if rules.get("magic_skill"):
                from .engine import player_magic as pm
                mid = str(rules["magic_skill"])
                if not pvp_config.magic_allowed(data, mid):
                    raise ValidationError(
                        f"team {team.get('name') or side_key}: magic {mid} 不被"
                        f"PVP 配置 {pvp_config.id} 允许"
                        f"（BAG_ITEM_CONF.is_release / magic.allowed）")
                if not any(pm.target_ok(data, mid, c) for c in combatants):
                    raise ValidationError(
                        f"team {team.get('name') or side_key}: magic {mid} "
                        f"在队伍中没有满足目标限制的精灵"
                        f"（{pm.requirement_text(data, mid)}）")
                side.magic_skill = mid
                uses = pm.uses_of(data, mid)
                if mid == "7010020":
                    uses = int(pvp_config.get("magic.wish_uses", uses))
                side.magic_uses = uses
                side.magic_cooldown = 0
            sides[side_key] = side
        # 排位赛 pet×skill 禁用校验（PVP_RANK_SKILL_BAN_CONF；模式 5001 开启）
        _bans = _mode_rules.pet_skill_bans(mode, data)
        if _bans:
            for side_key, side in sides.items():
                for c in side.team:
                    bset = _bans.get(str(c.species_id))
                    if not bset:
                        continue
                    for ms in c.move_slots:
                        if ms.move.skill_id in bset:
                            raise ValidationError(
                                f"排位赛禁用技能：{c.name}（{c.species_id}）不能携带 "
                                f"{ms.move.name_zh}（{ms.move.skill_id}）")
        # 排位 5001 奇异技能限制（PVP_CONF.pvp_rank_is_open_limit_fantastic=1）：
        # 23/24 血脉精灵若装备了自身血脉技能（客户端 PNSS_PET_BLOOD），禁止匹配。
        if _mode_rules.rank_blocks_fantastic_skill(mode):
            for side in sides.values():
                for c in side.team:
                    _hits = _mode_rules.fantastic_skill_ids(
                        c.blood_id, str(c.species_id),
                        [ms.move.skill_id for ms in c.move_slots], data)
                    if not _hits:
                        continue
                    _hit = next(ms.move for ms in c.move_slots
                                if ms.move.skill_id in _hits)
                    raise ValidationError(
                        "队伍中有精灵携带奇异技能，将无法进行匹配："
                        f"{c.name}（{c.species_id}）携带 "
                        f"{_hit.name_zh}（{_hit.skill_id}）")
        # 普通 1..18 血脉的血脉技能合法性必须在开战入口兜底，防止旧库/外部导入
        # 绕过 TeamService.create/generate 的过滤。
        from .pvp import random_skills as _random_skills_bs
        for side in sides.values():
            for c in side.team:
                _move_ids = [ms.move.skill_id for ms in c.move_slots]
                for ms in c.move_slots:
                    if blood_skill_allowed(data, str(c.species_id),
                                           int(c.blood_id or 0),
                                           ms.move.skill_id):
                        continue
                    raise ValidationError(
                        f"血脉技能不匹配：{c.name}（{c.species_id}）血脉 "
                        f"{c.blood_id or 0} 不能携带 {ms.move.name_zh}"
                        f"（{ms.move.skill_id}）")
                _blood_err = _random_skills_bs.special_bloodline_move_error(
                    data, str(c.species_id), int(c.blood_id or 0), _move_ids)
                if _blood_err:
                    raise ValidationError(
                        f"{c.name}（{c.species_id}）: {_blood_err}")
        battle.sides = sides
        battle.field = FieldState()

        from . import repositories as _repo  # 局部避免循环
        _repo.battle_create(self.conn, battle_id, battle.mode_id, seed,
                            team_a_id, team_b_id)

        agent_p = payload.get("agent_player", "random")
        agent_o = payload.get("agent_opponent", "random")
        ap = self._make_agent(agent_p, "player", seed)
        ao = self._make_agent(agent_o, "opponent", seed + 1)

        from .engine.runner import run_battle
        result = run_battle(battle, data, seed, agent_player=ap, agent_opponent=ao,
                            pvp_config=pvp_config)

        _repo.battle_save_events(self.conn, battle_id, result.events)
        summary = {
            "battle_id": battle_id,
            "mode": battle.mode_id,
            "config_id": pvp_config.id,
            "seed": seed,
            "winner": result.winner,
            "turns": result.turns,
            "steps": result.steps,
            "state_hash": result.state_hash,
            "events_count": len(result.events),
            "team_a": team_a_id,
            "team_b": team_b_id,
        }
        _repo.battle_finish(self.conn, battle_id, result.winner, result.turns,
                            json.dumps(summary, ensure_ascii=False))
        return summary

    def get(self, battle_id: str) -> dict:
        from . import repositories as _repo
        b = _repo.battle_get(self.conn, battle_id)
        if not b:
            raise ValidationError(f"unknown battle: {battle_id}")
        return b

    def events(self, battle_id: str) -> list[dict]:
        from . import repositories as _repo
        return _repo.battle_events_get(self.conn, battle_id)

    def list(self, limit: int = 100) -> list[dict]:
        from . import repositories as _repo
        return _repo.battle_list(self.conn, limit)

    # ---- helpers ----
    # 缺省模式别名：API/CLI 不传 mode 或传 ranked/pvp_ranked 时走默认模式（闪耀大赛）
    DEFAULT_MODE_KEYS = _DEFAULT_MODE_KEYS

    def _resolve_mode(self, mode_key: str) -> dict:
        """按 pvp_mode_id / name_zh 取模式；缺省别名走默认模式，拼错直接报错。

        模式决定队伍人数、生命格与回合上限；静默回退会让拼错的 mode 换一套规则开打。
        """
        data = self._engine_data()
        key = str(mode_key or "").strip()
        if not key or key in self.DEFAULT_MODE_KEYS:
            return data.default_mode()
        from .pvp import mode_rules
        try:
            mode = mode_rules.find_mode(data, key)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        if mode is not None:
            return mode
        raise ValidationError(f"unknown battle mode: {mode_key}")

    # PVP 平衡口径（协议 Enter 36 个面板值均为 HP effort=100、其余=50）
    PVP_EFFORT = {"hp": 100, "attack": 50, "defense": 50,
                  "special_attack": 50, "special_defense": 50, "speed": 50}

    def _combatant_from_member(self, m: dict, data, *, side_key: str = "team",
                               index: int = 0) -> CombatantState:
        from .engine.panel import panel_from_petbase
        from .engine.state import MoveSlot, StatBlock
        sp = repo.species_get(self.conn, m["species_id"])
        # **键空间对齐（P0）**：species 表 id 是 NRC 的 `NO.037`，PETBASE 键是官方
        # `3316`。不映射的话特性/本系强化/逐精灵字段全部 miss（特性链整体失效）。
        mapped = (getattr(data, "species_petbase_map", {}) or {}).get(str(sp["id"])) or {}
        pb_id = str(mapped.get("petbase_id") or sp["id"])
        pb = data.petbase.get(pb_id) or {}
        level = int(m.get("level", 60))
        # 面板优先级：协议 Enter 的 attribute_info 原值 > PETBASE 种族值公式 > NRC 旧值。
        # 公式由 ATTR_GLOBAL_CONFIG 常量 + 36 个真机面板反推（engine/panel.py）；
        # 协议样本的 effort 固定 HP=100/其余=50，talent 为个体值（可缺省 0）。
        override = m.get("panel") or {}
        if override:
            base = StatBlock(
                hp=int(override.get("hp") or 1),
                atk=int(override.get("attack") or override.get("atk") or 1),
                defense=int(override.get("defense") or 1),
                spatk=int(override.get("special_attack") or override.get("spatk") or 1),
                spdef=int(override.get("special_defense") or override.get("spdef") or 1),
                speed=int(override.get("speed") or 1),
            )
        elif any(int(pb.get(k) or 0) > 0 for k in
                 ("hp_max_race", "phy_attack_race", "phy_defence_race",
                  "spe_attack_race", "spe_defence_race", "speed_race")):
            talent = m.get("talent") if isinstance(m.get("talent"), dict) else {}
            effort = m.get("effort") if isinstance(m.get("effort"), dict) else {}
            if not effort:
                effort = self.PVP_EFFORT
            panel = panel_from_petbase(pb, level=level, talent=talent, effort=effort)
            base = StatBlock(hp=panel["hp"], atk=panel["attack"],
                             defense=panel["defense"], spatk=panel["special_attack"],
                             spdef=panel["special_defense"], speed=panel["speed"])
        else:
            base = StatBlock(
                hp=sp["base_hp"], atk=sp["base_atk"], defense=sp["base_defense"],
                spatk=sp["base_spatk"], spdef=sp["base_spdef"], speed=sp["base_speed"],
            )
        # 性格作用于「最终面板」（正向 +20%、负向 -10%，NATURE_CONF E0）。引擎的
        # base_stats 就是当前面板口径，因此在构造时乘一次；之后 stages 仍按乘区叠加。
        nature = resolve_nature_name(m.get("nature"))
        # 协议 panel.base_value 已包含性格结果；有覆盖时不能再乘一次
        if nature and not override:
            try:
                panel = apply_nature(base.as_dict(), nature, pvp=True,
                                     star=int(m.get("star", 5)))
                base = StatBlock(**{k: int(round(v)) for k, v in panel.items()})
            except ValueError:
                pass
        # 官方 PetSkillIndex 是该形态的合法技能池。NRC 技能名有 407 个与官方
        # 重名（如「防御」7000320/7020780，能耗不同），只按名字取全局首条会
        # 拿到错误变体；有池时必须在池内按 NRC 元数据选同型。
        pool = list((getattr(data, "pet_skill_pools", {}) or {}).get(pb_id) or [])
        slots = []
        for i, mid in enumerate(m.get("moves") or []):
            move = _move_from_db(self.conn, mid, data, pool=pool)
            if move is not None:
                slots.append(MoveSlot(move, i))
        feature_id = (m.get("ability_id") or sp.get("ability_id")
                      or mapped.get("feature_id")
                      or (str(pb.get("pet_feature")) if pb.get("pet_feature") else None))
        # 形态系别优先官方 pet_elements（中文系别）；回退 NRC elements
        elems = list((getattr(data, "pet_elements", {}) or {}).get(pb_id) or [])
        if not elems:
            elems = list(sp.get("elements") or [])
        max_energy = int(m.get("max_energy") or pb.get("max_energy") or 10)
        consume_role_hp = int(pb.get("consume_role_hp") or 1)
        return CombatantState(
            # 稳定实例键：不要用 id(m)（内存地址）——同一队伍重新读库会得到新
            # dict，state_hash 因此跨请求不稳定，同 seed 不可复现。
            instance_id=(m.get("instance_id")
                         or f"{side_key}:{index}:{m['species_id']}"),
            species_id=pb_id,
            name=m.get("name") or sp["name_zh"],
            level=int(m.get("level", 60)),
            elements=elems,
            base_stats=base,
            weight_kg=m.get("weight_kg"),
            height_m=m.get("height_m"),
            ability_id=feature_id,
            nature=nature,
            blood_id=(int(m.get("blood_id") or m.get("bloodline_id") or 0) or None),
            magic_skill=m.get("magic_skill"),
            magic_uses=int(m.get("magic_uses") or (1 if m.get("magic_skill") else 0)),
            hp=base.hp,
            max_hp=base.hp,
            energy=max_energy,
            max_energy=max_energy,
            consume_role_hp=consume_role_hp,
            move_slots=slots,
        )

    def _make_agent(self, name: str, side_id: str, seed: int):
        if name == "rule":
            from .agents.rule_agent import RuleAgent
            return RuleAgent(side_id, seed=seed,
                             weights_path=ROOT / "configs" / "rules.yaml")
        from .agents.random_agent import RandomAgent
        return RandomAgent(side_id, seed=seed)
