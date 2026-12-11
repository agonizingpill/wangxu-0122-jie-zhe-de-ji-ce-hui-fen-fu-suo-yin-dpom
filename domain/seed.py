"""Install stable fixtures and replay the actual command handlers."""
import json
from pathlib import Path

from domain import surveys, sheets, parcels, changes, grid_reader, snapshots, letters

DATA = Path(__file__).resolve().parents[1] / "fixtures" / "desk.json"
MODULES = {
    'surveys': surveys,
    'sheets': sheets,
    'parcels': parcels,
    'changes': changes,
    'snapshots': snapshots,
}


def samples():
    return json.loads(DATA.read_text(encoding="utf-8"))


def seed(conn):
    source = samples()
    for key, module in MODULES.items():
        record = source[key]
        if module.current(conn, record["ref"]) is None:
            if module is snapshots:
                grid_reader.publish(conn, record, "admin")
            else:
                module.apply(conn, record, "operator")
    # 界址查复函题面世界：32 格 × 甲乙丙（幂等，重复装载不产生重复数据）。
    letter_world = letters.install(conn)
    return {"examples": len(source), "desk": 'snap-18',
            "letter_world": {"grid_count": letter_world["grid_count"],
                             "parcel_count": letter_world["parcel_count"],
                             "order_count": letter_world["order_count"]}}


def demo(conn):
    source = samples()
    target = source['snapshots']["ref"]
    clean = snapshots.inspect(conn, {"ref": target}, "viewer")
    changed = {**source['changes'], **{'approved': False}, "ref": "correction-example"}
    dirty = changes.apply(conn, changed, "operator")
    reference = source['surveys']["ref"]
    stop = surveys.withdraw(conn, {"ref": reference, "expected_revision": 1, "reason": "source change"}, "admin")
    now = snapshots.inspect(conn, {"ref": target}, "viewer")
    letter_replay = letters.demo_replay(conn)
    return {"result": clean, "dirty": dirty, "source_revision": stop,
            "current_view": now, "letter_reply": letter_replay}
