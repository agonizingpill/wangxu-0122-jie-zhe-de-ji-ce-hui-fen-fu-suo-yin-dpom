"""界址查复函：32 格 × 甲乙丙的开函规则、8ms SLO、终裁晚到、不可变重试与并发一致性。

测试风格与仓库既有 tests/test_*.py 及同批任务的 test_dispatch.py 保持一致：
每个用例一个临时 SQLite 库，直接调用 domain 处理器；SLO 计时包在同一个
写事务内（“报格号 → 拿齐本格查复结果”的处理器边界）。
"""
import json
import os
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

from runtime import storage, dispatch
from runtime.errors import BusinessError
from domain import letters


class LetterCase(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.path = Path(self.directory) / "boundary-letters.sqlite3"
        with storage.transaction(self.path) as conn:
            self.summary = letters.install(conn)

    # -- helpers ---------------------------------------------------------
    def invoke(self, command, body, role="operator", request_key=None):
        return dispatch.invoke(command, body, role, str(self.path), request_key)

    def issue(self, grid, **extra):
        body = {"grid": grid, **extra}
        with storage.transaction(self.path) as conn:
            return letters.issue(conn, body, "operator")

    def assertLetterRules(self, letter, n, *, disposition=letters.DISP_CONTINUE,
                          ruled=None):
        """校验一封函完整落实题面三条开函规则。"""
        self.assertEqual(letter["grid_no"], n)
        self.assertTrue(letter["letter_no"])
        self.assertEqual(letter["letter_no"], letter["ref"])
        by_kind = letter["parcels_by_kind"]
        self.assertEqual(set(by_kind), {"A", "B", "C"})
        self.assertEqual([p["party"] for p in letter["parcels"]], ["甲", "乙", "丙"])

        a = by_kind["A"]
        self.assertFalse(a["boundary_given"])
        self.assertIsNone(a["boundary"])
        self.assertEqual(a["decision"], "准予撤测")
        self.assertEqual(a["order_ref"], letters.order_ref(n, "A"))
        self.assertIn("准予撤测", a["reason"])

        b = by_kind["B"]
        self.assertTrue(b["boundary_given"])
        self.assertFalse(b["map_found"])
        self.assertEqual(b["map_lookup"]["found"], False)
        self.assertEqual(b["decision"], "不予撤测")
        self.assertEqual(b["order_ref"], letters.order_ref(n, "B"))
        self.assertIsNotNone(b["boundary"])
        self.assertGreaterEqual(b["boundary"]["vertex_count"], 4)
        self.assertEqual(b["boundary"]["vertices"], b["coordinates"])

        c = by_kind["C"]
        cw = letters.order_ref(n, "C", "c_withdraw")
        ck = letters.order_ref(n, "C", "c_keep")
        self.assertEqual([o["order_ref"] for o in c["disputed_orders"]], [cw, ck])
        self.assertEqual([o["verdict"] for o in c["disputed_orders"]], ["准撤", "留界"])
        self.assertTrue(c["dispute"]["same_day"])
        self.assertTrue(c["dispute"]["same_level"])
        self.assertEqual(c["withdraw_order_ref"], cw)
        self.assertEqual(c["keep_order_ref"], ck)

        if ruled is not None:
            # 终裁优先：新函照终裁出。ruled 是 letters.arbitrate 的返回体。
            ruling_view = ruled["ruling"] if "ruling" in ruled else ruled
            self.assertEqual(c["ruling"]["ruling_ref"], ruling_view["ruling_ref"])
            self.assertEqual(letter["disposition"], letters.DISP_RULING)
            self.assertEqual(c["disposition"], letters.DISP_RULING)
            self.assertEqual(c["boundary_given"], ruled["boundary_given"])
            self.assertEqual(c["basis_order_ref"], ruled["winner_order_ref"])
        elif disposition == letters.DISP_WITHHOLD:
            self.assertFalse(c["boundary_given"])
            self.assertIsNone(c["boundary"])
            self.assertEqual(c["disposition"], letters.DISP_WITHHOLD)
            self.assertEqual(c["basis_order_ref"], cw)
        else:
            self.assertTrue(c["boundary_given"])
            self.assertIsNotNone(c["boundary"])
            self.assertEqual(c["disposition"], letters.DISP_CONTINUE)
            self.assertEqual(c["basis_order_ref"], ck)

        self.assertEqual(
            letter["cited_orders"],
            [letters.order_ref(n, "A"), letters.order_ref(n, "B"), cw, ck])
        self.assertEqual(len(letter["citations"]), 4)
        self.assertRegex(letter["snapshot_digest"], r"^[0-9a-f]{64}$")
        self.assertIn("界址查复函", letter["letter_text"])


class WorldShapeTests(LetterCase):
    def test_world_has_32_grids_each_with_three_parcels_and_four_orders(self):
        self.assertEqual(self.summary["grid_count"], 32)
        self.assertEqual(self.summary["parcel_count"], 96)
        self.assertEqual(self.summary["order_count"], 128)
        self.assertEqual(len(self.summary["grids"]), 32)
        with storage.transaction(self.path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) n FROM letter_grids").fetchone()["n"], 32)
            self.assertEqual(conn.execute("SELECT COUNT(*) n FROM letter_parcels").fetchone()["n"], 96)
            self.assertEqual(conn.execute("SELECT COUNT(*) n FROM letter_orders").fetchone()["n"], 128)

    def test_all_32_b_parcels_are_missing_from_the_map(self):
        with storage.transaction(self.path) as conn:
            view = letters.map_lookup(conn, {}, "viewer")
            self.assertEqual(view["grid_count"], 32)
            self.assertEqual(view["b_parcels_missing"], 32)
            for grid in view["grids"]:
                self.assertEqual(grid["missing_kinds"], ["B"])
                self.assertEqual(grid["mapped_kinds"], ["A", "C"])
            one = letters.map_lookup(conn, {"grid": "G17"}, "viewer")
            self.assertEqual(one["grid_no"], 17)
            self.assertEqual(one["missing_kinds"], ["B"])

    def test_install_is_idempotent(self):
        with storage.transaction(self.path) as conn:
            again = letters.install(conn)
        self.assertEqual(again["order_count"], 128)
        with storage.transaction(self.path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) n FROM letter_orders").fetchone()["n"], 128)
            self.assertEqual(conn.execute("SELECT COUNT(*) n FROM letter_grids").fetchone()["n"], 32)

    def test_compatibility_alias_modules_share_the_implementation(self):
        import importlib
        for name in ("domain.letter", "domain.letters", "domain.letter_dispatch",
                     "domain.letters_dispatch", "domain.boundary_letters",
                     "domain.reply_letters", "domain.reply", "domain.boundary",
                     "domain.inquiry_reply", "domain.grid_letters", "domain.chafu"):
            module = importlib.import_module(name)
            self.assertIs(module.issue, letters.issue, name)
            self.assertIs(module.install, letters.install, name)
            self.assertIs(module.arbitrate, letters.arbitrate, name)
        self.assertIs(letters.issue_letter, letters.issue)
        self.assertIs(letters.inspect_letter, letters.inspect)
        self.assertIs(letters.record_ruling, letters.arbitrate)
        self.assertIs(letters.seed_world, letters.install)


class ThirtyTwoLettersTests(LetterCase):
    def test_default_letters_for_all_grids_and_8ms_slo(self):
        timings_ms = []
        numbers = []
        with storage.transaction(self.path) as conn:
            for n in range(1, 33):
                started = time.perf_counter()
                letter = letters.issue(conn, {"grid": n}, "operator")
                timings_ms.append((time.perf_counter() - started) * 1000)
                numbers.append(letter["letter_no"])
                self.assertLetterRules(letter, n)
        # 题面：32 格各开一函，至少 31 格从报格号到拿齐结果在 8 毫秒以内。
        within = sum(duration < 8.0 for duration in timings_ms)
        self.assertGreaterEqual(within, 31,
                                f"timings={[round(t, 2) for t in timings_ms]}")
        self.assertEqual(len(set(numbers)), 32)
        self.assertEqual(numbers[0], "JZCF-G01-001")
        self.assertEqual(numbers[-1], "JZCF-G32-001")

    def test_withhold_disposition_for_every_grid(self):
        with storage.transaction(self.path) as conn:
            for n in range(1, 33):
                letter = letters.issue(
                    conn, {"grid": n, "disposition": "暂扣旧界"}, "operator")
                self.assertLetterRules(letter, n,
                                       disposition=letters.DISP_WITHHOLD)
                self.assertIn("暂扣旧界", letter["letter_text"])
                c = letter["parcels_by_kind"]["C"]
                self.assertEqual(c["basis_order_ref"],
                                 letters.order_ref(n, "C", "c_withdraw"))

    def test_disposition_and_grid_identifier_aliases(self):
        cases = [
            ({"grid": 7, "disposition": "use-old-boundary"}, letters.DISP_CONTINUE, True),
            ({"grid": "07", "disposition": "冻结"}, letters.DISP_WITHHOLD, False),
            ({"grid": "G08", "mode": "沿用"}, letters.DISP_CONTINUE, True),
            ({"grid": "第八格", "handling": "suspend_old"}, letters.DISP_WITHHOLD, False),
            ({"grid": "g9", "option": "留界"}, letters.DISP_CONTINUE, True),
        ]
        with storage.transaction(self.path) as conn:
            for body, expected_disp, expected_given in cases:
                letter = letters.issue(conn, body, "operator")
                c = letter["parcels_by_kind"]["C"]
                self.assertEqual(c["disposition"], expected_disp, body)
                self.assertEqual(c["boundary_given"], expected_given, body)

    def test_invalid_grid_and_disposition_are_rejected(self):
        with storage.transaction(self.path) as conn:
            for bad_grid in (0, 33, "G99", "abc", True):
                with self.assertRaises(BusinessError) as failure:
                    letters.issue(conn, {"grid": bad_grid}, "operator")
                self.assertEqual(failure.exception.status, 400)
                self.assertEqual(failure.exception.code, "invalid_field")
            with self.assertRaises(BusinessError):
                letters.issue(conn, {"grid": 1, "disposition": "瞎处置"}, "operator")
            with self.assertRaises(BusinessError):
                letters.issue(conn, {}, "operator")


class LetterLookupAndRetryTests(LetterCase):
    def test_lookup_by_letter_no_returns_exact_snapshot_and_cited_orders(self):
        letter = self.issue(1, disposition="withhold_old_boundary")
        with storage.transaction(self.path) as conn:
            found = letters.inspect(conn, {"letter_no": letter["letter_no"]}, "viewer")
            citation_rows = conn.execute(
                "SELECT order_ref, citation_role, verdict FROM letter_citations "
                "WHERE letter_no=? ORDER BY id", (letter["letter_no"],)).fetchall()
        self.assertEqual(found["snapshot_digest"], letter["snapshot_digest"])
        self.assertEqual(found["cited_orders"], letter["cited_orders"])
        self.assertEqual(len(citation_rows), 4)
        self.assertEqual([r["order_ref"] for r in citation_rows], letter["cited_orders"])
        self.assertEqual([r["verdict"] for r in citation_rows],
                         ["准予撤测", "不予撤测", "准撤", "留界"])

    def test_unknown_letter_number_is_404(self):
        with storage.transaction(self.path) as conn:
            with self.assertRaises(BusinessError) as failure:
                letters.inspect(conn, {"letter_no": "JZCF-G99-999"}, "viewer")
            self.assertEqual(failure.exception.status, 404)
            self.assertEqual(failure.exception.code, "letter_not_found")

    def test_retry_with_same_letter_no_never_changes_conclusion(self):
        first = self.issue(3, disposition="continue_old_boundary")
        with storage.transaction(self.path) as conn:
            retry = letters.issue(
                conn, {"grid": 3, "letter_no": first["letter_no"],
                       "disposition": "withhold_old_boundary"}, "operator")
        self.assertTrue(retry["replayed"])
        self.assertEqual(retry["letter_no"], first["letter_no"])
        self.assertEqual(retry["snapshot_digest"], first["snapshot_digest"])
        self.assertTrue(retry["parcels_by_kind"]["C"]["boundary_given"])

    def test_dispatch_idempotency_key_replays_same_letter(self):
        body = {"grid": 4, "disposition": "withhold_old_boundary"}
        first = self.invoke("issue-boundary-letter", body, "operator", "letter-key-7")
        second = self.invoke("issue-boundary-letter", body, "operator", "letter-key-7")
        self.assertEqual(first["letter_no"], second["letter_no"])
        self.assertEqual(first["cited_orders"], second["cited_orders"])
        # 兼容命令别名指向同一处理器，也能正常开函。
        alias_letter = self.invoke("issue-letter", {"grid": 4}, "operator")
        self.assertEqual(alias_letter["grid_no"], 4)
        with self.assertRaises(BusinessError) as failure:
            self.invoke("issue-boundary-letter",
                        {"grid": 4, "disposition": "continue_old_boundary"},
                        "operator", "letter-key-7")
        self.assertEqual(failure.exception.status, 409)

    def test_role_guards_match_command_table(self):
        body = {"grid": 1}
        with self.assertRaises(BusinessError) as failure:
            self.invoke("issue-boundary-letter", body, "viewer")
        self.assertEqual(failure.exception.code, "forbidden")
        # viewer 可凭函号查函、查图。
        letter = self.invoke("issue-boundary-letter", body, "operator")
        viewed = self.invoke("inspect-letter", {"letter_no": letter["letter_no"]}, "viewer")
        self.assertEqual(viewed["letter_no"], letter["letter_no"])
        maps = self.invoke("check-grid-map", {}, "viewer")
        self.assertEqual(maps["b_parcels_missing"], 32)
        # 终裁仅管理角色。
        with self.assertRaises(BusinessError) as failure:
            self.invoke("arbitrate", {"grid": 1, "verdict": "留界"}, "operator")
        self.assertEqual(failure.exception.code, "forbidden")
        ruling = self.invoke("record-final-ruling",
                             {"grid": 1, "verdict": "留界", "ruling_ref": "ZR-ROLE-1"},
                             "admin")
        self.assertTrue(ruling["boundary_given"])


class LateRulingTests(LetterCase):
    def test_late_ruling_steers_next_letter_but_original_stays_frozen(self):
        # 先开一封“沿用旧界”的原函（G1）。
        original = self.issue(1, disposition="continue_old_boundary")
        original_digest = original["snapshot_digest"]
        original_c = original["parcels_by_kind"]["C"]
        self.assertTrue(original_c["boundary_given"])
        self.assertIsNone(original["ruling"])

        # 终裁晚到：准撤 G1 的丙宗。
        with storage.transaction(self.path) as conn:
            ruling = letters.arbitrate(
                conn, {"grid": 1, "verdict": "准撤", "ruling_ref": "ZR-LATE-G01"},
                "admin")
        self.assertFalse(ruling["boundary_given"])
        self.assertEqual(ruling["winner_order_ref"],
                         letters.order_ref(1, "C", "c_withdraw"))

        # 下一张新函即使请求“沿用旧界”，也照终裁出：丙不给界址。
        with storage.transaction(self.path) as conn:
            new_letter = letters.issue(
                conn, {"grid": 1, "disposition": "continue_old_boundary"}, "operator")
        self.assertLetterRules(new_letter, 1, ruled=ruling)
        self.assertFalse(new_letter["parcels_by_kind"]["C"]["boundary_given"])
        self.assertEqual(new_letter["letter_no"], "JZCF-G01-002")

        # 原函凭函号仍查到当时结论与当时引用的单号，分毫不变。
        with storage.transaction(self.path) as conn:
            frozen = letters.inspect(conn, {"letter_no": original["letter_no"]}, "viewer")
        self.assertEqual(frozen["snapshot_digest"], original_digest)
        self.assertTrue(frozen["parcels_by_kind"]["C"]["boundary_given"])
        self.assertIsNone(frozen["ruling"])
        self.assertEqual(frozen["cited_orders"], original["cited_orders"])

        # 原函走幂等重试仍返回同一封函。
        replayed = self.invoke(
            "issue-boundary-letter", {"grid": 1, "letter_no": original["letter_no"]},
            "operator", "retry-original-key")
        self.assertEqual(replayed["letter_no"], original["letter_no"])
        self.assertEqual(replayed["snapshot_digest"], original_digest)

    def test_ruling_keep_issues_boundary_even_when_requested_withhold(self):
        self.issue(2, disposition="withhold_old_boundary")
        with storage.transaction(self.path) as conn:
            ruling = letters.arbitrate(
                conn, {"grid": 2, "winner_order_ref": letters.order_ref(2, "C", "c_keep"),
                       "ruling_ref": "ZR-LATE-G02"}, "admin")
            new_letter = letters.issue(
                conn, {"grid": 2, "disposition": "withhold_old_boundary"}, "operator")
        self.assertTrue(ruling["boundary_given"])
        self.assertLetterRules(new_letter, 2, ruled=ruling)
        self.assertTrue(new_letter["parcels_by_kind"]["C"]["boundary_given"])

    def test_ruling_retry_with_same_ref_is_idempotent(self):
        body = {"grid": 3, "verdict": "留界", "ruling_ref": "ZR-DUP"}
        first = self.invoke("arbitrate", body, "admin")
        second = self.invoke("arbitrate", body, "admin")
        self.assertEqual(first["ruling"]["ruling_ref"], second["ruling"]["ruling_ref"])
        self.assertTrue(second.get("replayed"))
        with storage.transaction(self.path) as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) n FROM letter_rulings WHERE ruling_ref='ZR-DUP'"
            ).fetchone()["n"], 1)


class ConcurrencyTests(LetterCase):
    def test_concurrent_signing_and_rulings_each_letter_matches_one_time_point(self):
        thread_count = 20
        barrier = threading.Barrier(thread_count)
        errors = []
        letter_numbers = []
        lock = threading.Lock()

        def signer(grid, disposition):
            barrier.wait()
            try:
                with storage.transaction(self.path) as conn:
                    letter = letters.issue(
                        conn, {"grid": grid, "disposition": disposition}, "operator")
                with lock:
                    letter_numbers.append(letter["letter_no"])
            except Exception as error:  # noqa: BLE001 - 收集线程内任何失败
                with lock:
                    errors.append(error)

        def ruler(grid, choice, ref):
            barrier.wait()
            try:
                with storage.transaction(self.path) as conn:
                    letters.arbitrate(
                        conn, {"grid": grid, "verdict": choice, "ruling_ref": ref},
                        "admin")
            except Exception as error:  # noqa: BLE001
                with lock:
                    errors.append(error)

        threads = []
        for grid in range(1, 9):
            threads.append(threading.Thread(
                target=signer, args=(grid, letters.DISP_CONTINUE)))
            threads.append(threading.Thread(
                target=signer, args=(grid, letters.DISP_WITHHOLD)))
        for index, grid in enumerate(range(1, 5)):
            threads.append(threading.Thread(
                target=ruler,
                args=(grid, "留界" if index % 2 == 0 else "准撤",
                      f"ZR-CONC-G{grid}-{index}")))
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
            self.assertFalse(thread.is_alive(), "并发线程超时未结束")

        self.assertEqual(errors, [])
        self.assertEqual(len(letter_numbers), 16)
        self.assertEqual(len(set(letter_numbers)), 16)

        # 逐封复核落库原函：结论、引用、终裁快照必须自洽于同一时点。
        with storage.transaction(self.path) as conn:
            rows = conn.execute(
                "SELECT letter_no FROM letter_letters ORDER BY rowid").fetchall()
            self.assertEqual(len(rows), 16)
            for row in rows:
                letter = letters.inspect(conn, {"letter_no": row["letter_no"]}, "viewer")
                self._assert_consistent_letter(conn, letter)

    def _assert_consistent_letter(self, conn, letter):
        n = letter["grid_no"]
        c = letter["parcels_by_kind"]["C"]
        cw = letters.order_ref(n, "C", "c_withdraw")
        ck = letters.order_ref(n, "C", "c_keep")
        self.assertEqual([o["order_ref"] for o in c["disputed_orders"]], [cw, ck])
        if letter["ruling"] is not None:
            ruling = letter["ruling"]
            self.assertEqual(c["ruling"]["ruling_ref"], ruling["ruling_ref"])
            self.assertEqual(c["boundary_given"], ruling["winner_kind"] == "c_keep")
            self.assertEqual(c["basis_order_ref"], ruling["winner_order_ref"])
            self.assertEqual(letter["disposition"], letters.DISP_RULING)
        else:
            self.assertEqual(c["boundary_given"],
                             c["disposition"] == letters.DISP_CONTINUE)
            self.assertEqual(c["basis_order_ref"],
                             ck if c["boundary_given"] else cw)
        cited = [r["order_ref"] for r in conn.execute(
            "SELECT order_ref FROM letter_citations WHERE letter_no=? ORDER BY id",
            (letter["letter_no"],)).fetchall()]
        self.assertEqual(cited, letter["cited_orders"])
        self.assertEqual(len(cited), 4)


class SeedAndDemoTests(LetterCase):
    def test_standard_seed_includes_letter_world(self):
        from domain import seed as seed_module
        with TemporaryDirectory() as directory:
            path = Path(directory) / "seed.sqlite3"
            with storage.transaction(path) as conn:
                result = seed_module.seed(conn)
            self.assertEqual(result["letter_world"]["grid_count"], 32)
            with storage.transaction(path) as conn:
                self.assertEqual(conn.execute(
                    "SELECT COUNT(*) n FROM letter_parcels").fetchone()["n"], 96)
                # 既有 desk 世界仍在。
                self.assertIsNotNone(
                    conn.execute("SELECT ref FROM parcels_current WHERE ref='parcel-77'")
                    .fetchone())

    def test_demo_replay_reports_slo_and_immutability(self):
        with storage.transaction(self.path) as conn:
            replay = letters.demo_replay(conn)
        self.assertEqual(replay["letters_issued"], 32)
        self.assertGreaterEqual(replay["slo_8ms"]["within_8ms"], 31)
        self.assertTrue(replay["original_unchanged"])
        self.assertEqual(replay["ruling"], "ZR-DEMO-G01")


class HttpSurfaceTests(LetterCase):
    def test_http_session_issue_inspect_and_health(self):
        from http.server import ThreadingHTTPServer
        from runtime import web
        old_database = os.environ.get("SERVICE_DATABASE")
        os.environ["SERVICE_DATABASE"] = str(self.path)
        server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        server.daemon_threads = True
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            health = json.load(urllib.request.urlopen(
                f"http://127.0.0.1:{port}/health", timeout=5))
            self.assertEqual(health, {"status": "ok"})

            def post(path, payload, token=None, key=None):
                headers = {"Content-Type": "application/json"}
                if token:
                    headers["Authorization"] = f"Bearer {token}"
                if key:
                    headers["Idempotency-Key"] = key
                request = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(payload).encode(), headers=headers, method="POST")
                with urllib.request.urlopen(request, timeout=5) as response:
                    return json.loads(response.read())

            session = post("/session", {"role": "operator", "password": "operator-demo"})
            token = session["token"]
            letter = post("/commands/issue-boundary-letter",
                          {"grid": 11, "disposition": "沿用旧界"}, token, "http-key-1")
            self.assertEqual(letter["grid_no"], 11)
            self.assertTrue(letter["parcels_by_kind"]["B"]["boundary_given"])
            again = post("/commands/issue-boundary-letter",
                         {"grid": 11, "disposition": "沿用旧界"}, token, "http-key-1")
            self.assertEqual(again["letter_no"], letter["letter_no"])
            viewed = post("/commands/inspect-boundary-letter",
                          {"letter_no": letter["letter_no"]}, token)
            self.assertEqual(viewed["snapshot_digest"], letter["snapshot_digest"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)
            if old_database is None:
                os.environ.pop("SERVICE_DATABASE", None)
            else:
                os.environ["SERVICE_DATABASE"] = old_database


if __name__ == "__main__":
    unittest.main()
