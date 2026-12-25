import unittest
import xml.etree.ElementTree as ET

from scripts.update_contribution_banner import Stats, RecentPR, collect_stats, collect_contributions, render_svg, render_recent, update_recent, START_MARKER, END_MARKER


def pr(number, owner="other", repo="project", author="SumiRann1"):
    return {
        "number": number,
        "user": {"login": author},
        "repository_url": f"https://api.github.com/repos/{owner}/{repo}",
        "pull_request": {"merged_at": "2026-12-25T00:00:00Z"},
        "title": "Fix regression",
    }


def page(total, items, incomplete=False):
    return {"total_count": total, "incomplete_results": incomplete, "items": items}


class ContributionBannerTests(unittest.TestCase):
    def test_counts_distinct_reviewed_repositories_and_excludes_own_repos(self):
        result = collect_stats("SumiRann1", lambda *_: page(4, [
            pr(1), pr(2, "OTHER", "PROJECT"), pr(1, "Else", "Repo"),
            pr(1, "SUMIRANN1", "Personal"),
        ]), {"other/project", "else/repo", "sumirann1/personal"})
        self.assertEqual(result, Stats(4, 3, 3, 2))

    def test_paginates_over_100(self):
        responses = {1: page(101, [pr(i) for i in range(1, 101)]),
                     2: page(101, [pr(101, "SumiRann1", "Own")])}
        calls = []
        def fetch(author, number):
            calls.append(number)
            return responses[number]
        self.assertEqual(collect_stats("SumiRann1", fetch, {"other/project"}), Stats(101, 100, 2, 1))
        self.assertEqual(calls, [1, 2])

    def test_zero_results(self):
        self.assertEqual(collect_stats("SumiRann1", lambda *_: page(0, [])), Stats(0, 0, 0, 0))

    def test_rejects_incomplete_results(self):
        with self.assertRaisesRegex(ValueError, "incomplete"):
            collect_stats("SumiRann1", lambda *_: page(1, [pr(1)], True))

    def test_rejects_missing_and_duplicate_results(self):
        with self.assertRaisesRegex(ValueError, "retrieved"):
            collect_stats("SumiRann1", lambda *_: page(2, [pr(1)]))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            collect_stats("SumiRann1", lambda *_: page(2, [pr(1), pr(1)]))

    def test_rejects_search_limit(self):
        with self.assertRaisesRegex(ValueError, "1000"):
            collect_stats("SumiRann1", lambda *_: page(1001, []))

    def test_rejects_changed_total(self):
        with self.assertRaisesRegex(ValueError, "changed"):
            collect_stats("SumiRann1", lambda _, n: page(101, [pr(i) for i in range(1, 101)]) if n == 1 else page(102, [pr(101)]))

    def test_svg_is_valid_and_deterministic(self):
        stats = Stats(44, 15, 20, 9)
        svg = render_svg(stats)
        self.assertEqual(svg, render_svg(stats))
        element = ET.fromstring(svg)
        self.assertIn("44 public merged PRs across 20 repositories", element.find("{http://www.w3.org/2000/svg}desc").text)
        self.assertIn("15 merged PRs in 9 reviewed upstream", element.find("{http://www.w3.org/2000/svg}desc").text)
        self.assertIn("Upstream projects", svg)
        self.assertNotIn("2026", svg)

    def test_recent_is_distinct_and_excludes_unreviewed_training_and_own_projects(self):
        items = [pr(1, "OTHER", "Repo"), pr(2, "OTHER", "Repo"), pr(1, "other2", "repo"), pr(1, "SumiRann1", "own"), pr(1, "Roshanjossey", "code-contributions"), pr(1, "vedantnichal", "Cluvora"), pr(1, "new-owner", "unknown")]
        items[0]["pull_request"]["merged_at"] = "2026-12-01T00:00:00Z"
        items[1]["pull_request"]["merged_at"] = "2026-12-23T00:00:00Z"
        stats, recent = collect_contributions("SumiRann1", lambda *_: page(len(items), items), {"other/repo", "other2/repo"})
        self.assertEqual(stats, Stats(7, 3, 6, 2))
        self.assertEqual([(x.repository, x.number) for x in recent], [("other2/repo", 1), ("OTHER/Repo", 2)])

    def test_default_list_excludes_collaboration_and_unknown_repositories(self):
        items = [pr(1, "vedantnichal", "Cluvora"), pr(1, "vedantnichal", "UdharrDe"), pr(1, "TanmayJaiswal-IIT", "DevLabs-2.0"), pr(1, "aws-powertools", "powertools-lambda-python"), pr(1, "unknown", "project")]
        stats, recent = collect_contributions("SumiRann1", lambda *_: page(5, items))
        self.assertEqual(stats, Stats(5, 1, 5, 1))
        self.assertEqual([x.repository for x in recent], ["aws-powertools/powertools-lambda-python"])

    def test_recent_html_escapes_titles_and_preserves_surrounding_readme(self):
        row = RecentPR("other/repo", 1, '<script>alert(1)</script> & fix', "2026-12-25T00:00:00Z")
        content = "before\n" + START_MARKER + "\nold\n" + END_MARKER + "\nafter"
        updated = update_recent(content, [row])
        self.assertIn("&lt;script&gt;", updated)
        self.assertNotIn("<script>", updated)
        self.assertIn("https://github.com/other/repo/pull/1", updated)
        self.assertTrue(updated.startswith("before"))
        self.assertTrue(updated.endswith("after"))
        self.assertEqual(update_recent(updated, [row]), updated)

    def test_recent_rejects_missing_markers(self):
        with self.assertRaisesRegex(ValueError, "exactly one"):
            update_recent("no markers", [])


if __name__ == "__main__":
    unittest.main()
