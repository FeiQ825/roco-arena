"""EngineData 快照缓存：重复 load 共享只读嵌套行，但顶层容器必须隔离。"""

from __future__ import annotations

from roco_arena.engine import EngineData


def test_engine_data_load_reuses_snapshot_without_top_level_leak():
    a = EngineData.load()
    b = EngineData.load()
    assert a is not b
    assert a.petbase["3001"]["name"] == "喵喵"

    a.petbase["__cache_probe__"] = {"id": "__cache_probe__", "name": "probe"}
    a.pet_elements["__cache_probe__"] = ["普通"]
    a.statuses["__cache_probe__"] = {"x": 1}
    a.moves["__cache_probe__"] = a.moves["7020360"]
    a.moves_by_name["__cache_probe__"] = a.moves["7020360"]

    c = EngineData.load()
    assert "__cache_probe__" not in c.petbase
    assert "__cache_probe__" not in c.pet_elements
    assert "__cache_probe__" not in c.statuses
    assert "__cache_probe__" not in c.moves
    assert "__cache_probe__" not in c.moves_by_name

    # 官方行内容保持可用；不强制对象 identity（外部重写产物时缓存会按 mtime 失效）。
    assert a.petbase["3001"] == b.petbase["3001"]
