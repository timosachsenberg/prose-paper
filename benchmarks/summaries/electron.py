"""O30: Sage, and MSFragger with other ions, on the electron-based runs (DATASETS.md 4.4; not in the SPEC).

Sage 0.14.7 has no z+1 ions, so it is not in the main comparison of these runs (coverage: not_run_by_design). These
searches are a supplement (Table S6, the electron-based row of the peptide panels and Sage's points in the full FDP
figure): electron/run.sh makes them and writes counts_electron.tsv, --electron-counts reads it. Without that option
this module writes nothing and the figures are drawn as before. No other table, number or check uses these counts.
"""
from . import design as D, tables as T

HEADER = ["arm"] + T.COUNTS_HEADER
# (arm, benchmark) in counts_electron.tsv -> name in O30, ions searched, rescoring; in the order of the tables
ARMS = (
    ("sage_byc", "per_file", "sage_byc", "b,y,c", "built-in LDA"),
    ("sage_bycz", "per_file", "sage_bycz", "b,y,c,z", "built-in LDA"),
    ("sage_byc", "per_file_percolator_s1", "sage_byc_percolator", "b,y,c", "Percolator"),
    ("sage_bycz", "per_file_percolator_s1", "sage_bycz_percolator", "b,y,c,z", "Percolator"),
    ("msfragger_byc", "per_file_byc", "msfragger_byc", "b,y,c", "Percolator"),
    ("msfragger_zrad", "per_file_zrad", "msfragger_zrad", "b,y,c and z+1 defined as a series", "Percolator"),
)
MAIN = (("prose", "prose", "b,y,c,z+1", "Percolator"), ("msfragger", "msfragger", "b,y,c,z", "Percolator"))
FIGURE_ARM = "sage_byc"  # the arm the figures show: the better one for Sage on 8 of the 9 runs
RUN_COLUMNS = ["group", "unit", "level", "arm", "engine", "ions", "rescoring", "accepted", "ratio_prose",
               "ratio_msfragger", "n_fdp", "fdp_mean", "fdp_sd"]
SUMMARY_COLUMNS = ["level", "arm", "engine", "ions", "rescoring", "n_datasets", "n_runs", "vs_prose_pct",
                   "vs_msfragger_pct", "min_run_vs_msfragger_pct", "max_run_vs_msfragger_pct", "min_fdp", "max_fdp"]


def read(ctx, path):
    """{(name in O30, unit, database, level): (accepted, combined FDP)}. Stops on another header, an arm, run or
    database that is not in the design, another q-value and a row given twice."""
    names = {(a, b): (name, name.split("_")[0]) for a, b, name, _, _ in ARMS}
    units = {u.name: u for u in ctx.select_units(kinds=("electron",))}
    _, rows = T.read_tsv(path, exact_header=HEADER)
    ctx.record_input(path, "electron counts")
    out = {}
    for line, r in rows:
        name, engine = names.get((r["arm"], r["benchmark"]), (None, None))
        if name is None or r["engine"] != engine:
            T.stop(path, line, "arm", f"{r['arm']} {r['engine']} {r['benchmark']}", "an arm of electron/run.sh")
        u = units.get(r["run"])
        if u is None or r["database"] not in [u.td] + u.stems_of("shuffled"):
            T.stop(path, line, "run", f"{r['run']} {r['database']}", "an electron-based run and one of its databases")
        if r["level"] not in T.LEVELS or r["class"] != "all" or abs(float(r["q_value"]) - 0.01) >= 1e-9:
            T.stop(path, line, "level", f"{r['level']} {r['class']} {r['q_value']}", "psm or peptide, all, 0.01")
        key = (name, u.name, r["database"], r["level"])
        if key in out:
            T.stop(path, line, "row", " ".join(key), "one row per search and level")
        out[key] = (int(r["accepted"]), float(r["combined_fdp"]))
    return out


def fdp_values(ctx, counts, name, u, level):
    """The combined FDP of an arm on the run's shuffled databases; the main arms come from counts.tsv."""
    if name in ("prose", "msfragger"):
        got = [ctx.fdp(name, u, s, level) for s in u.stems_of("shuffled")]
        return [v for v in got if not T.is_missing(v)]
    # no accepted hit: the estimator prints 0, which is no estimate (as ctx.fdp)
    got = [counts.get((name, u.name, s, level)) for s in u.stems_of("shuffled")]
    return [v[1] for v in got if v is not None and v[0] > 0]


def mean_lead(rows, column):
    """100 x (mean ratio - 1): the geometric mean over the runs of each dataset, then over the datasets, each with
    equal weight (as O2)."""
    groups = [g for g in D.ELECTRON_ORDER if any(r["group"] == g for r in rows)]
    return T.lead(T.gmean(T.gmean(r[column] for r in rows if r["group"] == g) for g in groups))


def build(ctx):
    path = ctx.options.electron_counts
    if not path or not ctx.want("electron"):
        return
    counts = read(ctx, path)
    units = ctx.select_units(kinds=("electron",))
    arms = MAIN + tuple((name, name.split("_")[0], ions, rescoring) for _, _, name, ions, rescoring in ARMS)
    rows, summary, lacking = [], [], []
    for level in ctx.levels:
        for name, engine, ions, rescoring in arms:
            of_arm = []
            for u in units:
                if name == engine:
                    n = ctx.accepted(name, u, level)
                else:
                    n = counts.get((name, u.name, u.td, level), (T.Missing("not_counted"),))[0]
                if T.is_missing(n):
                    lacking.append(f"{name} {u.name} {level}")
                if name.startswith("sage_"):  # MSFragger's arms were searched against the plain database only
                    lacking += [f"{name} {s} {u.name} {level}" for s in u.stems_of("shuffled")
                                if (name, u.name, s, level) not in counts]
                fdp = fdp_values(ctx, counts, name, u, level)
                mean, sd = T.mean_sd(fdp)
                of_arm.append(dict(
                    group=u.group, unit=u.name, level=level, arm=name, engine=engine, ions=ions, rescoring=rescoring,
                    accepted=n, ratio_prose=T.ratio(n, ctx.accepted("prose", u, level)),
                    ratio_msfragger=T.ratio(n, ctx.accepted("msfragger", u, level)), n_fdp=len(fdp), fdp_mean=mean,
                    fdp_sd=sd))
            rows += of_arm
            runs = [T.lead(r["ratio_msfragger"]) for r in of_arm]
            runs = [] if any(T.is_missing(x) for x in runs) else runs
            means = [r["fdp_mean"] for r in of_arm if not T.is_missing(r["fdp_mean"])]
            none = T.Missing("NA")
            summary.append(dict(
                level=level, arm=name, engine=engine, ions=ions, rescoring=rescoring,
                n_datasets=len({r["group"] for r in of_arm}), n_runs=len(of_arm),
                vs_prose_pct=mean_lead(of_arm, "ratio_prose"), vs_msfragger_pct=mean_lead(of_arm, "ratio_msfragger"),
                min_run_vs_msfragger_pct=min(runs, default=none), max_run_vs_msfragger_pct=max(runs, default=none),
                min_fdp=min(means, default=none), max_fdp=max(means, default=none)))
    note = ("supplementary searches of the electron-based runs, not in the main comparison (DATASETS.md 4.4); accepted "
            "at 1% FDR on the plain database; FDP: combined estimator, mean and SD over the shuffled databases")
    ctx.write_table("O30_electron_ions", RUN_COLUMNS, rows, header_note=note)
    ctx.write_table("O30_electron_ions_summary", SUMMARY_COLUMNS, summary, header_note=note + "; *_pct: 100 x (arm / "
                    "engine - 1), each dataset with equal weight; min and max over the runs")
    ctx.check("WARN" if lacking else "PASS", "O30", f"{len(lacking)} count(s) missing: {T.list_text(lacking)}"
              if lacking else f"every electron-based run counted in {len(arms)} arms")
