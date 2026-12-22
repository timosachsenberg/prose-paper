"""O30 (summaries/electron.py, --electron-counts; DATASETS.md 4.4): Sage on the electron-based runs, a supplement that
changes no other table, and the two supplementary figures that show it."""
import os
import shutil
import tempfile
import unittest

from summaries import design as D, electron, fdp, figures, ids, tables as T

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
RUN, DB = "pxd011695_ETciD_r1", "pxd011695_mouse"  # the one electron-based run of the fixtures
TD = {"prose": (15400, 5133), "msfragger": (14000, 4666)}  # its counts (psm, peptide) in counts_fx.tsv


def rows(arm, bench, psm, peptide, fdps=(), db=DB + "_td"):
    engine = arm.split("_")[0]
    out = []
    for name, value in [(db, 0)] + [(f"{DB}_entrap_s{i}_td", v) for i, v in enumerate(fdps, 1)]:
        for level, n in (("psm", psm), ("peptide", peptide)):
            out.append([arm, engine, bench, RUN, name, RUN + ".count.idXML", level, "all", "0.01", str(n), "0", "0",
                        str(value), "NA", "NA", "NA", "1"])
    return out


FDPS = (0.004, 0.006, 0.008)
FULL = (rows("sage_byc", "per_file", 7700, 2566, FDPS) + rows("sage_bycz", "per_file", 3850, 1283, FDPS)
        + rows("sage_byc", "per_file_percolator_s1", 7700, 2566, FDPS)
        + rows("sage_bycz", "per_file_percolator_s1", 3850, 1283, FDPS)
        + rows("msfragger_byc", "per_file_byc", 7000, 2333) + rows("msfragger_zrad", "per_file_zrad", 14140, 4666))


class TestElectron(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test_electron_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build(self, table=None, modules=(electron,)):
        path = None
        if table is not None:
            path = os.path.join(self.tmp, "counts_electron.tsv")
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join("\t".join(r) for r in [electron.HEADER] + table) + "\n")
        fx = {k: os.path.join(FX, v) for k, v in dict(runs="runs_fx.tsv", counts="counts_fx.tsv", coverage="coverage_fx.tsv",
                                                      timings="timings_fx.tsv", params_dir="params_fx").items()}
        ctx = T.load(T.Options(versions=None, references=None, mzml_counts=None, electron_counts=path, **fx))
        for m in modules:
            m.build(ctx)
        return ctx

    def test_values(self):
        ctx = self.build(FULL)
        got = {(r["arm"], r["level"]): r for r in ctx.results["O30_electron_ions"]}
        self.assertEqual(len(got), 2 * 8)
        r = got[("sage_byc", "psm")]
        self.assertEqual((r["accepted"], r["ions"], r["n_fdp"]), (7700, "b,y,c", 3))
        self.assertAlmostEqual(r["ratio_prose"], 0.5)
        self.assertAlmostEqual(r["ratio_msfragger"], 0.55)
        self.assertAlmostEqual(r["fdp_mean"], 0.006)
        self.assertAlmostEqual(r["fdp_sd"], 0.002)
        for engine in TD:  # the main searches come from counts.tsv
            self.assertEqual([got[(engine, lv)]["accepted"] for lv in ("psm", "peptide")], list(TD[engine]))
        s = {(r["arm"], r["level"]): r for r in ctx.results["O30_electron_ions_summary"]}
        self.assertAlmostEqual(s[("sage_bycz", "psm")]["vs_prose_pct"], -75.0)
        self.assertAlmostEqual(s[("msfragger_byc", "psm")]["vs_msfragger_pct"], -50.0)
        self.assertAlmostEqual(s[("msfragger_zrad", "psm")]["max_run_vs_msfragger_pct"], 1.0)
        self.assertTrue(T.is_missing(s[("msfragger_byc", "psm")]["min_fdp"]))  # plain database only
        self.assertIn(("PASS", "O30"), [(lv, cid) for lv, cid, _ in ctx.report.lines])

    def test_equal_weight_of_the_datasets(self):
        """The mean over the datasets is not the mean over the runs: one run at 1/4 and five runs at 1 give 1/2."""
        made = [dict(group="pxd011695_ETD", x=0.25)] + [dict(group="pxd065289_etcid", x=1.0)] * 5
        self.assertAlmostEqual(electron.mean_lead(made, "x"), -50.0)
        ctx = self.build(FULL)
        self.assertEqual({r["n_datasets"] for r in ctx.results["O30_electron_ions_summary"]}, {1})

    def test_a_missing_count_is_named_and_gives_no_mean(self):
        ctx = self.build([r for r in FULL if r[0] != "msfragger_byc"])
        s = {(r["arm"], r["level"]): r for r in ctx.results["O30_electron_ions_summary"]}
        self.assertTrue(T.is_missing(s[("msfragger_byc", "psm")]["vs_prose_pct"]))
        self.assertTrue(any(lv == "WARN" and cid == "O30" and "msfragger_byc" in m for lv, cid, m in ctx.report.lines))

    def test_a_missing_entrapment_search_is_named(self):
        ctx = self.build([r for r in FULL if not (r[0] == "sage_byc" and r[4].endswith("_s3_td"))])
        r = [r for r in ctx.results["O30_electron_ions"] if (r["arm"], r["level"]) == ("sage_byc", "psm")][0]
        self.assertEqual(r["n_fdp"], 2)
        self.assertTrue(any(lv == "WARN" and cid == "O30" and "sage_byc " + DB + "_entrap_s3_td" in m
                            for lv, cid, m in ctx.report.lines))

    def test_stops(self):
        other_db = [r[:4] + ["hy_td"] + r[5:] for r in FULL[:1]]
        for bad in (FULL + FULL[:1], FULL + rows("sage_by", "per_file", 1, 1), FULL + other_db,
                    FULL + [["sage_byc", "msfragger"] + r[2:] for r in FULL[:1]]):
            with self.assertRaises(T.ValidationStop):
                self.build(bad)

    def test_nothing_else_changes(self):
        """Without the option no O30; with it every other table is the same and Sage stays not_run_by_design."""
        without, with_it = self.build(None, (fdp, ids, electron)), self.build(FULL, (fdp, ids, electron))
        self.assertEqual(set(with_it.results) - set(without.results), {"O30_electron_ions", "O30_electron_ions_summary"})
        for name in without.results:
            self.assertEqual(repr(without.results[name]), repr(with_it.results[name]), name)
        self.assertEqual(with_it.accepted("sage", RUN, "psm"), T.Missing("not_run_by_design"))

    def test_figures(self):
        """With O30 the peptide panels get a third row with the electron-based datasets and the FDP figure Sage's
        points instead of "Sage: not run"; the PSM panels of the main text stay as they are."""
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.colors import to_hex
        src, folder = os.path.join(FX, "figures_tables"), os.path.join(self.tmp, "tables")
        shutil.copytree(src, folder)
        cols, runs = T.read_table(os.path.join(src, "O08_electron_runs.tsv"))
        lines = [electron.RUN_COLUMNS]
        for r in runs:
            for arm, n in (("prose", r["prose"]), ("msfragger", r["msfragger"]), ("sage_byc", "5000")):
                lines.append([r["group"], r["unit"], r["level"], arm, arm.split("_")[0], "", "", n, "NA", "NA", "3",
                              "0.007", "0.001"])
        with open(os.path.join(folder, "O30_electron_ions.tsv"), "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join("\t".join(x) for x in lines) + "\n")
        with plt.rc_context(figures.rc_params()):
            for level, more in (("psm", 0), ("peptide", len(D.ELECTRON_ORDER))):
                before, after = (figures.fig_ids_panels(plt, figures.Tables(d), level)[0] for d in (src, folder))
                self.assertEqual(len(after.axes) - len(before.axes), more)
                self.assertEqual(after.get_size_inches()[1] > before.get_size_inches()[1], bool(more))
                if more:
                    self.assertEqual([ax.get_title() for ax in after.axes[-more:]],
                                     [figures.panel_title(g) for g in D.ELECTRON_ORDER])
                    self.assertIn(figures.VOCAB["electron_sage_byc"], [t.get_text() for t in after.texts])
                    self.assertEqual([g for g in D.ELECTRON_ORDER if g in after.facts["left_out"]], [])
                    # the first of these panels has one run: its bars are the counts of ProSE, Sage and MSFragger
                    r = [r for r in runs if r["level"] == level and r["group"] == D.ELECTRON_ORDER[0]]
                    self.assertEqual(len(r), 1)
                    for bar, n in zip(after.axes[-more].patches, (r[0]["prose"], "5000", r[0]["msfragger"]), strict=True):
                        self.assertAlmostEqual(bar.get_height(), int(n) / 1000)
                    self.assertIn("b y and c ions", after.facts["electron_sage"])
                    self.assertIn("pxd065289_frac15", after.facts["dropped_runs"])  # no MSFragger count in the fixture
            before, after = (figures.fig_fdp(plt, figures.Tables(d))[0] for d in (src, folder))
            self.assertIn("pxd011695_EThcD", before.facts["sage_not_run"])
            self.assertEqual(after.facts["sage_not_run"], "none")
            self.assertNotIn("electron_sage", before.facts)
            self.assertIn("b y and c ions", after.facts["electron_sage"])
            for fig, n in ((before, 0), (after, 9)):  # one point of Sage per electron-based run, at its FDP in %
                ax = fig.axes[0]
                first = [t.get_text() for t in ax.get_figure().axes[-1].get_xticklabels()].index("PXD011695 EThcD")
                y = [float(ln.get_ydata()[0]) for ln in ax.lines if len(ln.get_xdata()) == 1 and ln.get_marker() == "o"
                     and ln.get_xdata()[0] > first - 0.5 and to_hex(ln.get_color()) == to_hex(D.COLOUR["sage"])]
                self.assertEqual([round(v, 6) for v in y], [0.7] * n)
            plt.close("all")


if __name__ == "__main__":
    unittest.main()
