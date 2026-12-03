from domain import commands
from domain.seed import seed
from runtime import storage

from tests import GalleryCase


class StorageTests(GalleryCase):
    def test_background_closes_expired_passes(self):
        issued = self.pass_()
        with storage.transaction(self.path) as conn:
            conn.execute("UPDATE visitor_passes SET expires_at=?", (self.now,))
            commands.worker_once(conn)
            flag = conn.execute("SELECT disabled FROM visitor_passes").fetchone()[0]
        self.assertEqual(flag, 1)
        self.deny("pass.status", {"access_pass": issued["access_pass"]}, "view_access")

    def test_seed_keeps_live_revocation_between_restarts(self):
        self.grant()
        with storage.transaction(self.path) as conn:
            seed(conn)
        outcome = self.call("consent.history", {"work": "WORK-ORBIT"}, "admin")
        self.assertEqual(len(outcome["authorization_history"]), 2)
        self.assertFalse(outcome["authorization_history"][-1]["active_now"])
        self.assertEqual(outcome["authorization_history"][-1]["level"], "revoked")
