from domain.seed import GALLERY, STAR
from tests import GalleryCase


class CatalogueTests(GalleryCase):
    def test_catalogue_has_no_public_backstage_route(self):
        self.deny("gallery.metadata", {"work": STAR}, "forbidden")
        result = self.call("gallery.metadata", {"work": STAR}, "operator")
        self.assertEqual(result["revision"], 1)
        self.assertEqual(result["editions"][0]["source_ref"], "SHEET-STAR")
        self.assertNotIn("invented_title", result)

    def test_new_artwork_needs_authorization_even_when_catalogued(self):
        work = self.call("gallery.work", self.body(), "operator")
        self.assertEqual(work["revision"], 1)
        issued = {"gallery": GALLERY, "works": [work["work"]], "pass_code": "PASS-UNGRANTED", "seconds": 100}
        self.deny("pass.issue", issued, "view_access", "operator")

    def test_person_fields_and_contact_captions_rejected(self):
        self.deny("gallery.work", self.body(child_name="真实姓名"), "private_fields", "operator")
        self.deny("gallery.work", self.body(display_summary="请联系 test@example.com 查看。"), "private_fields", "operator")
        result = self.call("gallery.stats", {"gallery": GALLERY}, "operator")
        self.assertEqual(result["work_count"], 2)

    def test_duplicate_synthetic_labels_are_rejected(self):
        result = self.body(structure_labels=["Fold", "ＦＯＬＤ"])
        self.deny("gallery.work", result, "label_duplicate", "operator")
        before = self.call("gallery.provenance", {"gallery": GALLERY}, "operator")
        self.assertEqual(len(before["provenance"]), 2)

    def test_new_description_requires_new_consent_for_old_pass(self):
        token = self.pass_()
        self.call("gallery.revise", self.body(work=STAR, expected_revision=1, source_ref="SHEET-NEW-STAR"), "operator")
        denied = {"access_pass": token["access_pass"], "work": STAR}
        self.deny("search.scope", denied, "view_access")
        state = self.call("gallery.source_check", {"work": STAR, "source_ref": "SHEET-STAR"}, "operator")
        self.assertFalse(state["source_matches"])
        self.assertEqual(state["current_edition"], 2)

    def test_future_console_never_applies_stale_edition(self):
        self.call("gallery.revise", self.body(work=STAR, expected_revision=1, source_ref="SHEET-NEW-STAR"), "operator")
        self.deny("gallery.revise", self.body(work=STAR, expected_revision=1, source_ref="OTHER-REF"),
                  "edition_stale", "operator")
        proof = self.call("gallery.provenance", {"gallery": GALLERY}, "operator")
        chosen = next(doc for doc in proof["provenance"] if doc["code"] == STAR)
        self.assertEqual(chosen["source_ref"], "SHEET-NEW-STAR")
