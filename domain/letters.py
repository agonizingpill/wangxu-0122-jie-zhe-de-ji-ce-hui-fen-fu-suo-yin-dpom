"""界址查复函 · 32 图格 × 甲乙丙三宗的查复函签发、终裁与不可变留痕。

题面规则（Solo wangxu-0122 界址查复函）：

- 32 个图格，每格固定甲、乙、丙三宗；
- 甲宗变更单批“准予撤测”，函上不出界址；
- 乙宗变更单批“不予撤测”；查图时 32 宗乙全部无图，但函上照常出界址
  （界址取自旧界登记，不依赖图幅命中）；
- 丙宗各有两张同日同级的批复：一张“准撤”、一张“留界”。每封函必须写清
  本次给不给界址，并点名这两张争议单各自的单号；
- 两种临时处置都有签发依据：``沿用旧界`` 以留界单为依据给旧界界址，
  ``暂扣旧界`` 以准撤单为依据暂不出界址；
- 终裁记录晚到后，下一张新函照终裁结论出具；已签发的原函不可变，
  断线重试（同幂等键或同函号）不改换结论，凭函号仍可查到当时引用的单号。

并发时点：所有命令都在 runtime.dispatch 开启的 ``BEGIN IMMEDIATE`` 事务内
执行；直接调用时也由调用方事务包裹。签函读取的批复、旧界与最新终裁在同一
事务快照内，函内同时固化 ``as_of_seq`` 与 ``snapshot_digest``，保证函上
界址与批复对得上同一时点。
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from typing import Any

from runtime.errors import BusinessError

GRID_COUNT = 32
SCENARIO_DATE = "2026-12-09"
SCENARIO_LEVEL = "乡所·同日同级批复"
ORDER_DATE_AB = "2026-12-02"
ORDER_LEVEL_AB = "乡所变更审批"
MAP_INDEX = "map_grid_index"
OLD_BOUNDARY_SOURCE = "old_boundary_registry"

KINDS = ("A", "B", "C")
PARTY = {"A": "甲", "B": "乙", "C": "丙"}

# 处置方式（本次函对丙宗旧界的临时处理）。
DISP_CONTINUE = "continue_old_boundary"   # 沿用旧界 → 给丙界址
DISP_WITHHOLD = "withhold_old_boundary"   # 暂扣旧界 → 不给丙界址
DISP_RULING = "final_ruling"              # 已有终裁 → 照终裁
DISP_LABEL = {
    DISP_CONTINUE: "沿用旧界",
    DISP_WITHHOLD: "暂扣旧界",
    DISP_RULING: "依终裁",
}

# 批复结论 → 稳定代码。中文原文同时保留在 verdict 字段里。
VERDICT_A = ("准予撤测", "approve_withdraw", 1)
VERDICT_B = ("不予撤测", "deny_withdraw", 0)
VERDICT_C_WITHDRAW = ("准撤", "c_approve_withdraw", 1)
VERDICT_C_KEEP = ("留界", "c_keep_boundary", 1)

_CN_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}

_DISPOSITION_ALIASES: dict[str, str] = {
    # 沿用旧界 / 给界址
    "continue_old_boundary": DISP_CONTINUE,
    "continue": DISP_CONTINUE,
    "continue_old": DISP_CONTINUE,
    "use_old_boundary": DISP_CONTINUE,
    "use_old": DISP_CONTINUE,
    "use-old-boundary": DISP_CONTINUE,
    "use-old": DISP_CONTINUE,
    "old_boundary": DISP_CONTINUE,
    "old-boundary": DISP_CONTINUE,
    "retain_old_boundary": DISP_CONTINUE,
    "retain": DISP_CONTINUE,
    "keep_boundary": DISP_CONTINUE,
    "keep": DISP_CONTINUE,
    "give_boundary": DISP_CONTINUE,
    "provide_boundary": DISP_CONTINUE,
    "issue_boundary": DISP_CONTINUE,
    "follow_old_boundary": DISP_CONTINUE,
    "沿用旧界": DISP_CONTINUE,
    "沿用": DISP_CONTINUE,
    "照旧界": DISP_CONTINUE,
    "旧界": DISP_CONTINUE,
    "给界址": DISP_CONTINUE,
    "出具界址": DISP_CONTINUE,
    "出界址": DISP_CONTINUE,
    # 暂扣旧界 / 不给界址
    "withhold_old_boundary": DISP_WITHHOLD,
    "withhold": DISP_WITHHOLD,
    "withhold_boundary": DISP_WITHHOLD,
    "suspend_old_boundary": DISP_WITHHOLD,
    "suspend_old": DISP_WITHHOLD,
    "suspend": DISP_WITHHOLD,
    "hold_old_boundary": DISP_WITHHOLD,
    "hold": DISP_WITHHOLD,
    "freeze_old_boundary": DISP_WITHHOLD,
    "freeze": DISP_WITHHOLD,
    "no_boundary": DISP_WITHHOLD,
    "without_boundary": DISP_WITHHOLD,
    "暂扣旧界": DISP_WITHHOLD,
    "暂扣": DISP_WITHHOLD,
    "冻结旧界": DISP_WITHHOLD,
    "冻结": DISP_WITHHOLD,
    "不给界址": DISP_WITHHOLD,
    "不出界址": DISP_WITHHOLD,
    # 也允许直接用丙宗两张批复的结论表达本次临时处置的依据方向。
    "准撤": DISP_WITHHOLD,
    "准予撤测": DISP_WITHHOLD,
    "撤测": DISP_WITHHOLD,
    "留界": DISP_CONTINUE,
    "留界保址": DISP_CONTINUE,
    "保留界址": DISP_CONTINUE,
}

_RULING_CHOICES: dict[str, str] = {
    # 终裁准撤 → 丙撤测成立，不给界址（对应 C 的准撤单）
    "c_withdraw": "c_withdraw",
    "c_approve_withdraw": "c_withdraw",
    "approve_withdraw": "c_withdraw",
    "withdraw": "c_withdraw",
    "withdraw_survey": "c_withdraw",
    "approved_withdraw": "c_withdraw",
    "准撤": "c_withdraw",
    "准予撤测": "c_withdraw",
    "终裁准撤": "c_withdraw",
    "裁准撤测": "c_withdraw",
    "撤测": "c_withdraw",
    "撤": "c_withdraw",
    # 终裁留界 → 丙保留界址（对应 C 的留界单）
    "c_keep": "c_keep",
    "c_keep_boundary": "c_keep",
    "keep_boundary": "c_keep",
    "keep": "c_keep",
    "retain_boundary": "c_keep",
    "retain": "c_keep",
    "boundary_kept": "c_keep",
    "留界": "c_keep",
    "终裁留界": "c_keep",
    "裁准留界": "c_keep",
    "留界保址": "c_keep",
    "保留界址": "c_keep",
}


def canonical_json(value: Any) -> str:
    """稳定 JSON 串：键排序、不转义中文、紧凑分隔，用于快照摘要与落库。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                       allow_nan=False)


def _norm_text(value: Any) -> str:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value).strip()
    return str(value).strip()


def _first(body: dict, *names: str) -> tuple[bool, Any]:
    """返回 (是否存在且非 None, 值)；兼容多种字段命名。"""
    for name in names:
        if name in body and body[name] is not None:
            return True, body[name]
    return False, None


def _cn_number(text: str) -> int | None:
    if text in _CN_DIGITS:
        return _CN_DIGITS[text]
    if text == "十":
        return 10
    if "十" in text:
        left, right = text.split("十", 1)
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    return None


def normalize_grid(value: Any) -> int:
    """把报上来的格号（int / '1' / 'G1' / 'G01' / '第1格' / 中文）归一为 1..32。"""
    if isinstance(value, bool):
        raise BusinessError("grid 格号必须是 1..32 的图格编号", 400, code="invalid_field")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        text = unicodedata.normalize("NFC", value).strip()
        number = None
        match = re.fullmatch(r"[Gg]\s*0*([0-9]{1,2})", text)
        if match:
            number = int(match.group(1))
        elif re.fullmatch(r"0*[0-9]{1,2}", text):
            number = int(text)
        else:
            cn = _cn_number(text.replace("第", "").replace("格", ""))
            if cn is not None:
                number = cn
            else:
                match = re.search(r"([0-9]{1,2})", text)
                if match:
                    number = int(match.group(1))
        if number is None:
            raise BusinessError(f"无法识别的图格号: {value!r}", 400, code="invalid_field")
    else:
        raise BusinessError("grid 格号必须是 1..32 的图格编号", 400, code="invalid_field")
    if not 1 <= number <= GRID_COUNT:
        raise BusinessError(f"图格号超出范围 1..{GRID_COUNT}: {number}", 400, code="invalid_field")
    return number


def normalize_disposition(value: Any) -> str:
    """归一本次临时处置；缺省按题面顺序的“沿用旧界”。"""
    if value is None:
        return DISP_CONTINUE
    text = _norm_text(value)
    if not text:
        return DISP_CONTINUE
    key = text.lower() if any(ch.isascii() and ch.isalpha() for ch in text) else text
    mapped = _DISPOSITION_ALIASES.get(key) or _DISPOSITION_ALIASES.get(text)
    if mapped is None:
        raise BusinessError(
            "disposition 只能是 continue_old_boundary(沿用旧界) 或 "
            "withhold_old_boundary(暂扣旧界)", 400, code="invalid_field")
    return mapped


def normalize_ruling_choice(value: Any) -> str:
    """把终裁指定的胜单/结论归一为 c_withdraw（准撤）或 c_keep（留界）。"""
    text = _norm_text(value)
    if not text:
        raise BusinessError("终裁必须指定准撤单或留界单", 400, code="invalid_field")
    key = text.lower() if any(ch.isascii() and ch.isalpha() for ch in text) else text
    choice = _RULING_CHOICES.get(key) or _RULING_CHOICES.get(text)
    if choice is None:
        raise BusinessError(
            "终裁结论只能是“准撤”(c_withdraw) 或“留界”(c_keep)", 400, code="invalid_field")
    return choice


# ---------------------------------------------------------------------------
# 确定性题面数据
# ---------------------------------------------------------------------------

def grid_identity(n: int) -> dict[str, str]:
    return {
        "grid_no": n,
        "grid_label": f"G{n}",
        "grid_code": f"G{n:02d}",
        "grid_ref": f"letter-grid-{n:02d}",
    }


def parcel_ref(n: int, kind: str) -> str:
    return f"letter-parcel-G{n:02d}-{kind}"


def order_ref(n: int, kind: str, role: str = "sole") -> str:
    if kind == "C":
        suffix = "C-withdraw" if role == "c_withdraw" else "C-keep"
        return f"letter-order-G{n:02d}-{suffix}"
    return f"letter-order-G{n:02d}-{kind}"


def old_boundary_ref(n: int, kind: str) -> str:
    return f"old-boundary-G{n:02d}-{kind}"


def boundary_vertices(n: int, kind: str) -> list[list[int]]:
    """每宗一块确定性的六顶点旧界多边形（局部坐标，米）。"""
    kind_offset = {"A": 0, "B": 137, "C": 271}[kind]
    ox = 500000 + n * 1000 + kind_offset
    oy = 3200000 + n * 700 + kind_offset
    return [
        [ox, oy],
        [ox + 120 + n, oy + 8],
        [ox + 132 + n, oy + 96 + n],
        [ox + 18, oy + 110 + n],
        [ox - 6, oy + 60 + n],
        [ox + 4, oy + 12],
    ]


def _seed_rows(n: int):
    """返回某格的 (grid, parcels, orders) 确定性行。"""
    identity = grid_identity(n)
    grid = (n, identity["grid_label"], identity["grid_code"], identity["grid_ref"],
            "南圩乡", 1)
    parcels = []
    for kind in KINDS:
        vertices = boundary_vertices(n, kind)
        # 题面：32 宗乙地查图一宗都找不到；甲、丙在图幅索引中有图。
        map_found = 0 if kind == "B" else 1
        parcels.append((
            parcel_ref(n, kind), n, kind, PARTY[kind], f"J{n:02d}{kind}",
            old_boundary_ref(n, kind), canonical_json(vertices), len(vertices), map_found,
        ))
    orders = [
        (order_ref(n, "A"), n, "A", "sole", "撤测变更单", *VERDICT_A,
         ORDER_DATE_AB, ORDER_LEVEL_AB, 1),
        (order_ref(n, "B"), n, "B", "sole", "撤测变更单", *VERDICT_B,
         ORDER_DATE_AB, ORDER_LEVEL_AB, 1),
        (order_ref(n, "C", "c_withdraw"), n, "C", "c_withdraw", "同日同级批复",
         *VERDICT_C_WITHDRAW, SCENARIO_DATE, SCENARIO_LEVEL, 1),
        (order_ref(n, "C", "c_keep"), n, "C", "c_keep", "同日同级批复",
         *VERDICT_C_KEEP, SCENARIO_DATE, SCENARIO_LEVEL, 2),
    ]
    return grid, parcels, orders


def install(conn, body: dict | None = None, role: str | None = None) -> dict:
    """幂等装载 32 格 × 甲乙丙题面世界，返回各单号区间供测试与调用方核对。"""
    conn.execute("INSERT OR IGNORE INTO letter_clock(name, seq) VALUES('world', 0)")
    grids: list[dict] = []
    flat_a, flat_b, flat_cw, flat_ck = [], [], [], []
    for n in range(1, GRID_COUNT + 1):
        grid, parcels, orders = _seed_rows(n)
        conn.execute(
            "INSERT OR IGNORE INTO letter_grids "
            "(grid_no, grid_label, grid_code, grid_ref, region, map_checked) "
            "VALUES (?,?,?,?,?,?)", grid)
        conn.executemany(
            "INSERT OR IGNORE INTO letter_parcels "
            "(parcel_ref, grid_no, kind, party, parcel_no, old_boundary_ref, "
            " boundary_vertices, boundary_vertex_count, map_found) "
            "VALUES (?,?,?,?,?,?,?,?,?)", parcels)
        conn.executemany(
            "INSERT OR IGNORE INTO letter_orders "
            "(order_ref, grid_no, kind, ticket_role, doc_title, verdict, verdict_code, "
            " approved, doc_date, doc_level, sort_seq) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)", orders)
        ident = grid_identity(n)
        a_ref = order_ref(n, "A")
        b_ref = order_ref(n, "B")
        cw_ref = order_ref(n, "C", "c_withdraw")
        ck_ref = order_ref(n, "C", "c_keep")
        flat_a.append(a_ref)
        flat_b.append(b_ref)
        flat_cw.append(cw_ref)
        flat_ck.append(ck_ref)
        grids.append({
            **ident,
            "parcels": {
                "A": {"parcel_ref": parcel_ref(n, "A"), "party": "甲",
                      "order_ref": a_ref, "verdict": VERDICT_A[0],
                      "verdict_code": VERDICT_A[1], "map_found": 1,
                      "boundary_on_letter": False},
                "B": {"parcel_ref": parcel_ref(n, "B"), "party": "乙",
                      "order_ref": b_ref, "verdict": VERDICT_B[0],
                      "verdict_code": VERDICT_B[1], "map_found": 0,
                      "boundary_on_letter": True},
                "C": {"parcel_ref": parcel_ref(n, "C"), "party": "丙",
                      "withdraw_order_ref": cw_ref, "keep_order_ref": ck_ref,
                      "verdicts": [VERDICT_C_WITHDRAW[0], VERDICT_C_KEEP[0]],
                      "same_day": True, "same_level": True, "map_found": 1},
            },
        })
    return {
        "status": "letter_world_ready",
        "grid_count": GRID_COUNT,
        "parcel_count": GRID_COUNT * 3,
        "order_count": GRID_COUNT * 4,
        "grids": grids,
        "grid_refs": [g["grid_ref"] for g in grids],
        "a_order_refs": flat_a,
        "b_order_refs": flat_b,
        "c_withdraw_order_refs": flat_cw,
        "c_keep_order_refs": flat_ck,
    }


def summarize_world(conn) -> dict:
    counts = {
        table: conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
        for table in ("letter_grids", "letter_parcels", "letter_orders",
                      "letter_letters", "letter_rulings")
    }
    b_missing = conn.execute(
        "SELECT COUNT(*) AS n FROM letter_parcels WHERE kind='B' AND map_found=0"
    ).fetchone()["n"]
    return {"counts": counts, "b_parcels_missing_on_map": b_missing}


def ensure_world(conn) -> dict | None:
    """库中尚无 32 格题面时幂等装载，保证裸 CLI/HTTP 调用也能直接开函。"""
    try:
        count = conn.execute("SELECT COUNT(*) AS n FROM letter_grids").fetchone()["n"]
    except sqlite3.OperationalError:
        return None
    if count == 0:
        return install(conn)
    return None


# ---------------------------------------------------------------------------
# 读取与快照组装
# ---------------------------------------------------------------------------

def _order_view(row) -> dict:
    return {
        "order_ref": row["order_ref"],
        "ref": row["order_ref"],
        "grid_no": row["grid_no"],
        "kind": row["kind"],
        "ticket_role": row["ticket_role"],
        "doc_title": row["doc_title"],
        "verdict": row["verdict"],
        "decision": row["verdict"],
        "verdict_code": row["verdict_code"],
        "approved": bool(row["approved"]),
        "doc_date": row["doc_date"],
        "doc_level": row["doc_level"],
        "same_day": True,
        "same_level": True,
        "sort_seq": row["sort_seq"],
    }


def _boundary_view(parcel_row) -> dict:
    vertices = json.loads(parcel_row["boundary_vertices"])
    return {
        "ref": parcel_row["old_boundary_ref"],
        "boundary_ref": parcel_row["old_boundary_ref"],
        "source": OLD_BOUNDARY_SOURCE,
        "vertices": vertices,
        "coordinates": vertices,
        "boundary_vertices": vertices,
        "vertex_count": parcel_row["boundary_vertex_count"],
        "crs": "local-grid-meter",
    }


def _ruling_view(row) -> dict:
    if row is None:
        return None
    return {
        "ruling_ref": row["ruling_ref"],
        "ref": row["ruling_ref"],
        "grid_no": row["grid_no"],
        "winner_order_ref": row["winner_order_ref"],
        "winner_kind": row["winner_kind"],
        "verdict": row["verdict"],
        "decision": row["verdict"],
        "verdict_code": row["verdict_code"],
        "recorded_seq": row["recorded_seq"],
        "note": row["note"],
        "recorded_at": row["recorded_at"],
    }


def _load_state(conn, grid_no: int) -> dict:
    grid_row = conn.execute(
        "SELECT * FROM letter_grids WHERE grid_no=?", (grid_no,)).fetchone()
    if grid_row is None:
        raise BusinessError(f"图格 G{grid_no:02d} 不在 32 格题面内", 404,
                            code="grid_not_found")
    parcel_rows = {
        row["kind"]: row
        for row in conn.execute(
            "SELECT * FROM letter_parcels WHERE grid_no=?", (grid_no,)).fetchall()
    }
    order_rows = conn.execute(
        "SELECT * FROM letter_orders WHERE grid_no=? ORDER BY kind, sort_seq",
        (grid_no,)).fetchall()
    orders_by_kind: dict[str, list] = {"A": [], "B": [], "C": []}
    for row in order_rows:
        orders_by_kind[row["kind"]].append(row)
    ruling_row = conn.execute(
        "SELECT * FROM letter_rulings WHERE grid_no=? "
        "ORDER BY recorded_seq DESC, rowid DESC LIMIT 1", (grid_no,)).fetchone()
    clock_row = conn.execute(
        "SELECT seq FROM letter_clock WHERE name='world'").fetchone()
    as_of_seq = clock_row["seq"] if clock_row else 0
    return {
        "grid": grid_row,
        "parcels": parcel_rows,
        "orders": orders_by_kind,
        "ruling": ruling_row,
        "as_of_seq": as_of_seq,
    }


def _map_lookup_view(parcel_row) -> dict:
    found = bool(parcel_row["map_found"])
    view = {
        "index": MAP_INDEX,
        "checked": True,
        "found": found,
        "map_found": found,
        "parcel_ref": parcel_row["parcel_ref"],
    }
    if parcel_row["kind"] == "B" and not found:
        view["note"] = "图格查图未命中乙宗：32 格乙地均无图记录，界址改依旧界登记出具。"
    return view


def _entry_a(state: dict) -> dict:
    parcel = state["parcels"]["A"]
    order = _order_view(state["orders"]["A"][0])
    return {
        "kind": "A",
        "party": PARTY["A"],
        "parcel_ref": parcel["parcel_ref"],
        "parcel_no": parcel["parcel_no"],
        "map_found": bool(parcel["map_found"]),
        "map_lookup": _map_lookup_view(parcel),
        "boundary_given": False,
        "given": False,
        "has_boundary": False,
        "boundary_provided": False,
        "boundary_decision": "withheld_after_withdrawal_approved",
        "boundary_decision_label": "不出界址",
        "boundary": None,
        "boundary_source": None,
        "order_ref": order["order_ref"],
        "orders": [order],
        "decision": order["verdict"],
        "decision_label": order["verdict"],
        "reason": f"甲宗变更单 {order['order_ref']} 批复“{order['verdict']}”，"
                  "撤测成立，本函按规则不出界址。",
    }


def _entry_b(state: dict) -> dict:
    parcel = state["parcels"]["B"]
    order = _order_view(state["orders"]["B"][0])
    boundary = _boundary_view(parcel)
    return {
        "kind": "B",
        "party": PARTY["B"],
        "parcel_ref": parcel["parcel_ref"],
        "parcel_no": parcel["parcel_no"],
        "map_found": False,
        "map_lookup": _map_lookup_view(parcel),
        "boundary_given": True,
        "given": True,
        "has_boundary": True,
        "boundary_provided": True,
        "boundary_decision": "issue_boundary_as_usual",
        "boundary_decision_label": "照常出界址",
        "boundary": boundary,
        "boundary_vertices": boundary["vertices"],
        "coordinates": boundary["coordinates"],
        "boundary_source": OLD_BOUNDARY_SOURCE,
        "old_boundary_ref": parcel["old_boundary_ref"],
        "order_ref": order["order_ref"],
        "orders": [order],
        "decision": order["verdict"],
        "decision_label": order["verdict"],
        "reason": f"乙宗变更单 {order['order_ref']} 批复“{order['verdict']}”，"
                  "撤测不成立，照常出界址；查图 32 宗乙均无图命中，"
                  f"界址依旧界登记 {parcel['old_boundary_ref']} 出具。",
    }


def _entry_c(state: dict, disposition: str) -> tuple[dict, str]:
    """返回 (丙宗函内条目, 本次生效处置代码)。终裁存在时以终裁为准。"""
    parcel = state["parcels"]["C"]
    withdraw_row = next(r for r in state["orders"]["C"] if r["ticket_role"] == "c_withdraw")
    keep_row = next(r for r in state["orders"]["C"] if r["ticket_role"] == "c_keep")
    withdraw_order = _order_view(withdraw_row)
    keep_order = _order_view(keep_row)
    ruling = _ruling_view(state["ruling"])

    entry: dict[str, Any] = {
        "kind": "C",
        "party": PARTY["C"],
        "parcel_ref": parcel["parcel_ref"],
        "parcel_no": parcel["parcel_no"],
        "map_found": bool(parcel["map_found"]),
        "map_lookup": _map_lookup_view(parcel),
        "disputed": True,
        "disputed_orders": [withdraw_order, keep_order],
        "orders": [withdraw_order, keep_order],
        "withdraw_order_ref": withdraw_order["order_ref"],
        "keep_order_ref": keep_order["order_ref"],
        "dispute": {
            "same_day": withdraw_row["doc_date"] == keep_row["doc_date"],
            "same_level": withdraw_row["doc_level"] == keep_row["doc_level"],
            "doc_date": withdraw_row["doc_date"],
            "doc_level": withdraw_row["doc_level"],
            "withdraw_order": withdraw_order,
            "keep_order": keep_order,
        },
        "ruling": ruling,
    }

    if ruling is not None:
        winner_is_keep = ruling["winner_kind"] == "c_keep"
        given = winner_is_keep
        effective = DISP_RULING
        basis_ref = ruling["winner_order_ref"]
        basis_verdict = ruling["verdict"]
        if given:
            entry["reason"] = (
                f"终裁 {ruling['ruling_ref']} 对丙宗争议作出“{ruling['verdict']}”结论，"
                f"以留界单 {keep_order['order_ref']} 为终裁依据，新函照终裁出具旧界界址。")
        else:
            entry["reason"] = (
                f"终裁 {ruling['ruling_ref']} 对丙宗争议作出“{ruling['verdict']}”结论，"
                f"以准撤单 {withdraw_order['order_ref']} 为终裁依据，新函照终裁暂扣旧界、不出界址。")
    elif disposition == DISP_WITHHOLD:
        given = False
        effective = DISP_WITHHOLD
        basis_ref = withdraw_order["order_ref"]
        basis_verdict = VERDICT_C_WITHDRAW[0]
        entry["reason"] = (
            f"丙宗两张同日同级批复并存：准撤单 {withdraw_order['order_ref']}、"
            f"留界单 {keep_order['order_ref']}。本次采取“暂扣旧界”临时处置，"
            f"以准撤单 {withdraw_order['order_ref']} 为签发依据，暂不给界址，"
            "免去持争议界线办理接界手续的风险。")
    else:
        given = True
        effective = DISP_CONTINUE
        basis_ref = keep_order["order_ref"]
        basis_verdict = VERDICT_C_KEEP[0]
        entry["reason"] = (
            f"丙宗两张同日同级批复并存：准撤单 {withdraw_order['order_ref']}、"
            f"留界单 {keep_order['order_ref']}。本次采取“沿用旧界”临时处置，"
            f"以留界单 {keep_order['order_ref']} 为签发依据，出具旧界界址，"
            "当天即可办理相邻宗地接界手续。")

    boundary = _boundary_view(parcel) if given else None
    entry.update({
        "boundary_given": given,
        "given": given,
        "has_boundary": given,
        "boundary_provided": given,
        "boundary_decision": "give_boundary" if given else "withhold_boundary",
        "boundary_decision_label": "给界址" if given else "不给界址",
        "boundary": boundary,
        "boundary_vertices": boundary["vertices"] if given else None,
        "coordinates": boundary["coordinates"] if given else None,
        "boundary_source": OLD_BOUNDARY_SOURCE if given else None,
        "old_boundary_ref": parcel["old_boundary_ref"],
        "disposition": effective,
        "disposition_label": DISP_LABEL[effective],
        "effective_basis": "final_ruling" if ruling is not None else "interim_disposition",
        "basis_order_ref": basis_ref,
        "basis_verdict": basis_verdict,
    })
    return entry, effective


def _snapshot_digest(state: dict, entries: list[dict]) -> str:
    """对本函实际引用的批复行、旧界与终裁求摘要，作为同一时点的指纹。"""
    material = {
        "grid_no": state["grid"]["grid_no"],
        "as_of_seq": state["as_of_seq"],
        "orders": [
            {k: row[k] for k in ("order_ref", "verdict", "verdict_code", "approved",
                                 "doc_date", "doc_level", "ticket_role")}
            for row in state["orders"]["A"] + state["orders"]["B"] + state["orders"]["C"]
        ],
        "boundaries": {
            kind: state["parcels"][kind]["boundary_vertices"] for kind in KINDS
        },
        "ruling": (dict(state["ruling"]) if state["ruling"] is not None else None),
        "decisions": [
            {"kind": e["kind"], "boundary_given": e["boundary_given"],
             "basis_order_ref": e.get("basis_order_ref")}
            for e in entries
        ],
    }
    return hashlib.sha256(canonical_json(material).encode("utf-8")).hexdigest()


def _letter_text(letter: dict) -> str:
    """生成可读的中文函件正文，便于人工/黑盒核验题面各条。"""
    g = letter["grid"]
    lines = [
        "界址查复函",
        f"函号：{letter['letter_no']}",
        f"图格：第{g['grid_no']}格（{g['grid_label']} / {g['grid_code']}，{g['grid_ref']}）",
        f"处置：{letter['disposition_label']}；时点水位：{letter['as_of_seq']}",
    ]
    if letter.get("ruling"):
        r = letter["ruling"]
        lines.append(f"终裁：{r['ruling_ref']} 认定“{r['verdict']}”，胜单 {r['winner_order_ref']}。")
    for entry in letter["parcels"]:
        head = f"{entry['party']}宗 {entry['parcel_ref']}（{entry['parcel_no']}）"
        if entry["kind"] == "A":
            lines.append(f"{head}：{entry['reason']}")
        elif entry["kind"] == "B":
            coords = entry["boundary"]["vertex_count"]
            lines.append(f"{head}：{entry['reason']} 旧界 {entry['old_boundary_ref']} "
                         f"含 {coords} 个界址点。")
            lines.append(f"  界址坐标：{canonical_json(entry['coordinates'])}")
        else:
            cw = entry["withdraw_order_ref"]
            ck = entry["keep_order_ref"]
            verdict_word = "给界址" if entry["boundary_given"] else "不给界址"
            lines.append(
                f"{head}：争议两张同日同级批复——准撤单 {cw}（“准撤”）、"
                f"留界单 {ck}（“留界”）。本次结论：{verdict_word}"
                f"（{entry['disposition_label']}，依据 {entry['basis_order_ref']}）。")
            if entry["boundary_given"]:
                lines.append(f"  界址坐标：{canonical_json(entry['coordinates'])}")
    lines.append(f"引用单号：{', '.join(letter['cited_orders'])}")
    return "\n".join(lines)


def build_letter(conn, grid_no: int, disposition: str, *, letter_no: str,
                 requested_disposition: str | None = None) -> dict:
    """按当前已提交状态组装一封函的完整内容（不落库）。"""
    state = _load_state(conn, grid_no)
    entry_a = _entry_a(state)
    entry_b = _entry_b(state)
    entry_c, effective_c = _entry_c(state, disposition)
    # 顶层处置以丙宗生效处置为准（终裁时为 final_ruling）。
    if state["ruling"] is not None:
        effective_disp = DISP_RULING
    else:
        effective_disp = disposition
    entries = [entry_a, entry_b, entry_c]
    digest = _snapshot_digest(state, entries)
    citations = [
        {"parcel_kind": "A", "citation_role": "a_decision",
         "order_ref": entry_a["order_ref"], "verdict": entry_a["orders"][0]["verdict"],
         "verdict_code": entry_a["orders"][0]["verdict_code"]},
        {"parcel_kind": "B", "citation_role": "b_decision",
         "order_ref": entry_b["order_ref"], "verdict": entry_b["orders"][0]["verdict"],
         "verdict_code": entry_b["orders"][0]["verdict_code"]},
        {"parcel_kind": "C", "citation_role": "c_disputed_withdraw",
         "order_ref": entry_c["withdraw_order_ref"], "verdict": VERDICT_C_WITHDRAW[0],
         "verdict_code": VERDICT_C_WITHDRAW[1]},
        {"parcel_kind": "C", "citation_role": "c_disputed_keep",
         "order_ref": entry_c["keep_order_ref"], "verdict": VERDICT_C_KEEP[0],
         "verdict_code": VERDICT_C_KEEP[1]},
    ]
    letter = {
        "status": "issued",
        "title": "界址查复函",
        "letter_no": letter_no,
        "letter_ref": letter_no,
        "ref": letter_no,
        "grid_no": grid_no,
        "grid": grid_identity(grid_no),
        "disposition": effective_disp,
        "disposition_label": DISP_LABEL[effective_disp],
        "requested_disposition": requested_disposition,
        "as_of_seq": state["as_of_seq"],
        "snapshot_digest": digest,
        "ruling": _ruling_view(state["ruling"]),
        "parcels": entries,
        "parcels_by_kind": {e["kind"]: e for e in entries},
        "parcels_by_party": {PARTY[e["kind"]]: e for e in entries},
        "citations": citations,
        "cited_orders": [c["order_ref"] for c in citations],
        "letter_text": "",
    }
    letter["letter_text"] = _letter_text(letter)
    return letter


def _next_sequence(conn, scope: str) -> int:
    """取号：返回本次序号并把号段推进到下一个可发值（写事务内串行安全）。"""
    row = conn.execute(
        "SELECT next_value FROM letter_sequences WHERE scope=?", (scope,)).fetchone()
    if row is None:
        # 首个序号为 1；落库的是“下一个可发值” 2。
        conn.execute("INSERT INTO letter_sequences(scope, next_value) VALUES(?, 2)", (scope,))
        return 1
    value = row["next_value"]
    conn.execute("UPDATE letter_sequences SET next_value=? WHERE scope=?",
                 (value + 1, scope))
    return value


def _stored_letter(conn, row) -> dict:
    letter = json.loads(row["conclusion"])
    letter["created_at"] = row["created_at"]
    return letter


def _find_letter_row(conn, *, letter_no: str | None = None,
                     request_ref: str | None = None):
    if letter_no is not None:
        row = conn.execute(
            "SELECT * FROM letter_letters WHERE letter_no=?", (letter_no,)).fetchone()
        if row is not None:
            return row
    if request_ref is not None:
        return conn.execute(
            "SELECT * FROM letter_letters WHERE request_ref=?", (request_ref,)).fetchone()
    return None


def issue(conn, body: dict, role: str | None = None) -> dict:
    """按格号开一封界址查复函并不可变落库；同函号/同请求引用重试返回原函。"""
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400, code="invalid_field")
    ensure_world(conn)
    grid_present, grid_value = _first(body, "grid", "grid_no", "grid_id", "cell",
                                      "cell_no", "格号", "图格")
    if not grid_present:
        raise BusinessError("grid 格号为必填字段（1..32）", 400, code="invalid_field")
    grid_no = normalize_grid(grid_value)

    disp_present, disp_value = _first(
        body, "disposition", "mode", "handling", "option", "disposition_type",
        "temporary_disposition", "处置", "处置方式", "临时处置")
    disposition = normalize_disposition(disp_value if disp_present else None)
    requested = disposition if disp_present else None

    _, client_no = _first(body, "letter_no", "letter_ref", "letter_number", "number",
                          "函号", "letter")
    _, client_ref = _first(body, "request_ref", "client_ref", "client_letter_no",
                           "dedup_key", "idempotency_ref")
    if client_no is not None:
        client_no = _norm_text(client_no) or None
    if client_ref is not None:
        client_ref = _norm_text(client_ref) or None

    existing = _find_letter_row(conn, letter_no=client_no, request_ref=client_ref)
    if existing is not None:
        letter = _stored_letter(conn, existing)
        letter["replayed"] = True
        return letter

    if client_no:
        letter_no = client_no
    else:
        seq = _next_sequence(conn, f"letter:grid:{grid_no}")
        letter_no = f"JZCF-G{grid_no:02d}-{seq:03d}"

    letter = build_letter(conn, grid_no, disposition, letter_no=letter_no,
                          requested_disposition=requested)
    conclusion = canonical_json(letter)
    conn.execute(
        "INSERT INTO letter_letters "
        "(letter_no, grid_no, disposition, disposition_label, requested_disposition, "
        " as_of_seq, snapshot_digest, ruling_ref, conclusion, request_ref) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (letter_no, grid_no, letter["disposition"], letter["disposition_label"],
         requested, letter["as_of_seq"], letter["snapshot_digest"],
         (letter["ruling"] or {}).get("ruling_ref"), conclusion, client_ref or client_no),
    )
    for citation in letter["citations"]:
        conn.execute(
            "INSERT INTO letter_citations "
            "(letter_no, grid_no, parcel_kind, citation_role, order_ref, verdict, "
            " verdict_code) VALUES (?,?,?,?,?,?,?)",
            (letter_no, grid_no, citation["parcel_kind"], citation["citation_role"],
             citation["order_ref"], citation["verdict"], citation["verdict_code"]),
        )
    row = conn.execute(
        "SELECT created_at FROM letter_letters WHERE letter_no=?", (letter_no,)).fetchone()
    letter["created_at"] = row["created_at"]
    letter["replayed"] = False
    return letter


def preview(conn, body: dict, role: str | None = None) -> dict:
    """只组装、不落库的查复结果（用于先看结论再签函）。"""
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400, code="invalid_field")
    ensure_world(conn)
    _, grid_value = _first(body, "grid", "grid_no", "grid_id", "cell", "cell_no", "格号")
    grid_no = normalize_grid(grid_value)
    disp_present, disp_value = _first(
        body, "disposition", "mode", "handling", "option", "处置方式", "临时处置")
    disposition = normalize_disposition(disp_value if disp_present else None)
    letter = build_letter(conn, grid_no, disposition,
                          letter_no=f"PREVIEW-G{grid_no:02d}",
                          requested_disposition=disposition if disp_present else None)
    letter["status"] = "preview"
    letter["persisted"] = False
    return letter


def inspect(conn, body: dict, role: str | None = None) -> dict:
    """凭函号取回当时签发的原函（结论与引用单号均为签发时点快照）。"""
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400, code="invalid_field")
    found, key = _first(body, "letter_no", "letter_ref", "ref", "letter_number",
                         "number", "函号")
    if not found or not _norm_text(key):
        raise BusinessError("letter_no 函号为必填字段", 400, code="invalid_field")
    key = _norm_text(key)
    row = _find_letter_row(conn, letter_no=key, request_ref=key)
    if row is None:
        raise BusinessError(f"查无此函: {key}", 404, code="letter_not_found")
    letter = _stored_letter(conn, row)
    letter["replayed"] = True
    return letter


def list_letters(conn, body: dict, role: str | None = None) -> dict:
    maximum = 25
    if "limit" in body and body["limit"] is not None:
        value = body["limit"]
        if type(value) is not int or not 1 <= value <= 100:
            raise BusinessError("limit 须为 1..100 的整数", 400, code="invalid_field")
        maximum = value
    grid_no = None
    if any(name in body and body[name] is not None for name in ("grid", "grid_no", "格号")):
        _, raw = _first(body, "grid", "grid_no", "格号")
        grid_no = normalize_grid(raw)
    after = body.get("after") or body.get("after_letter_no")
    clauses, params = [], []
    if grid_no is not None:
        clauses.append("grid_no=?")
        params.append(grid_no)
    if after:
        clauses.append("letter_no>?")
        params.append(_norm_text(after))
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = conn.execute(
        f"SELECT COUNT(*) AS n FROM letter_letters{where}", params).fetchone()["n"]
    rows = conn.execute(
        f"SELECT letter_no, grid_no, disposition, disposition_label, as_of_seq, "
        f"ruling_ref, created_at FROM letter_letters{where} "
        f"ORDER BY letter_no ASC LIMIT ?", (*params, maximum + 1)).fetchall()
    page = [dict(r) for r in rows[:maximum]]
    return {
        "letters": page,
        "total": total,
        "after": page[-1]["letter_no"] if len(rows) > maximum and page else None,
        "limit": maximum,
    }


def map_lookup(conn, body: dict, role: str | None = None) -> dict:
    """查图：返回各格图幅索引命中的宗；题面中 32 宗乙全部 missing。"""
    has_grid = any(name in body and body[name] is not None
                   for name in ("grid", "grid_no", "grid_id", "cell", "格号"))
    if not has_grid:
        rows = conn.execute(
            "SELECT grid_no, kind, parcel_ref, map_found FROM letter_parcels "
            "ORDER BY grid_no, kind").fetchall()
        by_grid: dict[int, dict] = {}
        for row in rows:
            item = by_grid.setdefault(row["grid_no"], {
                "grid_no": row["grid_no"], "mapped_kinds": [], "missing_kinds": [],
                "parcels": []})
            item["parcels"].append({"kind": row["kind"], "party": PARTY[row["kind"]],
                                    "parcel_ref": row["parcel_ref"],
                                    "map_found": bool(row["map_found"])})
            (item["mapped_kinds"] if row["map_found"] else item["missing_kinds"]).append(
                row["kind"])
        grids = [by_grid[n] for n in sorted(by_grid)]
        return {
            "status": "map_checked",
            "index": MAP_INDEX,
            "grid_count": len(grids),
            "b_parcels_missing": sum("B" in g["missing_kinds"] for g in grids),
            "grids": grids,
        }
    _, raw = _first(body, "grid", "grid_no", "grid_id", "cell", "格号")
    grid_no = normalize_grid(raw)
    state = _load_state(conn, grid_no)
    parcels = []
    mapped, missing = [], []
    for kind in KINDS:
        row = state["parcels"][kind]
        found = bool(row["map_found"])
        parcels.append({"kind": kind, "party": PARTY[kind],
                        "parcel_ref": row["parcel_ref"], "map_found": found})
        (mapped if found else missing).append(kind)
    return {"status": "map_checked", "index": MAP_INDEX, "grid_no": grid_no,
            "grid_label": grid_identity(grid_no)["grid_label"],
            "mapped_kinds": mapped, "missing_kinds": missing, "parcels": parcels}


def arbitrate(conn, body: dict, role: str | None = None) -> dict:
    """登记终裁：为某格丙宗的两张争议单指定最终胜单；只影响之后的新函。"""
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400, code="invalid_field")
    ensure_world(conn)
    _, grid_value = _first(body, "grid", "grid_no", "grid_id", "cell", "格号")
    grid_no = normalize_grid(grid_value)
    state = _load_state(conn, grid_no)
    c_rows = {r["ticket_role"]: r for r in state["orders"]["C"]}
    withdraw_ref = c_rows["c_withdraw"]["order_ref"]
    keep_ref = c_rows["c_keep"]["order_ref"]

    _, ruling_ref_value = _first(body, "ruling_ref", "ref", "ruling_no",
                                 "arbitration_ref", "终裁号")
    if ruling_ref_value is not None and _norm_text(ruling_ref_value):
        ruling_ref = _norm_text(ruling_ref_value)
        existing = conn.execute(
            "SELECT * FROM letter_rulings WHERE ruling_ref=?", (ruling_ref,)).fetchone()
        if existing is not None:
            return {"status": "ruled", "replayed": True, "ruling": _ruling_view(existing),
                    "grid_no": grid_no, "winner_order_ref": existing["winner_order_ref"],
                    "verdict": existing["verdict"], "verdict_code": existing["verdict_code"],
                    "boundary_given": existing["winner_kind"] == "c_keep",
                    "next_letter_follows": True}
    else:
        ruling_ref = f"ZR-G{grid_no:02d}-{_next_sequence(conn, f'ruling:grid:{grid_no}'):03d}"

    winner_kind = None
    _, explicit_ref = _first(body, "winner_order_ref", "order_ref", "winner",
                             "winning_order_ref", "winner_order")
    if explicit_ref is not None and _norm_text(explicit_ref):
        candidate = _norm_text(explicit_ref)
        if candidate == withdraw_ref:
            winner_kind = "c_withdraw"
        elif candidate == keep_ref:
            winner_kind = "c_keep"
        else:
            # 也允许直接传“准撤/留界”这类结论串。
            winner_kind = normalize_ruling_choice(candidate)
    if winner_kind is None:
        _, verdict_value = _first(body, "verdict", "decision", "ruling", "result",
                                  "终裁结论", "终裁")
        if verdict_value is None:
            raise BusinessError(
                "终裁须用 winner_order_ref 指定准撤单/留界单，或用 verdict 指定“准撤/留界”",
                400, code="invalid_field")
        winner_kind = normalize_ruling_choice(verdict_value)

    if winner_kind == "c_withdraw":
        winner_ref, verdict, code = withdraw_ref, VERDICT_C_WITHDRAW[0], VERDICT_C_WITHDRAW[1]
    else:
        winner_ref, verdict, code = keep_ref, VERDICT_C_KEEP[0], VERDICT_C_KEEP[1]

    conn.execute(
        "INSERT INTO letter_clock(name, seq) VALUES('world', 1) "
        "ON CONFLICT(name) DO UPDATE SET seq=seq+1")
    seq_row = conn.execute("SELECT seq FROM letter_clock WHERE name='world'").fetchone()
    recorded_seq = seq_row["seq"]
    note = _norm_text(body.get("note") or body.get("reason") or "")[:400]
    conn.execute(
        "INSERT INTO letter_rulings "
        "(ruling_ref, grid_no, winner_order_ref, winner_kind, verdict, verdict_code, "
        " recorded_seq, note) VALUES (?,?,?,?,?,?,?,?)",
        (ruling_ref, grid_no, winner_ref, winner_kind, verdict, code, recorded_seq, note),
    )
    row = conn.execute(
        "SELECT * FROM letter_rulings WHERE ruling_ref=?", (ruling_ref,)).fetchone()
    ruling = _ruling_view(row)
    return {
        "status": "ruled",
        "replayed": False,
        "ruling": ruling,
        "grid_no": grid_no,
        "winner_order_ref": winner_ref,
        "winner_kind": winner_kind,
        "verdict": verdict,
        "verdict_code": code,
        "boundary_given": winner_kind == "c_keep",
        "next_letter_follows": True,
        "note": note,
    }


def demo_replay(conn) -> dict:
    """在一次性库内重放题面：32 函 → 一格终裁晚到 → 新函照终裁、原函不变。"""
    world = install(conn)
    timings_ms: list[float] = []
    import time
    letters = []
    for n in range(1, GRID_COUNT + 1):
        start = time.perf_counter()
        letter = issue(conn, {"grid": n, "disposition": "continue_old_boundary"}, "operator")
        timings_ms.append((time.perf_counter() - start) * 1000)
        letters.append(letter["letter_no"])
    first = inspect(conn, {"letter_no": letters[0]}, "viewer")
    ruling = arbitrate(conn, {"grid": 1, "verdict": "留界",
                              "ruling_ref": "ZR-DEMO-G01"}, "admin")
    new_letter = issue(conn, {"grid": 1, "disposition": "withhold_old_boundary"}, "operator")
    original_after = inspect(conn, {"letter_no": letters[0]}, "viewer")
    return {
        "world": {"grid_count": world["grid_count"], "order_count": world["order_count"]},
        "letters_issued": len(letters),
        "slo_8ms": {"within_8ms": sum(t < 8.0 for t in timings_ms),
                    "total": len(timings_ms),
                    "max_ms": round(max(timings_ms), 3),
                    "p99_ms": round(sorted(timings_ms)[int(0.99 * (len(timings_ms) - 1))], 3)},
        "first_letter_no": letters[0],
        "first_c_conclusion": first["parcels_by_kind"]["C"]["boundary_given"],
        "ruling": ruling["ruling"]["ruling_ref"],
        "new_letter_no": new_letter["letter_no"],
        "new_c_conclusion": new_letter["parcels_by_kind"]["C"]["boundary_given"],
        "original_unchanged": (
            original_after["snapshot_digest"] == first["snapshot_digest"]
            and original_after["parcels_by_kind"]["C"]["boundary_given"]
            == first["parcels_by_kind"]["C"]["boundary_given"]
            and original_after["cited_orders"] == first["cited_orders"]),
        "original_cited_orders": original_after["cited_orders"],
    }


# ---------------------------------------------------------------------------
# 命名兼容别名：同一实现暴露题面/参考实现可能使用的多种函数名。
# ---------------------------------------------------------------------------
issue_letter = issue
create_letter = issue
sign_letter = issue
open_letter = issue
reply_grid = issue
grid_reply = issue
query_grid_letter = issue

inspect_letter = inspect
get_letter = inspect
read_letter = inspect
lookup_letter = inspect
letter_by_no = inspect

record_ruling = arbitrate
submit_ruling = arbitrate
adjudicate = arbitrate
finalize_ruling = arbitrate
register_ruling = arbitrate

seed_world = install
seed_letter_world = install
setup_world = install
load_world = install
init_world = install

check_map = map_lookup
map_check = map_lookup

# 更短的裸函数名兼容。
reply = issue
query = issue
get_letter_record = inspect
list_replies = list_letters
