from domain.seed import SAIL, STAR
from tests import GalleryCase


class EvidenceTests(GalleryCase):
    def make(self):
        context = self.start()
        answered = self.ask(context)
        spec = {**context, "packet": "PACKET-VIEW", "turn": answered["turn"]}
        return spec, self.call("evidence.issue", spec)

    def test_precise_sections_have_reference_and_fingerprint(self):
        body, receipt = self.make()
        evidence = self.call("evidence.check", body)
        self.assertEqual(evidence["status"], "current")
        self.assertEqual(len(evidence["citations"]), 3)
        self.assertEqual(evidence["answer_digest"], receipt["answer_digest"])
        verified = self.call("evidence.verify", {**body, "answer_digest": receipt["answer_digest"]})
        self.assertTrue(verified["verified"])

    def test_public_caption_does_not_support_authority_packet(self):
        form = self.start([SAIL])
        answer = self.ask(form, "折帆日记的技法")
        self.assertEqual(answer["status"], "answered")
        for row in answer["answers"]:
            self.assertNotIn("citation", row["evidence"])
        self.deny("evidence.issue", {**form, "packet": "PACKET-MISSING", "turn": 1}, "citations_forbidden")

    def test_revocation_rescinds_previously_checked_packet(self):
        body, _ = self.make()
        self.assertTrue(self.call("evidence.check", body, key="packet-current")["citations"])
        self.grant()
        refreshed = self.call("evidence.check", body, key="packet-current")
        self.assertEqual(refreshed["status"], "scope_changed")
        self.assertEqual(refreshed["citations"], [])
        matching = self.call("evidence.history", body)
        self.assertEqual(matching["evidence_packets"][0]["citation_count"], 0)

    def test_wrong_token_cannot_see_existence_of_packet(self):
        body, _ = self.make()
        other = self.pass_(code="PASS-OTHER")
        attack = {**body, "access_pass": other["access_pass"]}
        self.deny("evidence.check", attack, "view_access")
        self.deny("evidence.metadata", {**attack, "packet": "PACKET-NOPE"}, "view_access")

    def test_protected_parts_not_returned_by_multi_section_request(self):
        access = self.pass_([SAIL, STAR])
        body = {"access_pass": access["access_pass"], "work": SAIL,
                "sections": ["display_summary", "technique"]}
        self.deny("evidence.quote", body, "view_access")
        valid = self.call("evidence.quote", {**body, "sections": ["display_summary"]})
        self.assertIsNone(valid["sections"][0]["source_ref"])
        topics = self.call("evidence.sections", {"access_pass": access["access_pass"], "work": SAIL})
        self.assertFalse(topics["source_enabled"])

    def test_close_dialogue_withdraws_packet_views(self):
        body, _ = self.make()
        self.call("dialogue.close", body)
        self.deny("evidence.check", body, "view_access")
