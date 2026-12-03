"""Synthetic art and explicit consent fixtures for gallery behavior."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from domain.inputs import now
from domain.seed import GALLERY, MOSS, SAIL, STAR, seed
from runtime import dispatch, storage
from runtime.errors import BusinessError


class GalleryCase(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "gallery.sqlite3"
        with storage.transaction(self.path) as conn:
            seed(conn)
            self.now = now(conn)

    def call(self, command, body, actor="viewer", key=None):
        return dispatch.invoke(command, body, actor, self.path, key)

    def deny(self, command, body, expected, actor="viewer", key=None):
        with self.assertRaises(BusinessError) as result:
            self.call(command, body, actor, key)
        self.assertEqual(result.exception.code, expected)

    def pass_(self, works=None, code="PASS-VIEWER", gallery=GALLERY, seconds=180):
        inputs = {"gallery": gallery, "works": works or [STAR], "pass_code": code, "seconds": seconds}
        return self.call("pass.issue", inputs, "operator")

    def start(self, works=None, token=None, name="DIALOGUE-READ"):
        issued = token or self.pass_(works)
        body = {"access_pass": issued["access_pass"], "dialogue": name}
        self.call("dialogue.begin", body)
        return body

    def ask(self, context, question="纸星绕环的技法和图案", request="TURN-FIRST", key=None):
        return self.call("dialogue.ask", {**context, "question": question, "request_ref": request}, key=key)

    def grant(self, **updates):
        values = {"work": STAR, "expected_revision": 1, "work_revision": 1, "authority_ref": "PROOF-SECOND",
                  "level": "revoked", "opens_at": self.now-60, "expires_at": self.now+600, **updates}
        return self.call("consent.record", values, "admin")

    def body(self, **updates):
        return {"work":"WORK-FAKE","gallery":GALLERY,"intake_ref":"INTAKE-FAKE","invented_title":"云边纸鸢",
                "display_summary":"虚构纸片作品和格线上的日影。","technique":"叠纸压过格线再着色",
                "motif":"用云边与空白绘日影","source_ref":"SHEET-FAKE",
                "structure_labels":["折线","云样"], **updates}
