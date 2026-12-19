"""Engine data loading: official BinData canonical + game rules YAML."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

import yaml

from ..config import ROOT


@dataclass(frozen=True)
class MoveDef:
    skill_id: str
    name_zh: str
    element: str | None                # 中文系别
    category: str | None               # physical / magic / status / defense
    power_params: list[int]
    energy_cost: int
    priority: int                      # 已折算：5->0, 6->+1, 4->-1
    accuracy_bp: int
    target_code: int | None
    damage_rule: int | None
    effects: list[dict[str, Any]]      # 官方 effect 引用（effect/buff/unknown）
    plugin_effects: list[dict[str, Any]] = field(default_factory=list)  # 我们的插件原语
    counter_attack: bool = False
    counter_defense: bool = False
    counter_status: bool = False
    skill_type: int | None = None             # 官方 Skill_Type: 1攻击/2变化/3守护
    counter_types: list[str] = field(default_factory=list)  # 官方应对类型 attack/status/defense
    counter_variant: str | None = None        # 应对！变体 skill_id（基础技能侧）
    is_counter_variant: bool = False          # 本行是应对！变体
    counter_base: str | None = None           # 变体 → 基础技能 id
    desc: str | None = None                   # 官方描述原文（层数解析/审计用）
    energy_rule: int | None = None            # SKILL_CONF.energy_rule（动态能耗族）
    energy_cost_rule: list[int] = field(default_factory=list)  # 官方 energy_cost 全数组

    def is_attack(self) -> bool:
        return self.category in ("physical", "magic")

    def is_defense(self) -> bool:
        return self.category == "defense"

    def is_status(self) -> bool:
        return self.category == "status"

    def base_power(self) -> int:
        return self.power_params[0] if self.power_params else 0


@dataclass
class TypeChart:
    zh2en: dict[str, str]
    # defender_zh -> attacker_zh -> 2.0（克制）/ 0.5（抵抗）
    single: dict[str, dict[str, float]]
    # 官方 BATTLE_GLOBAL_CONFIG 倍率常量（E0）
    multipliers: dict[str, float] = field(default_factory=dict)

    def multiplier(self, attacker_zh: str | None, defender_zh: list[str],
                   *, ignore_resistance: bool = False,
                   restraint_delta: int = 0) -> float:
        """官方多系叠加：按克制/抵抗“数量”取倍率常量，不是逐项相乘。

        BATTLE_GLOBAL_CONFIG（E0）：
          double_restraint 2.0 / triple_restraint 3.0
          restrained 0.5 / double_restrained 0.75 / triple_restrained 0.99
        纯克制、纯抵抗分别取对应档；混合（同时有克制和抵抗）官方无显式常量，
        取 克制档 × 抵抗档（如 1 克 1 抗 = 2.0×0.5 = 1.0）。
        """
        if not attacker_zh:
            return 1.0
        defs = [d for d in defender_zh if d]
        if not defs and not restraint_delta:
            return 1.0
        ups = sum(1 for d in defs
                  if self.single.get(d, {}).get(attacker_zh, 1.0) > 1.0)
        downs = sum(1 for d in defs
                    if self.single.get(d, {}).get(attacker_zh, 1.0) < 1.0)
        if ignore_resistance:
            # order 8：无视敌方系别抵抗，但保留克制档
            downs = 0
        # order 98 完全偏振：额外系别档位（-1 增加抵抗档，+1 增加克制档）
        if restraint_delta:
            if restraint_delta > 0:
                ups += int(restraint_delta)
            else:
                downs += -int(restraint_delta)
        m = self.multipliers or {}
        up = {0: 1.0, 1: m.get("double_restraint", 2.0),
              2: m.get("triple_restraint", 3.0)}.get(ups, m.get("triple_restraint", 3.0))
        down = {0: 1.0, 1: m.get("restrained", 0.5),
                2: m.get("double_restrained", 0.75)}.get(
                    downs, m.get("triple_restrained", 0.99))
        return up * down


@dataclass
class EngineData:
    moves: dict[str, MoveDef]                 # skill_id -> MoveDef
    moves_by_name: dict[str, MoveDef]
    type_chart: TypeChart
    statuses: dict[str, dict[str, Any]]
    marks: dict[str, dict[str, Any]]
    weathers: dict[str, dict[str, Any]]
    battle_modes: list[dict[str, Any]]
    global_config: dict[str, Any]
    growth: list[dict[str, Any]]
    stat_constants: dict[str, Any]
    pvp_rules: dict[str, Any]
    battle_rules: dict[str, Any]
    battle_rule_conf: dict[str, Any]            # 官方 BATTLE_RULE_CONF（order25 首领规则）
    effects: dict[str, dict[str, Any]]
    buffs: dict[str, dict[str, Any]]
    buff_bases: dict[str, dict[str, Any]]
    features: dict[str, MoveDef]                # feature_id -> MoveDef（官方被动行）
    petbase: dict[str, dict[str, Any]]          # petbase_id -> PETBASE_CONF 行
    pets_by_feature: dict[str, list[str]]       # feature_id -> 引用它的 petbase_id 列表
    element_zh2code: dict[str, int]             # 官方 SkillDamType：系别名 -> 代码
    feature_impl: dict[str, dict[str, Any]]     # feature_id -> 描述锚定实现（E0 文本）
    stat_attrs: dict[str, dict[str, Any]]       # 官方属性码 → 引擎 stat + 方向（等级 buff 用）
    attribute_names: dict[str, str]             # 官方属性码 → 权威中文名（icon 列）
    star_fall: dict[str, Any]                   # 星陨印记系统（官方 desc 锚定）
    mark_layer: dict[str, Any]                  # 通用印记层（marks.yaml 官方印记表）
    pet_elements: dict[str, list[str]]          # 形态系别（官方 main/sub_type E0）
    pet_skill_pools: dict[str, list[str]]       # 精灵可学技能池（PetSkillIndex E0；order 155 用）
    pet_blood_skills: dict[str, dict[str, str]] # petbase → {血脉id 1..18: 血脉技能id}
    species_petbase_map: dict[str, dict[str, Any]]  # NRC species id → 官方 PETBASE id / 特性 id
    feature_modifiers: dict[str, Any]           # 常驻监听特性修饰层（desc 锚定 E0）
    damage_reduction: dict[str, Any]            # 减伤乘区表（desc 数值 E0/E3）
    switch_lock: dict[str, Any]                 # 换人封锁状态表（禁足/禁止更换，E0 desc）
    charge: dict[str, Any]                      # 蓄力状态机锚定表（desc_id=1007，E0 desc）
    interrupt: dict[str, Any]                   # 打断锚定表（desc_id=1011，E0 desc）
    leave: dict[str, Any]                       # 脱离/离场 hook 锚定表（1003/3009，E0 desc）
    attr_constants: dict[str, Any]              # ATTR_GLOBAL_CONFIG 公式常量（E0 解包）
    weather_codes: dict[str, Any]               # 天气 effect 码表（1028/1092 族，desc E0）
    choices: dict[str, Any]                     # 选择分支表（3019 fork_road，E0/E2）
    buff_family_schemas: dict[str, Any]         # Buff 族声明式 schema（加族不改代码）
    fatal_save: dict[str, Any]                    # order 38 保命次数（desc 锚定）
    pvp_battle_conf: dict[str, Any]             # 官方 PVP 战斗配置（BATTLE_CONF，E0）
    blood_lines: dict[str, Any]                 # 血脉定义（PET_BLOOD_CONF，E0）
    player_magics: dict[str, Any]               # 玩家魔法（PLAYER_MAGIC_CONF，含 selectable/target_rule）
    pvp_random_skills: list[str]                # 官方 PVP 随机技能池（order56 噩梦纠缠）
    pvp_random_skill_pools: dict[str, list[str]]  # 官方 61 组随机技能池（id → skills）
    pvp_random_skill_library: dict[str, list[str]]  # battle_type → 4 条库行 id
    pvp_skill_bans: dict[str, Any]              # 排位赛 pet×skill 禁用组（PVP_RANK_SKILL_BAN_CONF）
    pvp_random_pets: dict[str, Any]             # 命运对决随机精灵池（PVP_RANDOM_PET_LIBRARY_CONF）
    gearshift: dict[str, Any]                   # 传动表（order 115，desc 数值 E0）
    qiaobian: dict[str, Any]                    # 巧变池表（order 146，desc 池定义 E0）

    @classmethod
    def load(cls, data_dir: Path | None = None) -> "EngineData":
        """返回 EngineData 快照；官方表内容变化时按文件签名自动重建缓存。

        每次新建完整引擎数据需 ~130ms（62 个 JSON/YAML 解析+MoveDef 构建）；
        Web 每请求都会调用 load，这里缓存只读快照，并返回顶层容器浅拷贝
        （保证测试塞临时 petbase/move/status 不污染缓存，见 _clone_engine_data）。
        """
        data_dir = data_dir or (ROOT / "data" / "game")
        sig = _snapshot_signature(data_dir)
        with _SNAPSHOT_LOCK:
            cached = _SNAPSHOT_CACHE.get(sig)
            if cached is not None:
                return _clone_engine_data(cached)
            built = cls._build_snapshot(data_dir)
            _SNAPSHOT_CACHE.clear()
            _SNAPSHOT_CACHE[sig] = built
            return _clone_engine_data(built)

    @classmethod
    def _build_snapshot(cls, data_dir: Path | None = None) -> "EngineData":
        data_dir = data_dir or (ROOT / "data" / "game")
        official = data_dir / "official"

        moves_raw = json_load(official / "skills.json")["skills"]
        # 技能元数据（Skill_Type/应对配对）→ 反查表：基础技能 → 应对变体
        skill_meta = json_load(official / "skill_meta.json").get("skills", {})
        counter_variants: dict[str, str] = {}
        for sid, m in skill_meta.items():
            if m.get("is_counter_variant") and m.get("base_id"):
                counter_variants[m["base_id"]] = sid
        moves: dict[str, MoveDef] = {}
        moves_by_name: dict[str, MoveDef] = {}
        for s in moves_raw:
            m = _mk_move(s["skill_id"], s, skill_meta.get(s["skill_id"]),
                         counter_variants)
            moves[m.skill_id] = m
            moves_by_name.setdefault(m.name_zh, m)

        # 官方特性（SKILL_CONF 被动行，energy_cost=0）——解释器与主动技能共用
        features: dict[str, MoveDef] = {}
        for f in json_load(official / "features.json")["features"]:
            features[f["feature_id"]] = _mk_move(f["feature_id"], f,
                                                 skill_meta.get(f["feature_id"]),
                                                 counter_variants)

        # 种族值 + 特性引用（PETBASE_CONF 全量形态）
        petbase_raw = json_load(official / "petbase.json")["rows"]
        petbase = {str(k): v for k, v in petbase_raw.items()}
        pets_by_feature: dict[str, list[str]] = {}
        for pid, row in petbase.items():
            for key in ("pet_feature", "pet_chaos_feature", "pet_glass_feature"):
                fid = row.get(key)
                if fid:
                    pets_by_feature.setdefault(str(fid), []).append(pid)

        # 官方 SkillDamType 系别码（E0）：触发条件 param 用代码，技能用中文名
        codes_raw = (yaml_load(official / "element_codes.yaml") or {}).get("codes", {})
        element_zh2code = {v["zh"]: int(k) for k, v in codes_raw.items()
                           if isinstance(v, dict) and v.get("zh")}

        # 特性描述锚定实现（E0 文本数值，触发结构 E2）
        impl_raw = (yaml_load(official / "feature_impl.yaml") or {}).get("impls", {})
        feature_impl = {str(k): v for k, v in impl_raw.items()}

        # 官方属性码表（icon 列为权威名；等级 buff 换算用 stat_attrs）
        attr_doc = yaml_load(official / "attribute_codes.yaml") or {}
        stat_attrs = {str(k): v for k, v in (attr_doc.get("stat_attrs") or {}).items()}
        attribute_names = {str(k): (v.get("zh") or "") for k, v in (attr_doc.get("attributes") or {}).items()}

        # 星陨印记系统（官方描述锚定；触发伤害数值服务端公式标 E4）
        star_fall = yaml_load(official / "star_fall.yaml") or {}

        # 通用印记层（official/marks.yaml，区别于 data_dir 旧 marks.yaml）
        # 取 marks 子键（文档含 schema_version/evidence 元数据；不取子键会让
        # 所有印记配置变成死配置——曾因平表读取导致印记效果全部未生效）
        _mk_doc = yaml_load(official / "marks.yaml") or {}
        mark_layer = _mk_doc.get("marks") or {}

        # 形态系别（aoe Pets.json main/sub_type，E0）
        pe_path = official / "pet_elements.json"
        pet_elements = json_load(pe_path).get("elements", {}) if pe_path.exists() else {}
        # NRC species → 官方 PETBASE/特性映射（生产 services 用它对齐键空间）
        spm_path = official / "species_petbase_map.json"
        species_petbase_map: dict[str, dict[str, Any]] = {}
        if spm_path.exists():
            species_petbase_map = json_load(spm_path).get("mapping", {}) or {}
        # 技能池产物：官方 LEVEL_SKILL_CONF（E0）+ 技能石补充（E2）。
        # 引擎运行时不直接读 data/raw/aoe/。
        psp_path = official / "pet_skill_pools.json"
        pet_skill_pools: dict[str, list[str]] = {}
        pet_blood_skills: dict[str, dict[str, str]] = {}
        if psp_path.exists():
            _psp = json_load(psp_path)
            pet_skill_pools = _psp.get("pools") or {}
            pet_blood_skills = _psp.get("blood_skills") or {}

        # 常驻监听特性修饰层
        feature_modifiers = yaml_load(official / "feature_modifiers.yaml") or {}

        # 减伤乘区表
        damage_reduction = yaml_load(official / "damage_reduction.yaml") or {}

        # 换人封锁状态表（禁足/禁止更换）
        switch_lock = yaml_load(official / "switch_lock.yaml") or {}

        # 蓄力状态机锚定表（desc_id=1007）
        charge = yaml_load(official / "charge.yaml") or {}

        # 打断 / 脱离与离场 hook
        interrupt = yaml_load(official / "interrupt.yaml") or {}
        leave = yaml_load(official / "leave.yaml") or {}

        # 属性/伤害公式常量（ATTR_GLOBAL_CONFIG，E0）
        ac_path = official / "attr_constants.json"
        attr_constants = json_load(ac_path).get("constants", {}) if ac_path.exists() else {}

        # 天气 effect 码表（desc 锚定）
        weather_codes = yaml_load(official / "weather_codes.yaml") or {}

        # 选择分支表（desc_id=3019 / cast_moment=24）
        _ch_doc = yaml_load(official / "choices.yaml") or {}
        choices = _ch_doc.get("choices") or {}

        # Buff 族声明式 schema（元数据驱动执行器）
        _bf = yaml_load(official / "buff_family_schemas.yaml") or {}
        buff_family_schemas = _bf.get("families") or {}

        # 致命伤害保命族（order 38）：次数来自官方 desc（参数位无法自证）
        _fs = yaml_load(official / "fatal_save.yaml") or {}
        fatal_save = _fs.get("fatal_save") or {}

        # 官方 PVP 战斗配置（BATTLE_CONF 340005 等）
        _pbc_path = official / "pvp_battle_conf.json"
        pvp_battle_conf = json_load(_pbc_path) if _pbc_path.exists() else {}

        # 传动 / 巧变（order 115 / 146，desc 抽取）
        gearshift = (yaml_load(official / "gearshift.yaml") or {}).get("skills") or {}
        qiaobian = (yaml_load(official / "qiaobian.yaml") or {}).get("skills") or {}

        # 血脉（PET_BLOOD_CONF）；玩家魔法以 player_magics.json 为准
        # （PLAYER_MAGIC_CONF + selectable/target_rule，E0），旧 blood_and_magic 兜底。
        _bm_path = official / "blood_and_magic.json"
        _bm = json_load(_bm_path) if _bm_path.exists() else {}
        blood_lines = _bm.get("blood_lines") or {}
        _pm_path = official / "player_magics.json"
        player_magics = (json_load(_pm_path).get("player_magics") or {}
                         if _pm_path.exists() else _bm.get("player_magics") or {})
        _prs_path = official / "pvp_random_skills.json"
        _prs_doc = json_load(_prs_path) if _prs_path.exists() else {}
        pvp_random_skills = (_prs_doc.get("skills") or [])
        pvp_random_skill_pools = {
            str(k): [str(x) for x in (v or []) if str(x) in moves]
            for k, v in (_prs_doc.get("pools") or {}).items()
        }
        pvp_random_skill_library = {
            str(k): [str(x) for x in (v or [])]
            for k, v in (_prs_doc.get("library") or {}).items()
        }
        _psb_path = official / "pvp_skill_bans.json"
        pvp_skill_bans = (json_load(_psb_path).get("bans") or {}
                          if _psb_path.exists() else {})
        _prp_path = official / "pvp_random_pets.json"
        pvp_random_pets = (json_load(_prp_path).get("pets") or {}
                           if _prp_path.exists() else {})

        # 系别/克制：官方数据包派生（types.json，E2）+ BATTLE_GLOBAL_CONFIG 倍率（E0）
        chart_doc = json_load(official / "type_chart.json")
        elements = chart_doc.get("elements") or []
        zh2en = {e["zh"]: str(e["en"]).lower() for e in elements if e.get("zh")}
        type_chart = TypeChart(
            zh2en=zh2en,
            single=chart_doc.get("single") or {},
            multipliers=chart_doc.get("multipliers") or {},
        )

        statuses = (yaml_load(data_dir / "statuses.yaml") or {}).get("statuses", {})
        marks = (yaml_load(data_dir / "marks.yaml") or {}).get("marks", {})
        weathers = (yaml_load(data_dir / "weathers.yaml") or {}).get("weathers", {})

        battle_modes = json_load(official / "battle_modes.json").get("modes", [])
        global_config = json_load(official / "global_config.json").get("all", {})
        growth = json_load(official / "growth.json").get("levels", [])
        stat_constants = json_load(official / "stat_constants.json").get("constants", {})

        eff_raw = json_load(official / "effects.json").get("effects", {})
        effects = {str(k): v for k, v in eff_raw.items()} if isinstance(eff_raw, dict) else {}
        buf_raw = json_load(official / "buffs.json").get("buffs", {})
        buffs = {str(k): v for k, v in buf_raw.items()} if isinstance(buf_raw, dict) else {}
        bb_raw = json_load(official / "buff_bases.json").get("buff_bases", {})
        buff_bases = {str(k): v for k, v in bb_raw.items()} if isinstance(bb_raw, dict) else {}
        # 预解析 buff → base 行（多 base buff 的参数合并需要；buffs.apply_buff 直接读）
        for _b in buffs.values():
            _b["_bases"] = [buff_bases[str(x)] for x in (_b.get("buff_base_ids") or [])
                            if str(x) in buff_bases]

        # 层数：SKILL_CONF 没有「层数」字段（引燃 10 层 / 烈焰风暴 6 层同用 20070020），
        # 官方唯一来源是 desc 文本「获得N层X」（E0 文本）。只认「获得」动词，避免把
        # 「每有1层」（条件）和「驱散1层」（移除）误当施加层数。
        _apply_desc_layer_counts(list(moves.values()) + list(features.values()), buffs)

        pvp_rules = yaml_load(ROOT / "configs" / "pvp_rules.yaml")
        battle_rules = yaml_load(ROOT / "configs" / "battle_rules.yaml")
        br_path = official / "battle_rules_official.json"
        battle_rule_conf = (json_load(br_path).get("rules") or {}) if br_path.exists() else {}

        return cls(
            moves=moves,
            moves_by_name=moves_by_name,
            type_chart=type_chart,
            statuses=statuses,
            marks=marks,
            weathers=weathers,
            battle_modes=battle_modes,
            global_config=global_config,
            growth=growth,
            stat_constants=stat_constants,
            pvp_rules=pvp_rules,
            battle_rules=battle_rules,
            battle_rule_conf=battle_rule_conf,
            effects=effects,
            buffs=buffs,
            buff_bases=buff_bases,
            features=features,
            petbase=petbase,
            pets_by_feature=pets_by_feature,
            element_zh2code=element_zh2code,
            feature_impl=feature_impl,
            stat_attrs=stat_attrs,
            attribute_names=attribute_names,
            star_fall=star_fall,
            mark_layer=mark_layer,
            pet_elements=pet_elements,
            pet_skill_pools=pet_skill_pools,
            pet_blood_skills=pet_blood_skills,
            species_petbase_map=species_petbase_map,
            feature_modifiers=feature_modifiers,
            damage_reduction=damage_reduction,
            switch_lock=switch_lock,
            charge=charge,
            interrupt=interrupt,
            leave=leave,
            attr_constants=attr_constants,
            weather_codes=weather_codes,
            choices=choices,
            buff_family_schemas=buff_family_schemas,
            fatal_save=fatal_save,
            pvp_battle_conf=pvp_battle_conf,
            blood_lines=blood_lines,
            player_magics=player_magics,
            pvp_random_skills=pvp_random_skills,
            pvp_random_skill_pools=pvp_random_skill_pools,
            pvp_random_skill_library=pvp_random_skill_library,
            pvp_skill_bans=pvp_skill_bans,
            pvp_random_pets=pvp_random_pets,
            gearshift=gearshift,
            qiaobian=qiaobian,
        )

    def move(self, skill_id: str) -> MoveDef | None:
        return self.moves.get(skill_id)

    def weather(self, weather_id: str | None) -> dict[str, Any]:
        if not weather_id:
            return {}
        return self.weathers.get(weather_id, {})

    def status(self, status_id: str) -> dict[str, Any]:
        return self.statuses.get(status_id, {})

    def status_of_buff(self, buff_id: str | int | None) -> str | None:
        """官方状态 Buff id → 引擎 status 键（statuses.yaml.official.buff_id）。

        逐 token 精确匹配，禁止子串匹配：`2001158` 不能命中 `20011586`。
        多个状态共用同一 buff 时按 statuses.yaml 声明顺序取第一个。
        """
        if buff_id is None:
            return None
        want = str(buff_id)
        for name, entry in (self.statuses or {}).items():
            raw = str(((entry or {}).get("official") or {}).get("buff_id") or "")
            tokens = "".join(ch if (ch.isdigit() or ch.isspace()) else " "
                             for ch in raw).split()
            if want in tokens:
                return name
        return None

    def default_mode(self) -> dict[str, Any]:
        for m in self.battle_modes:
            if m.get("name_zh") == "闪耀大赛":
                return m
        return self.battle_modes[0] if self.battle_modes else {}


_SNAPSHOT_CACHE: dict[Any, EngineData] = {}
_SNAPSHOT_LOCK = threading.Lock()


def _snapshot_signature(data_dir: Path) -> Any:
    """官方表与规则文件的 (路径/大小/mtime) 签名，文件变化时自动失效缓存。"""
    official = data_dir / "official"
    paths: list[Path] = [
        ROOT / "configs" / "pvp_rules.yaml",
        ROOT / "configs" / "battle_rules.yaml",
    ]
    if data_dir.exists():
        paths.extend(p for p in data_dir.iterdir() if p.is_file())
    if official.exists():
        paths.extend(p for p in official.iterdir() if p.is_file())
    items = []
    for p in sorted(set(paths), key=str):
        try:
            st = p.stat()
        except OSError:
            continue
        items.append((str(p), st.st_size, st.st_mtime_ns))
    return (str(data_dir.resolve()), tuple(items))


def _clone_engine_data(src: EngineData) -> EngineData:
    """返回顶层容器浅拷贝：允许增删顶层键，嵌套官方数据行只读共享。

    测试会往 `data.petbase` / `data.moves` / `data.statuses` 等顶层容器塞临时
    条目；官方行本身在运行时不改写（已做 AST 检查），因此无需深拷贝全部
    2 千技能 / 3 千 Buff 的嵌套结构。
    """
    kwargs: dict[str, Any] = {}
    for f in fields(src):
        v = getattr(src, f.name)
        if isinstance(v, dict):
            v = v.copy()
        elif isinstance(v, list):
            v = list(v)
        elif isinstance(v, set):
            v = set(v)
        kwargs[f.name] = v
    return type(src)(**kwargs)


_DESC_GAIN_LAYERS = None


def _apply_desc_layer_counts(rows: list[MoveDef], buffs: dict[str, dict[str, Any]]) -> None:
    """desc「获得N层X」→ 对应 buff 引用的 level（E0 文本，官方表无该字段）。

    只匹配「获得」动词；「每有N层」「驱散N层」不是施加，天然被排除。
    X 与 BUFF_CONF.name 双向包含即视作同一 buff；只有一个 buff 引用时直接采用。
    """
    import re
    global _DESC_GAIN_LAYERS
    pat = re.compile(r"获得(\d+)层(?:<[^>]*>)?([^<，。；、（）()]+)")
    for obj in rows:
        desc = obj.desc or ""
        if not desc or "获得" not in desc:
            continue
        refs = [r for r in (obj.effects or [])
                if str(r.get("effect_id")) in buffs]
        if not refs:
            continue
        for n_txt, label in pat.findall(desc):
            n = int(n_txt)
            if n <= 1:
                continue
            # 只认「desc 标签 == buff 名」的直挂 buff。
            # 包装型 buff（生物碱/加个雪球/野火/不死鸟…）的层数写在其 base 的
            # payload 重复次数里（如野火 order150 里 7×20070020），由各族处理器自己读，
            # 这里若也改 level 就会叠成 N×N。
            matched = [r for r in refs
                       if (buffs[str(r["effect_id"])].get("name") or "")
                       and ((buffs[str(r["effect_id"])].get("name") or "") in label
                            or label in (buffs[str(r["effect_id"])].get("name") or ""))]
            if len(matched) != 1:
                continue
            ref = matched[0]
            if n > max(1, int(ref.get("level") or 1)):
                ref["level"] = n
                if _DESC_GAIN_LAYERS is None:
                    _DESC_GAIN_LAYERS = {}
                _DESC_GAIN_LAYERS[obj.skill_id] = {
                    "buff_id": str(ref["effect_id"]), "stacks": n,
                    "label": label.strip(), "evidence": "E0 desc「获得N层」",
                }


def _signed_priority(raw: int | None) -> int:
    if raw is None:
        return 0
    return int(raw) - 5


def _mk_move(skill_id: str, s: dict[str, Any],
             meta: dict[str, Any] | None = None,
             counter_variants: dict[str, str] | None = None) -> MoveDef:
    """skills.json / features.json 条目 → MoveDef（两条表共用同一转换）。

    meta = skill_meta.json 行（Skill_Type / 应对配对）。
    """
    meta = meta or {}
    counter_variants = counter_variants or {}
    raw = s.get("raw") if isinstance(s.get("raw"), dict) else {}
    return MoveDef(
        skill_id=skill_id,
        name_zh=s.get("name_zh") or "",
        element=s.get("element"),
        category=s.get("category"),
        power_params=list(s.get("power_params") or []),
        energy_cost=int(s.get("energy_cost") or 0),
        priority=_signed_priority(s.get("priority_raw")),
        accuracy_bp=s.get("accuracy_bp"),
        target_code=s.get("target_code"),
        damage_rule=s.get("damage_rule"),
        effects=list(s.get("effects") or []),
        skill_type=meta.get("skill_type"),
        counter_types=list(meta.get("counter_types") or []),
        counter_variant=counter_variants.get(skill_id),
        is_counter_variant=bool(meta.get("is_counter_variant")),
        counter_base=meta.get("base_id"),
        desc=s.get("description") or s.get("desc"),
        energy_rule=(raw.get("energy_rule") if isinstance(raw, dict) else None) or None,
        energy_cost_rule=(list(raw.get("energy_cost") or [])
                          if isinstance(raw, dict)
                          and isinstance(raw.get("energy_cost"), list) else []),
    )


def json_load(path: Path) -> Any:
    import json
    return json.loads(path.read_text(encoding="utf-8"))


def yaml_load(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))
