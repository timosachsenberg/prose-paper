"""--runs-counted (DATASETS.md 4.6, amendment of 2026-12-21): all = every run counts and the tryptic datasets are one
set; comparison = the decision runs are in no summary and the datasets have two sides (the rule of the other tests)."""
import math
import os
import shutil
import tempfile
import unittest
from unittest import mock

from summaries import checks, design, fdp, figures, ids, tables as T, timing

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fx(name):
    return os.path.join(FX, name)


def built(counted, **kw):
    o = dict(runs=fx("runs_fx.tsv"), counts=fx("counts_fx.tsv"), coverage=fx("coverage_fx.tsv"),
             timings=fx("timings_fx.tsv"), versions=None, params_dir=fx("params_fx"), references=None,
             mzml_counts=None, counted=counted)
    o.update(kw)
    ctx = T.load(T.Options(**o))
    for module in (fdp, ids, timing):
        module.build(ctx)
    return ctx


class TestCounted(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.all, cls.comparison = built("all"), built("comparison")

    def test_default_and_unknown(self):
        self.assertEqual(T.Options().counted, "all")
        with self.assertRaises(ValueError):
            T.load(T.Options(runs=fx("runs_fx.tsv"), counted="heldout"))

    def test_left_out(self):
        decision = [u.name for u in self.all.units if u.is_decision]
        self.assertTrue(decision)
        self.assertEqual([u.name for u in self.all.units if u.left_out], [])
        self.assertEqual([u.name for u in self.comparison.units if u.left_out], decision)

    def test_scopes(self):
        got = {c: {r["scope"] for r in ctx.results["O02_pairs_summary"]}
               for c, ctx in (("all", self.all), ("comparison", self.comparison))}
        self.assertEqual(got["all"], {"all"})
        self.assertLessEqual({"heldout", "tuning"}, got["comparison"])
        self.assertNotIn("all", got["comparison"])

    def test_matched_fdp_design(self):
        """all: every run enters the mean leads at a matched FDP with its shuffled design; comparison: with its main design
        (natural for velos)."""
        for counted, scope, want in (("all", "all", 850 / 10200), ("comparison", "tuning", 10890 / 10400)):
            ctx = built(counted)
            fdp.o13(ctx, path=fx("fdp_counts_qgrid_fx.tsv"))
            keys = {n.key: n.value for n in ctx.numbers}
            self.assertAlmostEqual(keys[f"fdp.matched.{scope}.psm.msfragger.lead_matched"], 100 * (want - 1), places=9)
            without = f"fdp.matched.{scope}.psm.msfragger.lead_matched_without_250pg"
            self.assertEqual(without in keys, counted == "all")
            if counted == "all":  # velos is the only dataset with a grid of both engines
                self.assertAlmostEqual(keys[without], 100 * (want - 1), places=9)

    def test_batch_median_is_over_the_tryptic_datasets(self):
        """all: a batch group outside the tryptic datasets is in O16, not in the median; comparison: every B3 group."""
        with mock.patch.object(design, "TRYPTIC", tuple(g for g in design.TRYPTIC if g != "astral_250pg")):
            for counted, missing in (("all", True), ("comparison", False)):
                ctx = built(counted)
                self.assertTrue([r for r in ctx.results["O16_batch"] if r["group"] == "astral_250pg" and r["in_B3"]])
                value = [n.value for n in ctx.numbers if n.key == "batch.prose.median_ratio"][0]
                self.assertEqual(T.is_missing(value), missing)

    def test_scope_all_is_every_counted_run(self):
        for level in self.all.levels:
            for pair in design.PAIRS:
                ratios = {}
                for u in self.all.units:
                    if u.group not in design.TRYPTIC:
                        continue
                    r = T.ratio(self.all.accepted(pair[0], u, level), self.all.accepted(pair[1], u, level))
                    if not T.is_missing(r):
                        ratios.setdefault(u.group, []).append(math.log(r))
                row, = [r for r in self.all.results["O02_pairs_summary"]
                        if r["pair"] == "_".join(pair) and r["level"] == level]
                self.assertEqual((row["n_datasets"], row["n_runs"]), (len(ratios), sum(map(len, ratios.values()))))
                want = math.exp(sum(sum(v) / len(v) for v in ratios.values()) / len(ratios))
                self.assertAlmostEqual(row["equal_weight"], want, places=12)

    def test_numbers(self):
        self.assertFalse([n.key for n in self.all.numbers if n.source_side in ("heldout", "tuning")])
        self.assertFalse([n.key for n in self.all.numbers
                          if n.key.startswith(("overtuning.", "decision.")) or ".heldout." in n.key or ".tuning." in n.key])
        lead, = [n for n in self.all.numbers if n.key == "ids.all.psm.msfragger.lead"]
        self.assertEqual((lead.source_side, lead.main_text_allowed), ("all", "yes"))
        self.assertFalse([n.key for n in self.comparison.numbers if n.source_side == "all"])

    def test_checks(self):
        for ctx in (self.all, self.comparison):
            for cid, check in (("C16", checks.c16_sets), ("C19", checks.c19_numbers)):
                check(ctx, checks.PAPER, {})
                self.assertEqual([lv for lv, c, _ in ctx.report.lines if c == cid], ["PASS"], cid)

    def test_c19_one_side_in_the_main_text(self):
        ctx = built("comparison")
        ctx.number("ids.test.lead", 1.0, source_side="tuning", main_text_allowed="yes")
        checks.c19_numbers(ctx, checks.PAPER, {})
        self.assertEqual([lv for lv, c, _ in ctx.report.lines if c == "C19"], ["FAIL"])

    def test_o0(self):
        for ctx, decision in ((self.all, True), (self.comparison, False)):
            rows = {r["role"]: r for r in ctx.results["O00_counting"]}
            self.assertEqual(sum(r["n_runs"] for r in rows.values()), len(ctx.runs))
            self.assertEqual({r["rule"] for r in rows.values()}, {ctx.counted})
            self.assertTrue(rows["tuned"]["counted"] and rows["heldout"]["counted"])
            self.assertIs(rows["decision"]["counted"], decision)

    def test_only_keeps_o0(self):
        self.assertIn("O00_counting", built("all", only=("fdp",)).results)


class TestO29(unittest.TestCase):
    def test_permutation_p(self):
        self.assertEqual(ids.permutation_p([1.0, 2.0], [3.0, 4.0]), 2 / 6)  # the two extreme splits of six
        self.assertEqual(ids.permutation_p([1.0, 1.0], [1.0]), 1.0)
        self.assertEqual(ids.permutation_p([1.0], [2.0, 3.0]), ids.permutation_p([2.0, 3.0], [1.0]))
        self.assertTrue(T.is_missing(ids.permutation_p([], [1.0])))

    def test_table(self):
        ctx = built("comparison")
        rows = ctx.results["O29_development_heldout"]
        leads = {(r["pair"], r["level"], r["scope"]): r["lead_pct"] for r in ctx.results["O02_pairs_summary"]}
        seen = 0
        for r in rows:
            if r["measure"] == "lead":
                for col, scope in (("development", "tuning"), ("heldout", "heldout")):
                    want = leads["prose_" + r["comparator"], r["level"], scope]
                    self.assertEqual(T.is_missing(r[col]), T.is_missing(want))
                    if not T.is_missing(want):
                        self.assertEqual(r[col], want)
                        seen += 1
            else:
                self.assertTrue(T.is_missing(r["p_value"]))
        self.assertTrue(seen)
        self.assertEqual(len(rows), len(ctx.levels) * (len(design.PAIRS) + len(design.ENGINES)))
        self.assertNotIn("O29_development_heldout", built("all").results)


class TestFiguresOneSet(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def tabs(self, rule):
        folder = os.path.join(self.tmp, rule or "none")
        shutil.copytree(fx("figures_tables"), folder)
        if rule:
            with open(os.path.join(folder, "O00_counting.tsv"), "w", encoding="utf-8", newline="\n") as f:
                f.write(f"rule\trole\tn_runs\tcounted\n{rule}\tdecision\t1\t{'yes' if rule == 'all' else 'no'}\n")
        return figures.Tables(folder)

    def test_rule(self):
        for rule, one_set in (("all", True), ("comparison", False), (None, False)):
            tabs = self.tabs(rule)
            self.assertIs(tabs.one_set, one_set)
            self.assertEqual(tabs.used, [])
            roles = {r["role"] for r in tabs.read("O02_pairs_runs")[1]}
            self.assertEqual("decision" in roles, not one_set)

    @unittest.skipUnless(__import__("importlib.util").util.find_spec("matplotlib"), "no matplotlib")
    def test_no_side_in_the_words(self):
        labels = [h.get_label() for h in figures.lead_handles(True, one_set=True)]
        self.assertEqual(labels, ["dataset", "run", "mean over the datasets"])


if __name__ == "__main__":
    unittest.main()
