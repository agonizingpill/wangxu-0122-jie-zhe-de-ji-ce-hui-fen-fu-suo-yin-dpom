-- 界址查复函：32 图格 × 甲乙丙三宗的批复、终裁与不可变函件留痕。
-- 由 domain.letters 使用；迁移只建表，确定性题面数据由 letters.install 幂等装载。

CREATE TABLE letter_grids (
    grid_no INTEGER PRIMARY KEY CHECK (grid_no BETWEEN 1 AND 32),
    grid_label TEXT NOT NULL UNIQUE CHECK (length(grid_label) BETWEEN 1 AND 20),
    grid_code TEXT NOT NULL UNIQUE CHECK (length(grid_code) BETWEEN 1 AND 20),
    grid_ref TEXT NOT NULL UNIQUE CHECK (length(grid_ref) BETWEEN 1 AND 80),
    region TEXT NOT NULL DEFAULT '南圩乡' CHECK (length(region) BETWEEN 1 AND 80),
    map_checked INTEGER NOT NULL DEFAULT 1 CHECK (map_checked IN (0, 1))
);

CREATE TABLE letter_parcels (
    parcel_ref TEXT PRIMARY KEY CHECK (length(parcel_ref) BETWEEN 1 AND 80),
    grid_no INTEGER NOT NULL REFERENCES letter_grids(grid_no),
    kind TEXT NOT NULL CHECK (kind IN ('A', 'B', 'C')),
    party TEXT NOT NULL CHECK (party IN ('甲', '乙', '丙')),
    parcel_no TEXT NOT NULL CHECK (length(parcel_no) BETWEEN 1 AND 80),
    old_boundary_ref TEXT NOT NULL CHECK (length(old_boundary_ref) BETWEEN 1 AND 80),
    boundary_vertices TEXT NOT NULL,
    boundary_vertex_count INTEGER NOT NULL CHECK (boundary_vertex_count >= 3),
    map_found INTEGER NOT NULL DEFAULT 1 CHECK (map_found IN (0, 1)),
    UNIQUE (grid_no, kind)
);
CREATE INDEX letter_parcels_grid ON letter_parcels(grid_no);

-- 变更单 / 同日同级批复。C 宗每格两条（准撤、留界），A、B 各一条。
CREATE TABLE letter_orders (
    order_ref TEXT PRIMARY KEY CHECK (length(order_ref) BETWEEN 1 AND 80),
    grid_no INTEGER NOT NULL REFERENCES letter_grids(grid_no),
    kind TEXT NOT NULL CHECK (kind IN ('A', 'B', 'C')),
    ticket_role TEXT NOT NULL CHECK (ticket_role IN ('sole', 'c_withdraw', 'c_keep')),
    doc_title TEXT NOT NULL CHECK (length(doc_title) BETWEEN 1 AND 80),
    verdict TEXT NOT NULL CHECK (length(verdict) BETWEEN 1 AND 40),
    verdict_code TEXT NOT NULL CHECK (length(verdict_code) BETWEEN 1 AND 40),
    approved INTEGER NOT NULL CHECK (approved IN (0, 1)),
    doc_date TEXT NOT NULL CHECK (length(doc_date) BETWEEN 1 AND 20),
    doc_level TEXT NOT NULL CHECK (length(doc_level) BETWEEN 1 AND 80),
    sort_seq INTEGER NOT NULL CHECK (sort_seq > 0),
    UNIQUE (grid_no, kind, ticket_role)
);
CREATE INDEX letter_orders_grid ON letter_orders(grid_no, kind, sort_seq);
CREATE INDEX letter_orders_verdict ON letter_orders(verdict_code);

-- 终裁记录（晚到的最终裁决）。每格 C 宗可有多条，最新一条为准。
CREATE TABLE letter_rulings (
    ruling_ref TEXT PRIMARY KEY CHECK (length(ruling_ref) BETWEEN 1 AND 80),
    grid_no INTEGER NOT NULL REFERENCES letter_grids(grid_no),
    winner_order_ref TEXT NOT NULL REFERENCES letter_orders(order_ref),
    winner_kind TEXT NOT NULL CHECK (winner_kind IN ('c_withdraw', 'c_keep')),
    verdict TEXT NOT NULL CHECK (length(verdict) BETWEEN 1 AND 40),
    verdict_code TEXT NOT NULL CHECK (length(verdict_code) BETWEEN 1 AND 40),
    recorded_seq INTEGER NOT NULL CHECK (recorded_seq >= 0),
    note TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX letter_rulings_grid ON letter_rulings(grid_no, recorded_seq);

-- 单调时点水位：终裁每落一条推进一格，函件记录签发时看到的水位。
CREATE TABLE letter_clock (
    name TEXT PRIMARY KEY,
    seq INTEGER NOT NULL CHECK (seq >= 0)
);

-- 号段序列（每格函号、每格终裁号各自递增），写事务内取号保证不重号。
CREATE TABLE letter_sequences (
    scope TEXT PRIMARY KEY,
    next_value INTEGER NOT NULL CHECK (next_value > 0)
);

-- 已签发的查复函：只追加、不更新、不删除；conclusion 是签发时点的完整快照。
CREATE TABLE letter_letters (
    letter_no TEXT PRIMARY KEY CHECK (length(letter_no) BETWEEN 1 AND 96),
    grid_no INTEGER NOT NULL REFERENCES letter_grids(grid_no),
    disposition TEXT NOT NULL CHECK (disposition IN (
        'continue_old_boundary', 'withhold_old_boundary', 'final_ruling')),
    disposition_label TEXT NOT NULL CHECK (length(disposition_label) BETWEEN 1 AND 40),
    requested_disposition TEXT,
    as_of_seq INTEGER NOT NULL CHECK (as_of_seq >= 0),
    snapshot_digest TEXT NOT NULL CHECK (length(snapshot_digest) = 64),
    ruling_ref TEXT,
    conclusion TEXT NOT NULL,
    request_ref TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX letter_letters_request_ref ON letter_letters(request_ref)
    WHERE request_ref IS NOT NULL;
CREATE INDEX letter_letters_grid ON letter_letters(grid_no);

-- 函号 -> 当时引用的单号（含批复结论），支撑“凭函号查到当时引用的单号”。
CREATE TABLE letter_citations (
    id INTEGER PRIMARY KEY,
    letter_no TEXT NOT NULL REFERENCES letter_letters(letter_no),
    grid_no INTEGER NOT NULL,
    parcel_kind TEXT NOT NULL CHECK (parcel_kind IN ('A', 'B', 'C')),
    citation_role TEXT NOT NULL CHECK (citation_role IN (
        'a_decision', 'b_decision', 'c_disputed_withdraw', 'c_disputed_keep')),
    order_ref TEXT NOT NULL,
    verdict TEXT NOT NULL,
    verdict_code TEXT NOT NULL,
    UNIQUE (letter_no, order_ref)
);
CREATE INDEX letter_citations_letter ON letter_citations(letter_no);
CREATE INDEX letter_citations_order ON letter_citations(order_ref);
