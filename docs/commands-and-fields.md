# 请求字段和参照关系

- `survey` 读取 region, scale，关联 无外部记录。示例请求 `{"ref": "survey-qing-1", "region": "南圩", "scale": 5000}`。
- `sheet` 读取 grid, survey_key, area，关联 surveys。示例请求 `{"ref": "grid-18", "grid": "G18", "survey_key": "survey-qing-1", "area": 240, "surveys": "survey-qing-1"}`。
- `parcel` 读取 parcel_no, sheet_key, vertices，关联 sheets。示例请求 `{"ref": "parcel-77", "parcel_no": "Q-77", "sheet_key": "grid-18", "vertices": 6, "sheets": "grid-18"}`。
- `change` 读取 parcel_key, reason, approved，关联 parcels。示例请求 `{"ref": "change-77", "parcel_key": "parcel-77", "reason": "道路改线", "approved": true, "parcels": "parcel-77"}`。
- `snapshot` 读取 change_key, generation, active，关联 changes。示例请求 `{"ref": "snap-18", "change_key": "change-77", "generation": 2, "active": true, "changes": "change-77"}`。
- `issue-boundary-letter` 读取 grid（1..32，接受 `G01`/`第1格`）、disposition（`continue_old_boundary` 沿用旧界[默认] / `withhold_old_boundary` 暂扣旧界）、可选 letter_no。示例请求 `{"grid": 1, "disposition": "沿用旧界"}`，返回 `letter_no`（如 `JZCF-G01-001`）、`parcels_by_kind`（甲不出界址、乙照常出旧界、丙写明给不给界址及两张争议单号）、`cited_orders`、`snapshot_digest`。
- `inspect-boundary-letter` 读取 letter_no，返回签发时点原函与当时引用的单号。示例请求 `{"letter_no": "JZCF-G01-001"}`。
- `record-final-ruling`（admin）读取 grid 与 verdict（`准撤`/`留界`）或 winner_order_ref，可选 ruling_ref；终裁只影响之后的新函。示例请求 `{"grid": 1, "verdict": "准撤", "ruling_ref": "ZR-G01-001"}`。
- `check-grid-map` 读取可选 grid；不带 grid 时返回 32 格查图结果，乙宗 missing 计数为 32。
- 上述命令均有兼容别名（`issue-letter`、`reply-letter`、`grid-reply`、`arbitrate`、`map-lookup`、`seed-letter-world` 等），完整清单见 `python3 -m app commands --role operator` 与 [docs/letters.md](letters.md)。
