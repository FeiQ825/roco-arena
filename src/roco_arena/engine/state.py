"""Battle runtime state models (dataclasses, engine-internal)."""

from __future__ import annotations

from dataclasses import dataclass, field as dfield, replace
from typing import Any

from .data import MoveDef


@dataclass
class StatBlock:
    hp: int
    atk: int
    defense: int
    spatk: int
    spdef: int
    speed: int

    def as_dict(self) -> dict[str, int]:
        return {
            "hp": self.hp, "atk": self.atk, "defense": self.defense,
            "spatk": self.spatk, "spdef": self.spdef, "speed": self.speed,
        }


@dataclass
class MoveSlot:
    move: MoveDef
    slot_index: int
    use_count: int = 0
    entry_count: int = 0
    counter_successes: int = 0
    ko_count: int = 0                 # 该技能击败敌方的次数（rule 11 击杀成长）
    locked: bool = False
    # 技能替换（order 132 借用/取念/复写）：original_move 保存被替换前技能
    original_move: "MoveDef | None" = None
    # 槽位级 buff（order 108 code1/2 / order 120 槽位授予）：只作用于"这个技能位"
    slot_buffs: dict = dfield(default_factory=dict)
    # rule 39「上回合未攻击 → 本技能威力永久+N」的累计次数（E2：按 desc 每次条件成立 +N）
    cond_growth_stacks: int = 0
    # order 83：此技能位置不会改变（主轴/锁芯）
    position_locked: bool = False
    # energy_rule 永久能耗变化（重击 +1/水炮 -1/跳水 -1/冲撞 -1/岩土暴击 -1…）
    energy_rule_delta: int = 0
    # energy_rule 9（气沉丹田）重置基线：上次使用时 actor.counter_successes
    energy_rule_reset_at: int = 0

    def clone(self) -> "MoveSlot":
        return replace(self, slot_buffs=dict(self.slot_buffs))


@dataclass
class CombatantState:
    instance_id: str
    species_id: str
    name: str
    level: int
    elements: list[str]                 # 中文系别名，如 ["水"]
    base_stats: StatBlock
    weight_kg: float | None = None
    height_m: float | None = None
    ability_id: str | None = None
    nature: str | None = None
    # 仅伤害模拟器用：覆盖 PETBASE.pet_feature（换特性试算）；战斗内为 None。
    feature_override: str | None = None

    hp: int = 0
    max_hp: int = 0
    # 最近一次 take_damage 前的 HP（化茧「免疫此次伤害」回滚用，E2 抓包）
    hp_before_damage: int = 0
    energy: int = 0
    max_energy: int = 10
    # 官方 PETBASE.consume_role_hp：该精灵倒地时扣掉的魔力格数（逐精灵，E0）
    consume_role_hp: int = 1

    # 属性增减益：有符号乘区（+0.5 = +50%），换人清零
    stages: dict[str, float] = dfield(default_factory=dict)
    # 平加属性（速度+50 / 双攻+30 等 order1 小数值 buff）：在乘区之后加到面板
    flat_stats: dict[str, float] = dfield(default_factory=dict)

    statuses: dict[str, int] = dfield(default_factory=dict)
    # 官方冻结斩杀线（协议 instant_kill / kill_info.kill_at_hp，E2 实测）
    # kill_at_hp = min(max_hp, floor(max_hp × 5% × 冻结层数))；当前生命 ≤ 该值 → 力竭
    kill_at_hp: int = 0
    cooldowns: dict[int, int] = dfield(default_factory=dict)
    move_slots: list[MoveSlot] = dfield(default_factory=list)

    fainted: bool = False
    active_buffs: list[Any] = dfield(default_factory=list)
    ability_state: dict[str, Any] = dfield(default_factory=dict)
    # 战斗记忆（官方"上回合…"类规则用，回合末刷新）
    last_turn_category: str | None = None    # 上回合行动类别：attack/status/defense/None
    last_turn_counter: bool = False          # 上回合是否应对成功
    counter_successes: int = 0               # 本精灵累计应对成功次数（rule 9 能量刃）
    last_hit_by: str | None = None           # 最后击中自己的对方精灵 instance_id
    turns_without_attack: int = 0            # 连续未使用攻击技的回合数（rule 39）

    # 蓄力状态机（desc_id=1007，官方 desc 锚定 charge.yaml）：
    charge_stack: int = 0                    # 蓄力层数（积蓄"释放次数+1"→层数=释放段数）
    charging_move: str | None = None         # 蓄力待释放的大招 skill_id
    charge_free: int = 0                     # "下次技能无需蓄力"剩余层数
    charge_count: int = 0                    # 历史进入蓄力次数（画龙点睛/深红龙击/洄游）
    charge_hit_power: int | None = None      # 蓄力期间受到攻击的敌方技能威力（怨力打击）
    pending_exit: bool = False               # 脱离标记（desc_id=1003，回合末离场换替补）
    # 技能使用史（1034xxx 队伍行动历史族用；E0 "每有一个精灵使用过X类技能"）
    used_skill_kinds: set = dfield(default_factory=set)   # {status, defense, magic, physical}
    # 连击数（desc_id=3005，E0）：技能段数资源，叠加到 1032 族基础段数
    combo_count: int = 0
    # 血脉（PET_BLOOD_CONF，E0；玩家给精灵选，1-18 系别 / 19 首领 / 20 巨兽 /
    # 21 黑魔法 / 22 异核 / 23 污染 / 24 奇异）
    blood_id: int | None = None
    # 玩家魔法（PLAYER_MAGIC_CONF → 7010xxx）：本场携带 + 已用次数
    magic_skill: str | None = None
    magic_uses: int = 0

    def clone(self) -> "CombatantState":
        return replace(
            self,
            elements=list(self.elements),
            base_stats=replace(self.base_stats),
            stages=dict(self.stages),
            flat_stats=dict(self.flat_stats),
            statuses=dict(self.statuses),
            cooldowns=dict(self.cooldowns),
            move_slots=[m.clone() for m in self.move_slots],
            active_buffs=[b.clone() for b in self.active_buffs],
            ability_state=dict(self.ability_state),
            used_skill_kinds=set(self.used_skill_kinds),
        )

    # --- 查询 ---
    def stat(self, key: str) -> float:
        base = getattr(self.base_stats, key)
        return base * (1.0 + self.stages.get(key, 0.0)) + self.flat_stats.get(key, 0.0)

    def effective_speed(self) -> float:
        return max(1.0, self.stat("speed"))

    def atk_stat(self) -> float:
        return self.stat("atk")

    def def_stat(self) -> float:
        return self.stat("defense")

    def spatk_stat(self) -> float:
        return self.stat("spatk")

    def spdef_stat(self) -> float:
        return self.stat("spdef")

    def is_alive(self) -> bool:
        return not self.fainted and self.hp > 0

    # --- 变更 ---
    def take_damage(self, amount: int) -> int:
        self.hp_before_damage = self.hp
        actual = min(self.hp, max(0, amount))
        self.hp -= actual
        if self.hp <= 0:
            self.hp = 0
            self.fainted = True
        return actual

    def heal(self, amount: int) -> int:
        """回复生命。order 34 治疗反转：净变化 -200% → 改为失去 2 倍（含溢出部分）。"""
        amount = max(0, amount)
        # order 109 戏耍：自己无法回复生命，改为敌方扣除等量（回合末结算，E3 时机）
        if self.ability_state.get("heal_to_enemy"):
            if amount:
                self.ability_state["heal_to_enemy_pending"] = (
                    int(self.ability_state.get("heal_to_enemy_pending") or 0) + amount)
            return 0
        bp = int(self.ability_state.get("heal_reverse_bp") or 0)
        if bp < 0:
            dmg = int(amount * (abs(bp) - 10000) / 10000)
            if dmg > 0:
                self.take_damage(dmg)
            return 0
        missing = self.max_hp - self.hp
        actual = min(missing, amount)
        # order 151 过量回复：记录越过满血的部分（万分比，供「每过量X%」族结算）
        if amount > missing and self.max_hp > 0:
            over_bp = int((amount - missing) * 10000 / self.max_hp)
            self.ability_state["overheal_bp"] = (
                int(self.ability_state.get("overheal_bp") or 0) + over_bp)
        self.hp += actual
        if actual > 0:
            # order 151 累计回复类（维管束重构 7030650）：记录实际回复量
            self.ability_state["healed_total"] = (
                int(self.ability_state.get("healed_total") or 0) + actual)
        # order 109 系统发育：回复的生命也分一份给场下（回合末结算，E3 时机）
        if actual > 0 and self.ability_state.get("share_hp_to_bench"):
            self.ability_state["share_hp_pending"] = (
                int(self.ability_state.get("share_hp_pending") or 0) + actual)
        return actual

    def gain_energy(self, amount: int, uncapped: bool = False) -> int:
        """获得能量。uncapped=True 时不封顶（order 114 多人宿舍/盗魂铃）。"""
        uncapped = uncapped or bool(self.ability_state.get("energy_uncapped"))
        # order 34 模式 0：回能减少（盗魂铃「在场时自己回复的能量-4」）
        penalty = int(self.ability_state.get("energy_penalty") or 0)
        amount = max(0, int(amount) - penalty)
        before = self.energy
        nxt = self.energy + max(0, amount)
        self.energy = nxt if uncapped else min(self.max_energy, nxt)
        gained = self.energy - before
        # order 87 腐植循环：每回复 1 能量同时回复生命（bp 由入场时写入）
        bp = int(self.ability_state.get("heal_bp_per_energy") or 0)
        if gained > 0 and bp > 0:
            healed = self.heal(int(self.max_hp * bp / 10000) * gained)
            self.ability_state["last_heal_from_energy"] = healed
        # order 151「每回复1能量」：记录累计获得量（引擎在行动后 flush）
        if gained > 0:
            self.ability_state["energy_gained_total"] = (
                int(self.ability_state.get("energy_gained_total") or 0) + gained)
        # order 109 系统发育：获得的能量分一份给场下（回合末结算，E3 时机）
        if gained > 0 and self.ability_state.get("share_energy_to_bench"):
            self.ability_state["share_energy_pending"] = (
                int(self.ability_state.get("share_energy_pending") or 0) + gained)
        return gained

    def lose_energy(self, amount: int) -> int:
        actual = min(self.energy, max(0, amount))
        self.energy -= actual
        return actual

    def add_flat(self, stat: str, delta: float) -> None:
        if delta:
            self.flat_stats[stat] = self.flat_stats.get(stat, 0.0) + delta

    def add_stage(self, stat: str, delta: float) -> None:
        # 官方等级制：强度=层数×每级万分比（如物攻 12 级=+120%，骑士领域 魔防-150% 实测存在），
        # add_max=99 级；未发现官方上限常量，去掉自创 clamp（此前 ±90%/400% 与官方数据冲突）
        self.stages[stat] = self.stages.get(stat, 0.0) + delta

    def reset_stages(self) -> None:
        self.stages.clear()
        self.flat_stats.clear()

    def apply_status(self, status_id: str, stacks: int = 1) -> int:
        self.statuses[status_id] = self.statuses.get(status_id, 0) + max(0, stacks)
        return self.statuses[status_id]

    def active_moves(self) -> list[MoveSlot]:
        return [m for m in self.move_slots if not m.locked]


@dataclass
class SideState:
    side_id: str                      # player / opponent
    name: str
    team: list[CombatantState]
    active_index: int = 0
    available_hp: int = 4             # PVP 4/4；倒 1 扣 1
    # 队伍级历史（order 100「入场前己方精灵每…」族，E0 参数 + desc 锚定）：
    # element_uses = 本队各系技能使用次数；counters = 本队成功应对次数；
    # gathers = 本队聚能次数（「敌方每聚能」读对面这一项）
    element_uses: dict[str, int] = dfield(default_factory=dict)
    # 按「实际能耗」统计的技能使用次数（order 100 params[5]：圣龙的心愿
    # 「己方精灵每使用1次能耗为3的技能」）
    skill_cost_uses: dict[int, int] = dfield(default_factory=dict)
    # 按技能类别统计（attack/status/defense）：order34 effect
    # 「己方每使用1次防御/状态技能，入场时…」（定向精炼/拨浪鼓）
    kind_uses: dict[str, int] = dfield(default_factory=dict)
    # 上回合该方使用技能的实际能耗（基因编辑 200318：双方之和 → 基础能耗）
    last_move_cost: int = 0
    # 选择技分支使用位图（技能 id → bit0=明/bit1=暗）；choice_complete =
    # 「明和暗各1次」的完整次数（猫精灵的礼物 200307，order100 mode1 variant4）
    choice_branches: dict[str, int] = dfield(default_factory=dict)
    choice_complete: int = 0
    counters: int = 0
    gathers: int = 0
    switches: int = 0          # 主动/强制换人次数（order 34「每更换精灵」）
    # order 160 冷光源：「上回合双方是否用过翼系技能」→ 逐回合记录
    turn_elements: set = dfield(default_factory=set)
    last_turn_elements: set = dfield(default_factory=set)
    last_move_id: str | None = None      # 最近使用的技能（order 161 翻垃圾桶读取）
    # 玩家魔法是队伍/账号级（每场限次），不是逐精灵字段
    magic_skill: str | None = None
    magic_uses: int = 0
    magic_cooldown: int = 0
    forced_switch_pending: bool = False   # 力竭后等待玩家选择替补

    def clone(self) -> "SideState":
        return replace(
            self,
            team=[c.clone() for c in self.team],
            element_uses=dict(self.element_uses),
            skill_cost_uses=dict(self.skill_cost_uses),
            kind_uses=dict(self.kind_uses),
            choice_branches=dict(self.choice_branches),
            switches=self.switches,
            turn_elements=set(self.turn_elements),
            last_turn_elements=set(self.last_turn_elements),
            magic_skill=self.magic_skill,
            magic_uses=self.magic_uses,
        )

    @property
    def active(self) -> CombatantState:
        return self.team[self.active_index]

    def alive_indices(self) -> list[int]:
        return [i for i, c in enumerate(self.team) if c.is_alive()]

    def alive_count(self) -> int:
        return len(self.alive_indices())

    def all_fainted(self) -> bool:
        return self.alive_count() == 0


@dataclass
class FieldState:
    weather: str | None = None
    weather_turns: int = 0
    weather_source: str | None = None
    environments: set[str] = dfield(default_factory=set)
    order_rule: str = "normal"          # normal / slower_first

    def clone(self) -> "FieldState":
        return replace(self, environments=set(self.environments))


@dataclass(frozen=True)
class Action:
    kind: str                          # move / switch / gather / wait / magic
    move_slot: int | None = None
    switch_slot: int | None = None
    item_id: str | None = None
    choice: int | None = None          # 选择分支索引（desc_id=3019 / fork_road）
    magic_target: int | None = None    # 玩家魔法目标（队伍位次；None=当前上场）

    @property
    def is_move(self) -> bool:
        return self.kind == "move"

    @property
    def is_switch(self) -> bool:
        return self.kind == "switch"


@dataclass
class BattleState:
    battle_id: str
    mode_id: str
    turn: int = 1
    phase: str = "battle_start"
    field: FieldState = dfield(default_factory=FieldState)
    sides: dict[str, SideState] = dfield(default_factory=dict)
    events: list[dict[str, Any]] = dfield(default_factory=list)
    seed: int = 0
    finished: bool = False
    winner: str | None = None
    started: bool = False          # battle_start 已执行（幂等标记）
    allow_npc_magic: bool = False  # NPC/boss 数据可用未发布共鸣魔法（玩家 PVP 默认禁止）
    config_id: str = "legacy"      # PVP 配置 id（config0_official / 自定义）

    def clone(self) -> "BattleState":
        return replace(
            self,
            field=self.field.clone(),
            sides={k: v.clone() for k, v in self.sides.items()},
            events=[dict(e) for e in self.events],
        )

    def side_ids(self) -> list[str]:
        return list(self.sides.keys())

    def opponent_of(self, side_id: str) -> str:
        return "opponent" if side_id == "player" else "player"

    def state_hash(self) -> str:
        import hashlib
        import json
        payload = json.dumps({
            "turn": self.turn,
            "field": {"weather": self.field.weather, "turns": self.field.weather_turns,
                      "order": self.field.order_rule},
            "sides": {
                sid: {
                    "active": side.active_index,
                    "hp": side.available_hp,
                    "team": [
                        {
                            "id": c.instance_id, "hp": c.hp, "energy": c.energy,
                            "stages": c.stages, "flat_stats": c.flat_stats,
                            "statuses": c.statuses,
                            "fainted": c.fainted,
                            "moves": [
                                {"id": m.move.skill_id, "uses": m.use_count,
                                 "entries": m.entry_count, "counters": m.counter_successes}
                                for m in c.move_slots
                            ],
                        } for c in side.team
                    ],
                } for sid, side in self.sides.items()
            },
        }, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()
