-- roco-arena SQLite schema
-- 静态数据 + 个体数据 + 战斗日志；运行时 BattleState 不入库。
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS data_sources (
    id           TEXT PRIMARY KEY,
    title        TEXT,
    url          TEXT,
    license      TEXT,
    evidence     TEXT,
    used_for     TEXT,
    notes        TEXT,
    retrieved_at TEXT
);

CREATE TABLE IF NOT EXISTS species (
    id                TEXT PRIMARY KEY,
    name_zh           TEXT NOT NULL UNIQUE,
    base_hp           INTEGER NOT NULL,
    base_atk          INTEGER NOT NULL,
    base_defense      INTEGER NOT NULL,
    base_spatk        INTEGER NOT NULL,
    base_spdef        INTEGER NOT NULL,
    base_speed        INTEGER NOT NULL,
    base_total        INTEGER,
    evolution_chain_id TEXT,
    evidence          TEXT,
    verified          INTEGER NOT NULL DEFAULT 0,
    source_id         TEXT,
    is_custom         INTEGER NOT NULL DEFAULT 0,
    updated_at        TEXT,
    raw_json          TEXT
);

CREATE TABLE IF NOT EXISTS forms (
    id           TEXT PRIMARY KEY,
    species_id   TEXT NOT NULL REFERENCES species(id) ON DELETE CASCADE,
    name_zh      TEXT,
    is_default   INTEGER NOT NULL DEFAULT 0,
    weight_min   REAL,
    weight_max   REAL,
    height_min   REAL,
    height_max   REAL,
    source_id    TEXT
);

CREATE TABLE IF NOT EXISTS species_elements (
    species_id TEXT NOT NULL REFERENCES species(id) ON DELETE CASCADE,
    element    TEXT NOT NULL,
    slot       INTEGER NOT NULL,
    PRIMARY KEY (species_id, element)
);

CREATE TABLE IF NOT EXISTS moves (
    id              TEXT PRIMARY KEY,
    name_zh         TEXT NOT NULL UNIQUE,
    element         TEXT NOT NULL,
    category        TEXT NOT NULL,
    power           INTEGER,
    energy_cost     INTEGER NOT NULL DEFAULT 0,
    priority        INTEGER NOT NULL DEFAULT 0,
    hit_count       INTEGER NOT NULL DEFAULT 1,
    accuracy        REAL,
    target          TEXT,
    description     TEXT,
    effect_evidence TEXT,
    evidence        TEXT,
    verified        INTEGER NOT NULL DEFAULT 0,
    source_id       TEXT,
    is_custom       INTEGER NOT NULL DEFAULT 0,
    updated_at      TEXT,
    raw_json        TEXT
);

CREATE TABLE IF NOT EXISTS move_tags (
    move_id TEXT NOT NULL REFERENCES moves(id) ON DELETE CASCADE,
    tag     TEXT NOT NULL,
    PRIMARY KEY (move_id, tag)
);

CREATE TABLE IF NOT EXISTS move_audit (
    move_id           TEXT PRIMARY KEY REFERENCES moves(id) ON DELETE CASCADE,
    status            TEXT,
    tags_json         TEXT,
    suggestions_json  TEXT,
    formulas_json     TEXT,
    verified          INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS abilities (
    id        TEXT PRIMARY KEY,
    name_zh   TEXT,
    evidence  TEXT,
    notes     TEXT,
    data_json TEXT
);

CREATE TABLE IF NOT EXISTS learnsets (
    species_id TEXT NOT NULL REFERENCES species(id) ON DELETE CASCADE,
    move_id    TEXT NOT NULL REFERENCES moves(id) ON DELETE CASCADE,
    source     TEXT NOT NULL DEFAULT 'community_db',
    level      INTEGER,
    PRIMARY KEY (species_id, move_id, source)
);

CREATE TABLE IF NOT EXISTS evolution_edges (
    from_species_id TEXT NOT NULL,
    to_species_id   TEXT NOT NULL,
    level           INTEGER,
    condition       TEXT,
    chain_text      TEXT,
    PRIMARY KEY (from_species_id, to_species_id)
);

CREATE TABLE IF NOT EXISTS type_effectiveness (
    defender   TEXT NOT NULL,
    attacker   TEXT NOT NULL,
    multiplier REAL NOT NULL,
    combo      TEXT NOT NULL,          -- single / dual
    PRIMARY KEY (defender, attacker, combo)
);

CREATE TABLE IF NOT EXISTS config_entries (
    kind       TEXT NOT NULL,
    id         TEXT NOT NULL,
    data_json  TEXT NOT NULL,
    evidence   TEXT,
    PRIMARY KEY (kind, id)
);

CREATE TABLE IF NOT EXISTS spirit_instances (
    instance_id   TEXT PRIMARY KEY,
    species_id    TEXT NOT NULL REFERENCES species(id),
    form_id       TEXT,
    name          TEXT,
    level         INTEGER NOT NULL DEFAULT 60,
    growth_level  INTEGER NOT NULL DEFAULT 0,
    star          INTEGER NOT NULL DEFAULT 5,
    talent_rank   TEXT,
    nature        TEXT,
    sub_nature    TEXT,
    bloodline_id  TEXT,
    ability_id    TEXT,
    aptitude_json TEXT,
    talent_json   TEXT,
    effort_json   TEXT,
    moves_json    TEXT,
    weight_kg     REAL,
    height_m      REAL,
    source        TEXT,
    evidence      TEXT,
    created_at    TEXT
);

CREATE TABLE IF NOT EXISTS teams (
    team_id    TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    rules_json TEXT,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS team_members (
    team_id     TEXT NOT NULL REFERENCES teams(team_id) ON DELETE CASCADE,
    slot        INTEGER NOT NULL,
    instance_id TEXT NOT NULL REFERENCES spirit_instances(instance_id) ON DELETE CASCADE,
    PRIMARY KEY (team_id, slot)
);

CREATE TABLE IF NOT EXISTS battles (
    battle_id   TEXT PRIMARY KEY,
    mode        TEXT,
    seed        INTEGER,
    team_a      TEXT,
    team_b      TEXT,
    status      TEXT,
    winner      TEXT,
    turns       INTEGER,
    created_at  TEXT,
    finished_at TEXT,
    result_json TEXT
);

CREATE TABLE IF NOT EXISTS battle_events (
    battle_id    TEXT NOT NULL REFERENCES battles(battle_id) ON DELETE CASCADE,
    seq          INTEGER NOT NULL,
    turn         INTEGER,
    kind         TEXT,
    payload_json TEXT,
    created_at   TEXT,
    PRIMARY KEY (battle_id, seq)
);

CREATE TABLE IF NOT EXISTS battle_snapshots (
    battle_id  TEXT NOT NULL REFERENCES battles(battle_id) ON DELETE CASCADE,
    turn       INTEGER NOT NULL,
    state_json TEXT NOT NULL,
    PRIMARY KEY (battle_id, turn)
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id      TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,
    status      TEXT NOT NULL,
    params_json TEXT,
    result_json TEXT,
    error       TEXT,
    created_at  TEXT,
    started_at  TEXT,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS import_runs (
    run_id      TEXT PRIMARY KEY,
    source_id   TEXT,
    started_at  TEXT,
    finished_at TEXT,
    counts_json TEXT,
    errors_json TEXT
);

CREATE TABLE IF NOT EXISTS conflicts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    entity      TEXT,
    entity_id   TEXT,
    field       TEXT,
    value_a     TEXT,
    value_b     TEXT,
    source_a    TEXT,
    source_b    TEXT,
    resolved    TEXT,
    created_at  TEXT
);

-- 官方 BinData（aoe 快照）canonical 表；导入器 data_import/import_aoe_bin.py
CREATE TABLE IF NOT EXISTS official_skills (
    skill_id      TEXT PRIMARY KEY,
    name_zh       TEXT,
    element       TEXT,
    category      TEXT,
    energy_cost   INTEGER,
    priority      INTEGER,
    accuracy_bp   INTEGER,
    damage_rule   INTEGER,
    power_params  TEXT,
    effects       TEXT,
    raw           TEXT
);
CREATE TABLE IF NOT EXISTS official_effects (
    effect_id     TEXT PRIMARY KEY,
    is_special    INTEGER,
    trigger_des   TEXT,
    immune_group  INTEGER,
    raw           TEXT
);
CREATE TABLE IF NOT EXISTS official_buffs (
    buff_id       TEXT PRIMARY KEY,
    name_zh       TEXT,
    add_des       TEXT,
    buff_base_ids TEXT,
    type_id       TEXT,
    add_max       INTEGER,
    proposed_kind TEXT,
    raw           TEXT
);
CREATE TABLE IF NOT EXISTS official_buff_bases (
    buff_base_id  TEXT PRIMARY KEY,
    client_trigger_type TEXT,
    buffbase_param      TEXT,
    raw           TEXT
);
CREATE TABLE IF NOT EXISTS official_natures (
    nature_id     INTEGER PRIMARY KEY,
    bin_name_zh   TEXT,
    main_name_zh  TEXT,
    positive_stat TEXT,
    positive_base_bp INTEGER,
    positive_grow_per_star INTEGER,
    negative_stat TEXT,
    negative_base_bp INTEGER,
    raw           TEXT
);
CREATE TABLE IF NOT EXISTS official_battle_modes (
    pvp_mode_id   TEXT PRIMARY KEY,
    name_zh       TEXT,
    team_num      INTEGER,
    battle_config_id INTEGER,
    battle        TEXT,
    raw           TEXT
);
CREATE TABLE IF NOT EXISTS official_global_config (
    key           TEXT PRIMARY KEY,
    num           INTEGER,
    num_list      TEXT,
    raw           TEXT
);
CREATE TABLE IF NOT EXISTS official_growth (
    level         INTEGER PRIMARY KEY,
    required_level INTEGER,
    attrs         TEXT,
    raw           TEXT
);
CREATE TABLE IF NOT EXISTS official_petbase (
    pet_id              TEXT PRIMARY KEY,
    name_zh             TEXT,
    available_time      TEXT,
    mimic_target        INTEGER,
    substitute_character INTEGER,
    max_energy          INTEGER,
    consume_role_hp     INTEGER,
    raw                 TEXT
);
CREATE TABLE IF NOT EXISTS official_evolution (
    chain_id      TEXT PRIMARY KEY,
    raw           TEXT
);

CREATE INDEX IF NOT EXISTS idx_official_skills_name ON official_skills(name_zh);
CREATE INDEX IF NOT EXISTS idx_official_buffs_name ON official_buffs(name_zh);

CREATE INDEX IF NOT EXISTS idx_species_name ON species(name_zh);
CREATE INDEX IF NOT EXISTS idx_moves_name ON moves(name_zh);
CREATE INDEX IF NOT EXISTS idx_moves_element ON moves(element);
CREATE INDEX IF NOT EXISTS idx_learnsets_species ON learnsets(species_id);
CREATE INDEX IF NOT EXISTS idx_instances_species ON spirit_instances(species_id);
CREATE INDEX IF NOT EXISTS idx_events_battle ON battle_events(battle_id, seq);
