from domain.seed import MOSS, SAIL, STAR
from tests import GalleryCase


class SearchTests(GalleryCase):
    def test_exact_title_most_relevant_in_allowed_scope(self):
        issued = self.pass_([STAR, SAIL])
        form = {"access_pass": issued["access_pass"], "query": "纸星绕环"}
        result = self.call("search.query", form)
        self.assertEqual(result["matches"][0]["work"], STAR)
        self.assertGreater(result["matches"][0]["score"], 0)
        self.assertIn("invented_title", result["matches"][0]["match_sections"])

    def test_hidden_sections_do_not_influence_caption_search(self):
        issued = self.pass_([SAIL])
        form = {"access_pass": issued["access_pass"], "query": "秘密云镶面"}
        answer = self.call("search.query", form)
        self.assertEqual(answer["status"], "no_supported_match")
        self.assertEqual(answer["matches"], [])
        self.assertNotIn("SHEET-SAIL", str(answer))

    def test_another_gallery_title_not_disclosed_by_query_or_exact_code(self):
        issued = self.pass_([STAR, SAIL])
        auth = {"access_pass": issued["access_pass"]}
        denied = self.call("search.query", {**auth, "query": "苔线迷径"})
        self.assertEqual(denied["matches"], [])
        self.deny("search.scope", {**auth, "work": MOSS}, "view_access")

    def test_scope_pagination_does_not_count_revoked_entries(self):
        issued = self.pass_([STAR, SAIL])
        form = {"access_pass": issued["access_pass"], "limit": 1}
        original = self.call("search.browse", form, key="browse-consistent")
        self.assertEqual(original["next_offset"], 1)
        self.grant()
        current = self.call("search.browse", form, key="browse-consistent")
        self.assertEqual([work["work"] for work in current["items"]], [SAIL])
        self.assertIsNone(current["next_offset"])

    def test_authority_sensitive_section_counts(self):
        just = self.pass_([SAIL])
        data = {"access_pass": just["access_pass"], "query": "折帆日记"}
        panels = self.call("search.sections", data)
        self.assertEqual(panels["match_count"], 1)
        self.assertNotIn("motif", str(panels["section_counts"]))

    def test_lowest_relevant_input_does_not_invent_citations(self):
        issued = self.pass_()
        result = self.call("search.query", {"access_pass": issued["access_pass"], "query": "how was it"})
        self.assertEqual(result["matches"], [])
        self.assertEqual(result["status"], "no_supported_match")
