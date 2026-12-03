"""Exercise persistent isolation across permissions, retrieval and citation history."""
from concurrent.futures import ThreadPoolExecutor
import json

from domain.seed import GALLERY, SAIL, STAR
from runtime import storage
from tests import GalleryCase


class LifecycleTests(GalleryCase):
    def test_revocation_visible_to_parallel_followups_after_commit(self):
        session = self.start()
        initial = self.ask(session)
        self.assertEqual(initial["status"], "answered")
        self.grant()
        input_ = {**session, "turn": initial["turn"]}
        with ThreadPoolExecutor(max_workers=3) as peers:
            answers = list(peers.map(lambda _: self.call("dialogue.replay", input_), range(6)))
        for answered in answers:
            self.assertEqual(answered["status"], "scope_changed")
            self.assertEqual(answered["answers"], [])
        snapshot = self.call("dialogue.context", session)
        self.assertFalse(snapshot["can_follow_up"])

    def test_session_continues_for_distinct_still_visible_work(self):
        visit = self.start([STAR, SAIL])
        old = self.ask(visit)
        self.assertTrue(any(row["work"] == STAR for row in old["answers"]))
        self.grant()
        replay = self.call("dialogue.replay", {**visit, "turn": old["turn"]})
        self.assertEqual(replay["answers"], [])
        next_task = self.ask(visit, "折帆日记的简述", "TURN-SAIL")
        self.assertEqual(next_task["status"], "answered")
        self.assertEqual({entry["work"] for entry in next_task["answers"]}, {SAIL})
        trace = self.call("dialogue.history", visit)
        self.assertEqual([row["status"] for row in trace["turns"]], ["answered", "scope_changed"])
        self.assertNotIn("SHEET-STAR", str(trace))

    def test_packet_content_corruption_is_detected_before_readout(self):
        visit = self.start()
        self.ask(visit)
        pointer = {**visit, "turn": 1, "packet": "PACKET-CHECK"}
        evidence = self.call("evidence.issue", pointer)
        self.assertEqual(evidence["citation_count"], 3)
        with storage.transaction(self.path) as conn:
            old = conn.execute("SELECT bundle FROM evidence_packets WHERE code='PACKET-CHECK'").fetchone()[0]
            altered = json.loads(old)
            altered["attestations"][0]["reference"]["ref"] = "DIFFERENT-SOURCE"
            conn.execute("UPDATE evidence_packets SET bundle=?", (json.dumps(altered),))
        self.deny("evidence.check", pointer, "evidence_integrity")
        replay = self.call("dialogue.replay", {**visit, "turn": 1})
        self.assertEqual(replay["answers"][0]["evidence"]["citation"]["ref"], "SHEET-STAR")

    def test_raw_pass_and_protected_answers_outside_idempotency_reply_store(self):
        scope = {"gallery": GALLERY, "works": [STAR], "pass_code": "PASS-UNCACHED", "seconds": 90}
        a_pass = self.call("pass.issue", scope, "operator", "issue-key")
        ask = {"access_pass": a_pass["access_pass"], "dialogue": "DIALOGUE-NOCACHE"}
        self.call("dialogue.begin", ask, key="dialogue-key")
        self.ask(ask, request="TURN-NOCACHE", key="answer-key")
        self.call("evidence.issue", {**ask, "turn": 1, "packet": "PACKET-NOCACHE"}, key="evidence-key")
        with storage.transaction(self.path, write=False) as conn:
            reply = conn.execute(
                "SELECT count(*) FROM service_replies WHERE request_key IN (?,?,?,?)",
                ("issue-key", "dialogue-key", "answer-key", "evidence-key"),
            ).fetchone()[0]
            audit = conn.execute("SELECT operation FROM service_events ORDER BY id").fetchall()
        self.assertEqual(reply, 0)
        self.assertEqual([item["operation"] for item in audit], [
            "pass.issue", "dialogue.begin", "dialogue.ask", "evidence.issue",
        ])

    def test_duplicate_scope_fails_before_a_token_is_issued(self):
        scope = {"gallery": GALLERY, "works": [STAR, STAR], "pass_code": "PASS-DUP", "seconds": 500}
        self.deny("pass.issue", scope, "scope_repeat", "operator")
        with storage.transaction(self.path, write=False) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM visitor_passes").fetchone()[0], 0)
        valid = self.call("pass.issue", {**scope, "works": [STAR]}, "operator")
        self.assertEqual(valid["scoped_items"], 1)
        with storage.transaction(self.path, write=False) as conn:
            stored = conn.execute("SELECT work,grant_rev,work_rev FROM pass_scopes WHERE pass_code='PASS-DUP'").fetchone()
            self.assertIsNotNone(stored)
            self.assertEqual(stored["work"], STAR)
            self.assertEqual(stored["grant_rev"], stored["work_rev"])

    def test_future_edition_visibility_uses_new_authorization_only(self):
        previous = self.start()
        self.ask(previous)
        self.call("gallery.revise",
                  self.body(work=STAR, expected_revision=1, source_ref="SHEET-FUTURE", invented_title="纸风弧线"),
                  "operator")
        self.grant(work_revision=2, level="citations")
        old = self.call("dialogue.replay", {**previous, "turn": 1})
        self.assertEqual(old["status"], "scope_changed")
        fresh = self.pass_(code="PASS-UPDATED")
        dialogue = self.start(token=fresh, name="DIALOGUE-UPDATED")
        result = self.ask(dialogue, "纸风弧线的技法", "TURN-UPDATED")
        self.assertEqual(result["answers"][0]["excerpt"], "纸风弧线")
        self.assertEqual(result["answers"][0]["evidence"]["citation"]["ref"], "SHEET-FUTURE")
