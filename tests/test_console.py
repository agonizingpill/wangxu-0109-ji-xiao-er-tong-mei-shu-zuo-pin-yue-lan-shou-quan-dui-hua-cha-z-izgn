import json
import subprocess
import sys

from tests import GalleryCase


class ConsoleTests(GalleryCase):
    def run_view(self, command, form):
        return subprocess.run([sys.executable, "-m", "app", "--database", str(self.path), "call",
                               command, "--body", json.dumps(form)], capture_output=True, text=True, timeout=15)

    def test_cli_refreshes_permissions_for_same_sqlite_dialogue(self):
        user = self.start()
        self.ask(user)
        self.grant()
        checked = self.run_view("dialogue.history", user)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        history = json.loads(checked.stdout)
        self.assertEqual(history["turns"][0]["status"], "scope_changed")
        self.assertNotIn("纸星绕环", checked.stdout)

    def test_invalid_pass_has_uniform_anonymous_error(self):
        body = {"access_pass": "DOES-NOT-EXIST-1234567", "work": "WORK-ORBIT"}
        checked = self.run_view("search.scope", body)
        self.assertEqual(checked.returncode, 2)
        self.assertEqual(json.loads(checked.stderr)["error"], "view_access")
        self.assertNotIn("WORK-ORBIT", checked.stderr)
