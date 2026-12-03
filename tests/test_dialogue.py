from domain.seed import STAR
from tests import GalleryCase


class DialogueTests(GalleryCase):
    def test_multiple_answer_parts_derive_from_current_edition(self):
        body = self.start()
        reply = self.ask(body)
        self.assertEqual(reply["status"], "answered")
        self.assertEqual({row["kind"] for row in reply["answers"]}, {"作品题名", "制作方式", "图案主题"})
        self.assertEqual({row["evidence"]["citation"]["ref"] for row in reply["answers"]}, {"SHEET-STAR"})

    def test_followup_uses_only_authorized_previous_context(self):
        body = self.start()
        self.ask(body)
        following = self.ask(body, "那技法呢", "TURN-SECOND")
        self.assertEqual(following["status"], "answered")
        self.assertEqual({row["work"] for row in following["answers"]}, {STAR})
        self.assertEqual(len(following["answers"]), 2)

    def test_revocation_discards_prior_turn_and_followup(self):
        body = self.start()
        self.ask(body)
        self.grant()
        replay = self.call("dialogue.replay", {**body, "turn": 1})
        self.assertEqual(replay["status"], "scope_changed")
        self.assertEqual(replay["answers"], [])
        follow = self.ask(body, "那技法呢", "REQ-POST")
        self.assertEqual(follow["status"], "scope_changed")
        records = self.call("dialogue.history", body)
        self.assertNotIn("SHEET-STAR", str(records))
        self.assertNotIn("纸星绕环", str(records))

    def test_reused_auth_key_cannot_replay_rolled_back_consent(self):
        body = self.start()
        self.ask(body, key="stable-answer")
        self.grant()
        request = {**body, "question": "纸星绕环的技法和图案", "request_ref": "TURN-FIRST"}
        self.deny("dialogue.ask", request, "turn_replay", key="stable-answer")

    def test_other_pass_cannot_take_over_a_dialogue(self):
        original = self.start()
        intruder = self.pass_(code="PASS-GUEST")
        insecure = {**original, "access_pass": intruder["access_pass"]}
        self.deny("dialogue.history", insecure, "view_access")
        self.deny("dialogue.close", insecure, "view_access")
        self.assertEqual(self.call("dialogue.context", original)["status"], "new")

    def test_timeline_contains_no_echoed_user_text(self):
        body = self.start()
        self.ask(body)
        clock = self.call("dialogue.timeline", body)
        self.assertEqual(clock["turns"][0]["outcome"], "answered")
        self.assertNotIn("question", clock["turns"][0])
        self.call("dialogue.close", body)
        self.deny("dialogue.timeline", body, "view_access")
