"""Offline regressions using synthetic metadata only."""
from contextlib import redirect_stdout
from copy import deepcopy
import datetime as dt
import io
from itertools import permutations
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import catalog
import weekly


DAY = dt.date(2025, 4, 5)
TEXT = "First result. Second result. Third result."


def candidate(doi, author="A. One", abstract=TEXT):
    return dict(eng="Test article", auth=[author], doi=doi, journal="Test journal",
                published="2025-01-01", abstract=abstract, source="synthetic")


def search(rows, history=(set(), set()), old=None):
    pool = []

    def save(items, log):
        pool[:] = deepcopy(items)

    with patch.object(catalog, "fetch", return_value=deepcopy(rows)), \
            patch.object(catalog.time, "sleep"), redirect_stdout(io.StringIO()):
        catalog.search([{"cat": "B"}], {"authors": [], "journals": {}}, DAY,
                       15, "auto", history, deepcopy(old or []), [], save)
    return pool


class SearchTests(unittest.TestCase):
    def test_same_title_different_dois_and_history(self):
        history = ({"10.1234/old"}, {"testarticle"})
        rows = [candidate("10.1234/old"), candidate("10.1234/one"),
                candidate("10.1234/two", "B. Two")]
        pool = search(rows, history)
        self.assertEqual([p["doi"] for p in pool], ["10.1234/one", "10.1234/two"])
        self.assertTrue(all(p["title_conflicts"] == ["往期同题", "候选同题"] for p in pool))
        self.assertEqual(search(rows, history, pool), pool)

    def test_doi_and_metadata_are_preserved_in_both_orders(self):
        old = candidate("", abstract="First result.")
        old.update(seen="2024-12-31", matches=["A"], unit=["One"])
        new = candidate("https://doi.org/10.1234/ONE")
        merged, = search([new], old=[old])
        self.assertEqual((merged["doi"], merged["abstract"]), ("10.1234/one", TEXT))
        self.assertEqual((merged["seen"], merged["matches"], merged["unit"]),
                         ("2024-12-31", ["A", "B"], ["One"]))
        for first, second in [("", "10.1234/one"), ("10.1234/one", "")]:
            item, = search([candidate(first), candidate(second)])
            self.assertEqual(item["doi"], "10.1234/one")

    def test_no_doi_ambiguous_or_incomplete_title_match(self):
        rows = [candidate("10.1234/one"), candidate("10.1234/two"), candidate("")]
        ambiguous = search(rows)
        self.assertEqual(len(ambiguous), 3)
        self.assertEqual(search(rows, old=ambiguous), ambiguous)
        self.assertEqual(len(search([candidate("", "B. Two"), candidate("10.1234/one")])), 2)
        self.assertEqual(len(search([dict(candidate(""), journal=""), candidate("10.1234/one")])), 2)
        no_doi = [candidate(""), candidate("", "B. Two")]
        self.assertEqual(len(search([], old=no_doi)), 2)

    def test_same_doi_different_titles_merges_and_upgrades(self):
        old = candidate("10.1234/one", abstract="First result.")
        new = dict(candidate("10.1234/ONE"), eng="Corrected title")
        item, = search([old, new])
        self.assertEqual(item["abstract"], TEXT)

    def test_ambiguous_doi_in_any_order_and_after_resume(self):
        rows = [candidate("", abstract=TEXT), candidate("10.1234/one", abstract="First result."),
                candidate("10.1234/two", abstract="Second result.")]
        expected = {r["doi"]: r["abstract"] for r in rows}
        for order in permutations(rows):
            with self.subTest(order=[r["doi"] for r in order]):
                saved = json.loads(json.dumps(search(order[:2])))
                for pool in (search(order), search(order[2:], old=saved)):
                    self.assertEqual(len(pool), 3)
                    self.assertEqual({r["doi"]: r["abstract"] for r in pool}, expected)
                    self.assertTrue(all(r["title_conflicts"] == ["候选同题"] for r in pool))
                    self.assertEqual(search(order, old=pool), pool)

    def test_auto_falls_back_when_only_prior_titles_match(self):
        old = candidate("")
        new = dict(candidate("10.1234/new"), eng="New study")
        def query(rows):
            saved, log = [], []
            with patch.object(catalog, "fetch", side_effect=[rows, [new]]) as fetch, \
                    patch.object(catalog.time, "sleep"), redirect_stdout(io.StringIO()):
                catalog.search([{"cat": "B"}], {"authors": [], "journals": {}}, DAY, 15,
                               "auto", (set(), {"testarticle"}), [], log,
                               lambda items, entries: saved.append(items))
            return [call.args[0] for call in fetch.call_args_list], saved[-1], log
        calls, pool, log = query([old])
        self.assertEqual(calls, ["openalex", "crossref"])
        self.assertEqual([r["eng"] for r in pool], ["Test article", "New study"])
        self.assertEqual(pool[0]["title_conflicts"], ["往期同题"])
        self.assertEqual((log[0]["eligible_hits"], log[0]["historical_title_hits"]), (0, 1))
        self.assertEqual(query([old, new])[0], ["openalex"])

    def test_later_query_splits_inferred_doi_without_moving_metadata(self):
        original = dict(candidate(""), matches=["A"], seen="2024-12-31", unit=["One"])
        batches = [[candidate("10.1234/one", abstract="First result.")],
                   [candidate("10.1234/two", abstract="Second result.")]]
        saved = []
        with patch.object(catalog, "fetch", side_effect=batches), \
                patch.object(catalog.time, "sleep"), redirect_stdout(io.StringIO()):
            catalog.search([{"cat": "B"}, {"cat": "C"}], {"authors": [], "journals": {}},
                           DAY, 15, "auto", (set(), set()), [original], [],
                           lambda items, entries: saved.append(deepcopy(items)))
        self.assertEqual(len(saved[0]), 1)
        self.assertEqual(saved[0][0]["matches"], ["A", "B"])
        old, first, second = saved[1]
        self.assertEqual((old["matches"], old["seen"], old["unit"]), (["A"], "2024-12-31", ["One"]))
        self.assertEqual((first["matches"], second["matches"]), (["B"], ["C"]))
        self.assertEqual((first["abstract"], second["abstract"]), ("First result.", "Second result."))
        self.assertEqual(search([], old=saved[0]), saved[0])


class IssueTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {"quota": {"A": 4, "B": 2, "C": 3, "D": 1}, "fresh_target": {}}
        self.issue = weekly.template(2, DAY, self.cfg, "测试导读")
        self.issue["theme"] = "测试"
        for i, p in enumerate(self.issue["papers"]):
            p.update(title="测试", short="测试", eng=f"Paper {i}", auth="A. One", unit="Test",
                     journal="Test journal", published="2025-01-01", date_basis="首发",
                     url="https://example.org/paper", inst="https://example.org/lab",
                     english=TEXT, body="第一句。第二句。第三句。", rec="推荐理由", mode="完整",
                     verified=True, doi=f"10.1234/{i}")
        self.paper = self.issue["papers"][0]

    def validate(self, history=(set(), set()), candidates=()):
        return weekly.validate_issue(self.issue, self.cfg, history, 2, candidates)

    def test_confirm_distinct_work_before_reusing_title(self):
        history = ({"10.1234/old"}, {"paper0"})
        with self.assertRaisesRegex(ValueError, "distinct_work_reason"):
            self.validate(history)
        self.paper["distinct_work_reason"] = "前期为另一团队的独立工作，首作者与期刊不同"
        self.assertEqual(self.validate(history), DAY)
        second = self.issue["papers"][1]
        second.update(eng="Paper 0", auth="B. Two")
        with self.assertRaisesRegex(ValueError, "distinct_work_reason"):
            self.validate(history)
        second["distinct_work_reason"] = "首作者不同，原始实验独立"
        self.assertEqual(self.validate(history), DAY)
        for duplicate in ("10.1234/0", "10.1234/old"):
            second["doi"] = duplicate
            with self.assertRaisesRegex(ValueError, "DOI 与往期"):
                self.validate(history)

    def test_noncontiguous_omissions_and_scientific_signs(self):
        data = [candidate(self.paper["doi"])]
        self.assertEqual(self.validate(candidates=data), DAY)
        self.paper["english"] = "First result. Third result."
        with self.assertRaisesRegex(ValueError, "abstract_difference"):
            self.validate(candidates=data)
        data[0]["abstract"] = "Pressure changes by -0.5 Pa."
        self.paper["english"] = "Pressure changes by 0.5 Pa."
        with self.assertRaisesRegex(ValueError, "abstract_difference"):
            self.validate(candidates=data)
        self.paper["abstract_difference"] = "已按来源网址核对勘误版，元数据仍沿用原版"
        self.assertEqual(self.validate(candidates=data), DAY)
        self.paper["english"] = "Pressure changes"
        with self.assertRaisesRegex(ValueError, "片段"):
            self.validate(candidates=data)

    def test_same_title_different_doi_does_not_supply_abstract(self):
        data = [dict(candidate("10.1234/other", abstract="Other abstract."), eng="Paper 0")]
        self.assertEqual(self.validate(candidates=data), DAY)
        data[0]["doi"] = ""
        with self.assertRaisesRegex(ValueError, "abstract_difference"):
            self.validate(candidates=data)
        data.append(dict(data[0], auth=["B. Two"]))
        with self.assertRaisesRegex(ValueError, "无法唯一匹配"):
            self.validate(candidates=data)

    def test_one_title_match_requires_corroboration_without_doi(self):
        row = dict(candidate(""), eng="Paper 0", abstract=TEXT + " Extra sentence.")
        for paper_doi, source_doi in (("10.1234/0", ""), ("", "10.1234/other"), ("", "")):
            self.paper.update(doi=paper_doi, no_doi_reason="已核实早期题录", auth="A. One et al.")
            row["doi"] = source_doi
            for difference in (dict(journal="Another"), dict(published="2001"),
                               dict(auth=["A. On"]), dict(auth=["B. Two"]), dict(auth=[])):
                with self.subTest(doi=paper_doi, source=source_doi, difference=difference):
                    self.assertEqual(self.validate(candidates=[dict(row, **difference)]), DAY)
            with self.assertRaisesRegex(ValueError, "片段"):
                self.validate(candidates=[row])
        self.paper["auth"] = "One, A. and Two, B."
        with self.assertRaisesRegex(ValueError, "片段"):
            self.validate(candidates=[dict(row, auth=["One, A.", "Two, B."])])


if __name__ == "__main__":
    unittest.main()
