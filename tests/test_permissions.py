from domain.seed import GALLERY, MOSS, SAIL, STAR
from runtime import storage
from tests import GalleryCase


class PermissionTests(GalleryCase):
    def test_cross_gallery_scope_fails_without_partial_pass(self):
        request = {"pass_code": "PASS-CROSS", "gallery": GALLERY, "works": [STAR, MOSS], "seconds": 120}
        self.deny("pass.issue", request, "view_access", "operator")
        with storage.transaction(self.path, write=False) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM visitor_passes").fetchone()[0], 0)

    def test_pass_digest_not_persisted_in_plaintext(self):
        issued = self.pass_()
        with storage.transaction(self.path, write=False) as conn:
            proof = conn.execute("SELECT secret_hash FROM visitor_passes").fetchone()[0]
        self.assertNotEqual(proof, issued["access_pass"])
        self.assertEqual(len(proof), 64)

    def test_pinned_grant_cannot_be_reopened_by_later_approval(self):
        prior = self.pass_()
        self.grant()
        self.grant(expected_revision=2, authority_ref="PROOF-THIRD", level="citations")
        closed = self.call("pass.status", {"access_pass": prior["access_pass"]})
        self.assertFalse(closed["active"])
        updated = self.pass_(code="PASS-NEW")
        fresh = self.call("pass.status", {"access_pass": updated["access_pass"]})
        self.assertTrue(fresh["active"])

    def test_pass_never_outlives_shortest_guardian_permission(self):
        self.grant(work=SAIL, level="caption", expires_at=self.now+40, authority_ref="PROOF-SAIL")
        issued = self.pass_([STAR, SAIL], seconds=7200)
        self.assertEqual(issued["expires_at"], self.now+40)
        with storage.transaction(self.path) as conn:
            conn.execute("UPDATE visitor_passes SET expires_at=?", (self.now,))
        self.deny("pass.status", {"access_pass": issued["access_pass"]}, "view_access")

    def test_authorization_scope_ignores_future_permission_even_if_recent(self):
        self.grant(level="citations", opens_at=self.now+50, expires_at=self.now+100)
        self.deny("pass.issue", {"gallery": GALLERY, "works": [STAR], "pass_code": "PASS-FUTURE",
                                 "seconds": 80}, "view_access", "operator")

    def test_manual_pass_disabling_closes_browse_and_conversation(self):
        access = self.pass_([STAR, SAIL])
        context = self.start(token=access)
        before = self.call("pass.coverage", context)
        self.assertEqual(before["coverage"], {"caption": 1, "citations": 1})
        self.call("pass.disable", {"pass_code": access["pass_code"]}, "admin")
        self.deny("dialogue.ask", {**context, "question": "纸星绕环", "request_ref": "REQ-BLOCK"}, "view_access")
