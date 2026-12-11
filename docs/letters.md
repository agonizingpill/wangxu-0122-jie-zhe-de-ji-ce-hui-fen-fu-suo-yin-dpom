# 界址查复函 · 32 图格 × 甲乙丙

乡所按图格开具界址查复函。题面世界固定为 **32 格，每格甲、乙、丙三宗**，由
`domain.letters.install(conn)` 幂等装载（`python3 -m app letters`，`app api`
启动时也会自动装载；直接调用开函命令时若库为空会自动补装）。

## 题面规则在函上的落点

| 宗地 | 批复/查图事实 | 函上结论 |
|---|---|---|
| 甲 | 变更单批“准予撤测”（`letter-order-Gnn-A`） | `boundary_given=false`，`boundary=null`，只引甲单 |
| 乙 | 变更单批“不予撤测”（`letter-order-Gnn-B`）；查图 32 宗乙全部无图（`map_found=0`） | `boundary_given=true`，照常出界址；界址取自旧界登记 `old-boundary-Gnn-B`（6 个顶点），并在 `map_lookup` 中标明查图未命中 |
| 丙 | 两张同日（`2026-12-09`）同级批复：准撤单 `letter-order-Gnn-C-withdraw`、留界单 `letter-order-Gnn-C-keep` | `disputed_orders` 逐张列出两张单号与结论；`boundary_given` 由本次临时处置或终裁决定 |

两种临时处置都有签发依据：

- `disposition="continue_old_boundary"`（`沿用旧界`，缺省）：给丙旧界界址，
  `basis_order_ref` 指向**留界单**，可当天办相邻宗地接界；
- `disposition="withhold_old_boundary"`（`暂扣旧界`）：不给丙界址，
  `basis_order_ref` 指向**准撤单**，避免持争议界线办手续。

格号接受 `1..32` 整数、`"1"`、`"G1"`/`"G01"`、`"第1格"` 与中文数字；
处置字段兼容 `mode`/`handling`/`option`/`处置方式` 以及中英文别名
（`use-old-boundary`、`suspend_old`、`沿用旧界`、`暂扣旧界`、`留界`、`准撤` 等）。

## 命令

| 命令（含兼容别名） | 角色 | 关键字段 | 结果 |
|---|---|---|---|
| `issue-boundary-letter`（`issue-letter`、`boundary-letter`、`reply-letter`、`grid-reply`、`query-grid`、`chafu`、`界址查复函` 等） | operator/admin | `grid`、`disposition`（可选）、`letter_no`/`request_ref`（重试去重） | 完整函件：`letter_no`（函号 `JZCF-Gnn-ttt`）、`parcels`/`parcels_by_kind`、`cited_orders`、`snapshot_digest`、`letter_text` |
| `inspect-boundary-letter`（`inspect-letter`、`get-letter`、`lookup-letter`） | 全部 | `letter_no`（或 `ref`/`函号`） | 签发时点的原函快照与当时引用单号 |
| `list-boundary-letters`（`list-letters`） | 全部 | `grid`、`after`、`limit` | 函号分页列表 |
| `check-grid-map`（`map-lookup`） | 全部 | `grid`（可空） | 各格图幅命中/缺失宗；全量时 `b_parcels_missing=32` |
| `preview-boundary-letter` | 全部 | `grid`、`disposition` | 只组装不落库的预演函 |
| `record-final-ruling`（`arbitrate`、`final-ruling`、`zhongcai`） | admin | `grid`、`verdict`（`准撤`/`留界`）或 `winner_order_ref`、`ruling_ref`（可选） | 终裁记录与“下一张函的丙宗结论” |
| `seed-letter-world`（`install-letters`、`setup-letter-world`） | operator/admin | 无 | 幂等装载题面世界与单号区间 |

HTTP 侧仍走 `POST /session` 取 token 后 `POST /commands/<命令>`；签发命令支持
`Idempotency-Key`，同键同体重放同一函号，同键不同体返回 409。

## 并发与时点一致性

- 所有命令在 `runtime.dispatch` 的 `BEGIN IMMEDIATE` 事务内执行；签函读取的
  批复行、旧界顶点与最新终裁处于同一事务快照。
- 每封函固化 `as_of_seq`（`letter_clock` 水位）与 `snapshot_digest`
  （对引用的全部批复、旧界与终裁求 SHA-256），函内界址与批复必然对得上同一时点。
- 终裁只追加到 `letter_rulings` 并推进水位；**已签发的函只追加、不更新**
  （`letter_letters` 无更新路径，`letter_citations` 留存函号→单号映射）。
- 终裁晚到后，下一张新函检测到该格最新终裁，`disposition=final_ruling`：
  准撤 → 丙不给界址；留界 → 丙给旧界。请求里的临时处置不再覆盖终裁。
- 原函断线重试：带同一 `Idempotency-Key` 由 `service_replies` 原样回放；
  或在体里带原 `letter_no`，处理器直接返回落库原函（`replayed=true`），
  结论与引用单号不变；凭函号 `inspect-boundary-letter` 始终可查当时单号。

## 性能

开函路径只走索引查找与小表写入。`tests/test_boundary_letters.py` 的 SLO 用例
在单个写事务内连开 32 函并按处理器边界计时，断言 **至少 31 格 < 8 ms**
（本机典型每函 0.2–2 ms）。号段由 `letter_sequences` 在写事务内取号，
并发签发不重号；并发用例以 20 线程混跑签函与终裁并逐封复核自洽性。

## 持久化

表结构见 `domain/migrations/060_boundary_letters.sql`，随既有迁移机制在
SQLite（WAL、外键）上自动应用；与既有 `surveys/sheets/parcels/changes/snapshots`
表互不耦合，`python3 -m app seed` 会同时装载 desk 示例与本题面世界。
