"""Resumable, atomically switched search index and score parity with live search."""
import threading
import time

from domain import catalog, commands, indexing
from domain.seed import SAIL, STAR
from runtime import services, storage
from tests import GalleryCase


def build_to_completion(case):
    for _ in range(50):
        with storage.transaction(case.path) as conn:
            state = commands.worker_once(conn)
        if state["state"] == "active":
            return state
    raise AssertionError("index never became active")


class IndexBuildTests(GalleryCase):
    def test_search_works_before_first_index_and_after_it_activates(self):
        issued = self.pass_([STAR, SAIL])
        form = {"access_pass": issued["access_pass"], "query": "纸星绕环"}
        # No index exists yet: intake, revision and search all proceed normally.
        before = self.call("search.query", form)
        self.assertEqual(before["status"], "found")
        state = build_to_completion(self)
        self.assertEqual(state["registered_works"], 3)
        self.assertIsNone(state["building_version"])
        after = self.call("search.query", form)
        self.assertEqual(after["matches"], before["matches"])

    def test_build_resumes_after_interruption_and_never_serves_half_index(self):
        original = indexing.BATCH_LIMIT
        indexing.BATCH_LIMIT = 1
        try:
            with storage.transaction(self.path) as conn:
                first = commands.worker_once(conn)
            self.assertEqual(first["state"], "building")
            self.assertEqual(first["indexed_works"], 1)
            self.assertIsNone(first["active_version"])
            # An unfinished index must not answer searches: live path is used.
            issued = self.pass_([STAR, SAIL])
            answer = self.call("search.query", {"access_pass": issued["access_pass"], "query": "折帆日记"})
            self.assertEqual(answer["matches"][0]["work"], SAIL)
            with storage.transaction(self.path) as conn:
                self.assertIsNone(indexing.load_active_model(conn, {}))
            # New connections (a restart) continue the same building version.
            states = []
            for _ in range(5):
                with storage.transaction(self.path) as conn:
                    states.append(commands.worker_once(conn))
                if states[-1]["state"] == "active":
                    break
            self.assertEqual(states[-1]["state"], "active")
            self.assertEqual(len({s["building_version"] or states[-1]["active_version"] for s in states[:-1]}), 1)
        finally:
            indexing.BATCH_LIMIT = original

    def test_switch_waits_until_new_build_covers_every_current_edition(self):
        build_to_completion(self)
        # A revised edition registered after opening must be caught before switch.
        self.call("gallery.revise",
                  self.body(work=STAR, expected_revision=1, source_ref="SHEET-DRIFT",
                            invented_title="纸风弧线"), "operator")
        original = indexing.BATCH_LIMIT
        indexing.BATCH_LIMIT = 1
        try:
            with storage.transaction(self.path) as conn:
                building = commands.worker_once(conn)
            self.assertEqual(building["state"], "building")
            self.assertIsNotNone(building["active_version"])  # old index still serves
            with storage.transaction(self.path) as conn:
                versions = conn.execute(
                    "SELECT state,count(*) FROM search_index_versions GROUP BY state").fetchall()
            self.assertEqual({row[0]: row[1] for row in versions}, {"active": 1, "building": 1})
        finally:
            indexing.BATCH_LIMIT = original
        done = build_to_completion(self)
        self.assertEqual(done["indexed_works"], 3)
        with storage.transaction(self.path) as conn:
            states = {row[0]: row[1] for row in conn.execute(
                "SELECT state,count(*) FROM search_index_versions GROUP BY state")}
        self.assertEqual(states, {"active": 1, "superseded": 1})

    def test_revision_during_build_is_reindexed_instead_of_activating_stale(self):
        original = indexing.BATCH_LIMIT
        indexing.BATCH_LIMIT = 1
        try:
            with storage.transaction(self.path) as conn:
                commands.worker_once(conn)  # one entry of version 1
            self.call("gallery.revise",
                      self.body(work=STAR, expected_revision=1, source_ref="SHEET-REBUILT",
                                invented_title="纸风弧线"), "operator")
            for _ in range(10):
                with storage.transaction(self.path) as conn:
                    state = commands.worker_once(conn)
                if state["state"] == "active":
                    break
            self.assertEqual(state["state"], "active")
            with storage.transaction(self.path) as conn:
                row = conn.execute(
                    "SELECT work_revision FROM search_index_entries WHERE version=? AND work=?",
                    (state["active_version"], STAR)).fetchone()
            self.assertEqual(row["work_revision"], 2)
        finally:
            indexing.BATCH_LIMIT = original

    def test_stale_entry_keeps_build_resumable_without_extra_version_rows(self):
        original = indexing.BATCH_LIMIT
        indexing.BATCH_LIMIT = 1
        try:
            with storage.transaction(self.path) as conn:
                commands.worker_once(conn)
            # Rewrite the only indexed work while the build is still open.
            self.call("gallery.revise",
                      self.body(work=STAR, expected_revision=1, source_ref="SHEET-REWRITE",
                                invented_title="纸风弧线"), "operator")
            with storage.transaction(self.path) as conn:
                again = commands.worker_once(conn)
            self.assertEqual(again["state"], "building")
            with storage.transaction(self.path) as conn:
                versions = conn.execute(
                    "SELECT count(*) FROM search_index_versions WHERE state='building'").fetchone()[0]
                rows = conn.execute(
                    "SELECT count(*) FROM search_index_entries").fetchone()[0]
            self.assertEqual(versions, 1)  # same building version, in-place re-index
            self.assertEqual(rows, 1)
        finally:
            indexing.BATCH_LIMIT = original

    def test_rebuild_discards_building_versions_and_restarts(self):
        original = indexing.BATCH_LIMIT
        indexing.BATCH_LIMIT = 1
        try:
            with storage.transaction(self.path) as conn:
                commands.worker_once(conn)
            with storage.transaction(self.path) as conn:
                outcome = indexing.rebuild(conn, {}, "admin")
            self.assertEqual(outcome["state"], "building")
            self.assertEqual(outcome["indexed_works"], 1)
        finally:
            indexing.BATCH_LIMIT = original
        done = build_to_completion(self)
        with storage.transaction(self.path) as conn:
            building_left = conn.execute(
                "SELECT count(*) FROM search_index_versions WHERE state='building'").fetchone()[0]
        self.assertEqual(building_left, 0)
        self.assertEqual(done["state"], "active")


class IndexSearchTests(GalleryCase):
    def setUp(self):
        super().setUp()
        build_to_completion(self)

    def test_indexed_and_live_paths_return_identical_order_and_scores(self):
        from domain import permissions, retrieval
        queries = ("纸星绕环", "折帆日记", "蓝纸 星轨", "制版 凹槽", "格子底板", "no such tokens here")
        for works in ([STAR], [SAIL], [STAR, SAIL]):
            issued = self.pass_(works, code=f"PASS-{'-'.join(works)}")
            for query in queries:
                form = {"access_pass": issued["access_pass"], "query": query}
                served = self.call("search.query", form)
                with storage.transaction(self.path, write=False) as conn:
                    identity, moment = permissions.authenticate(conn, form)
                    allowed = permissions.visible_scope(conn, identity, moment)
                    expected = retrieval.rank(conn, allowed, query)
                    # The same call against a freshly built live model must match.
                    live = retrieval.score_model(retrieval.make_index(conn, allowed), query)
                self.assertEqual(expected, live, query)
                self.assertEqual(served["matches"],
                                 [{"work": row["work"], "edition": row["work_revision"],
                                   "title": self._title(row["work"]),
                                   "score": row["score"], "match_sections": sorted(row["matched"])}
                                  for row in expected], query)

    def _title(self, work):
        with storage.transaction(self.path, write=False) as conn:
            return catalog.edition(conn, work, 1)["invented_title"]

    def test_stored_private_vectors_never_hit_or_score_for_caption_pass(self):
        issued = self.pass_([SAIL])
        with storage.transaction(self.path, write=False) as conn:
            entry = conn.execute(
                "SELECT vectors FROM search_index_entries e JOIN search_index_versions v "
                "ON v.version=e.version WHERE v.state='active' AND e.work=?", (SAIL,)).fetchone()
        self.assertIn("technique", entry["vectors"])  # stored wholesale ...
        answer = self.call("search.query", {"access_pass": issued["access_pass"], "query": "秘密云镶面"})
        self.assertEqual(answer["status"], "no_supported_match")
        sections = self.call("search.sections",
                             {"access_pass": issued["access_pass"], "query": "折帆日记"})
        self.assertNotIn("motif", str(sections["section_counts"]))
        self.assertNotIn("technique", str(sections["section_counts"]))

    def test_new_revision_falls_back_to_live_path_until_fresh_index_is_active(self):
        self.call("gallery.revise",
                  self.body(work=STAR, expected_revision=1, source_ref="SHEET-NEW",
                            invented_title="纸风弧线"), "operator")
        self.grant(work_revision=2, level="citations")
        fresh = self.pass_(code="PASS-REFRESH")
        # Active index still covers revision 1, so it cannot serve this pass.
        hit = self.call("search.query", {"access_pass": fresh["access_pass"], "query": "纸风弧线"})
        self.assertEqual(hit["matches"][0]["work"], STAR)
        self.assertEqual(hit["matches"][0]["edition"], 2)
        build_to_completion(self)
        again = self.call("search.query", {"access_pass": fresh["access_pass"], "query": "纸风弧线"})
        self.assertEqual(again["matches"], hit["matches"])

    def test_dialogue_uses_the_same_indexed_results(self):
        context = self.start([STAR, SAIL])
        reply = self.ask(context)
        self.assertEqual(reply["status"], "answered")
        self.assertEqual({row["work"] for row in reply["answers"]}, {STAR})

    def test_status_command_reports_versions_and_rebuild_is_admin_only(self):
        status = self.call("search.index_status", {}, "operator")
        self.assertEqual(status["state"], "active")
        self.assertEqual(status["active_version"], 1)
        self.assertIsNone(status["building_version"])
        self.deny("search.index_rebuild", {}, "forbidden", "operator")
        self.deny("search.index_status", {}, "forbidden", "viewer")


class BootstrapTests(GalleryCase):
    def test_bootstrap_thread_builds_first_index_in_background(self):
        services.bootstrap_index(self.path)
        deadline = time.time() + 10
        while time.time() < deadline:
            with storage.transaction(self.path, write=False) as conn:
                state = indexing.index_status(conn, {}, "admin")
            if state["state"] == "active":
                break
            time.sleep(0.05)
        self.assertEqual(state["state"], "active")
        self.assertEqual(state["indexed_works"], 3)
        # The thread exits after activation instead of looping forever.
        self.assertFalse(any(t.name == "search-index-bootstrap" and t.is_alive()
                             for t in threading.enumerate()))
