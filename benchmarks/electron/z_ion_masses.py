#!/usr/bin/env python3
"""Which mass do ProSE, Sage and MSFragger give to a z ion? Measured on synthetic spectra (Methods S1; DATASETS.md 4.4).

  python3 -B electron/z_ion_masses.py --work D --fragger-params W/out/msfragger/per_file/pxd065289_frac5/pxd065289_human_td/fragger.params

Every spectrum of the sweep holds one ladder: all C-terminal fragments of a peptide at the y ion + d, charge 1. d runs from -20 to
+2 Da in steps of 0.004 Da, so the d at which an engine matches the whole ladder is the offset of its z ions from the
y ions: -17.0265 for y - NH3, -16.0187 for the radical z+1 ion. ProSE also scores the y ions themselves, so it has a
second range at 0. Fragment tolerance 0.008 Da, no calibration. Six further spectra per peptide (single b, c, y and z
ladders and both z ladders together) are searched, too, but not evaluated.
Tools as for bench.py: OPENMS_BIN, SAGE, MSFRAGGER_JAR. --fragger-params: MSFragger's parameter file of a search of the
benchmark; without it MSFragger is left out. The offsets go to the screen and to D/z_ion_masses.tsv.
"""
import argparse
import base64
import csv
import json
import os
import random
import re
import struct
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
PARAMS = os.path.join(HERE, "..", "..", "datasets", "params", "pxd065289_etcid_ot.ini")


def spectra(work):
    """syn.mzML, its database syn_td.fasta and syn.tsv (scan, peptide, label, d, length of the ladder)."""
    M = dict(G=57.021464,A=71.037114,S=87.032028,P=97.052764,V=99.068414,T=101.047679,L=113.084064,N=114.042927,
             D=115.026943,Q=128.058578,K=128.094963,E=129.042593,H=137.058912,F=147.068414,R=156.101111,Y=163.063329,W=186.079313)
    H2O, PR = 18.010565, 1.007276
    CONV, RAD, C_ = -17.026549, -16.018724, 17.026549
    pep = ["SAVTDLEFGHWNAEVLTK", "TGELNVADYFSQHEVLAR"]
    random.seed(7)
    def rnd(n): return "".join(random.choice("GASVTLNDQEHFYW") for _ in range(n))
    with open(work + "/syn_td.fasta", "w") as f:
        for i in range(400):
            s = "".join(rnd(random.randint(7, 22)) + random.choice("KR") for _ in range(12))
            if i < len(pep): s = s + pep[i] + rnd(12) + "K"
            # decoy: each tryptic peptide reversed but for its last residue
            d, cur = "", ""
            for a in s:
                cur += a
                if a in "KR": d += cur[:-1][::-1] + a; cur = ""
            f.write(f">sp|T{i:04d}|T{i:04d}_SYN t\n{s}\n>DECOY_sp|T{i:04d}|T{i:04d}_SYN d\n{d}\n")
    def arr(v, acc, name, unit):
        b = base64.b64encode(struct.pack("<%dd" % len(v), *v)).decode()
        return (f'<binaryDataArray encodedLength="{len(b)}"><cvParam cvRef="MS" accession="MS:1000523" name="64-bit float" value=""/>'
                f'<cvParam cvRef="MS" accession="MS:1000576" name="no compression" value=""/><cvParam cvRef="MS" accession="{acc}" name="{name}" value="" {unit}/>'
                f'<binary>{b}</binary></binaryDataArray>')
    MZU = 'unitCvRef="MS" unitAccession="MS:1000040" unitName="m/z"'; INU = 'unitCvRef="MS" unitAccession="MS:1000131" unitName="number of detector counts"'
    specs = []   # peptide, label, d, peaks
    lo, hi, step = -20.0, 2.0, 0.004
    for p in pep:
        y = []; m = 0.0
        for a in reversed(p[1:]): m += M[a]; y.append(m + H2O + PR)
        b = []; m = 0.0
        for a in p[:-1]: m += M[a]; b.append(m + PR)
        for k in range(int(round((hi - lo) / step)) + 1):
            d = lo + k * step
            specs.append((p, "sweep", d, [x + d for x in y]))
        for lab, ds in (("conventional_only", [CONV]), ("radical_only", [RAD]), ("both", [CONV, RAD])):
            specs.append((p, lab, 0.0, sorted(x + d for x in y for d in ds)))
        specs.append((p, "b_ions", 0.0, b)); specs.append((p, "c_ions", 0.0, [x + C_ for x in b]))
        specs.append((p, "y_ions", 0.0, y))
    with open(work + "/syn.mzML", "w") as f, open(work + "/syn.tsv", "w") as t:
        t.write("scan\tpeptide\tlabel\td\tladder\n")
        f.write('<?xml version="1.0" encoding="utf-8"?>\n<mzML xmlns="http://psi.hupo.org/ms/mzml" version="1.1.0" id="syn"><cvList count="2">'
         '<cv id="MS" fullName="PSI-MS" version="4.1" URI="https://raw.githubusercontent.com/HUPO-PSI/psi-ms-CV/master/psi-ms.obo"/>'
         '<cv id="UO" fullName="UO" version="1" URI="http://ontologies.berkeleybop.org/uo.obo"/></cvList>'
         '<fileDescription><fileContent><cvParam cvRef="MS" accession="MS:1000580" name="MSn spectrum" value=""/></fileContent></fileDescription>'
         '<softwareList count="1"><software id="s" version="1"><cvParam cvRef="MS" accession="MS:1000799" name="custom unreleased software tool" value="synth"/></software></softwareList>'
         '<instrumentConfigurationList count="1"><instrumentConfiguration id="IC1"><cvParam cvRef="MS" accession="MS:1000031" name="instrument model" value=""/>'
         '<componentList count="3"><source order="1"><cvParam cvRef="MS" accession="MS:1000073" name="electrospray ionization" value=""/></source>'
         '<analyzer order="2"><cvParam cvRef="MS" accession="MS:1000484" name="orbitrap" value=""/></analyzer><detector order="3"><cvParam cvRef="MS" accession="MS:1000624" name="inductive detector" value=""/></detector></componentList>'
         '</instrumentConfiguration></instrumentConfigurationList><dataProcessingList count="1"><dataProcessing id="dp"><processingMethod order="0" softwareRef="s"><cvParam cvRef="MS" accession="MS:1000544" name="Conversion to mzML" value=""/></processingMethod></dataProcessing></dataProcessingList>'
         f'<run id="r" defaultInstrumentConfigurationRef="IC1"><spectrumList count="{len(specs)}" defaultDataProcessingRef="dp">\n')
        for i, (p, lab, d, pk) in enumerate(specs):
            n = i + 1; z = 2; mz = (sum(M[a] for a in p) + H2O) / z + PR
            it = [1000.0 + 10 * ((7 * j) % 11) for j in range(len(pk))]
            t.write(f"{n}\t{p}\t{lab}\t{d:.4f}\t{len(p) - 1}\n")
            f.write(f'<spectrum index="{i}" id="controllerType=0 controllerNumber=1 scan={n}" defaultArrayLength="{len(pk)}"><cvParam cvRef="MS" accession="MS:1000580" name="MSn spectrum" value=""/>'
             f'<cvParam cvRef="MS" accession="MS:1000511" name="ms level" value="2"/><cvParam cvRef="MS" accession="MS:1000130" name="positive scan" value=""/><cvParam cvRef="MS" accession="MS:1000127" name="centroid spectrum" value=""/>'
             f'<scanList count="1"><cvParam cvRef="MS" accession="MS:1000795" name="no combination" value=""/><scan instrumentConfigurationRef="IC1"><cvParam cvRef="MS" accession="MS:1000016" name="scan start time" value="{n*0.005:.4f}" unitCvRef="UO" unitAccession="UO:0000031" unitName="minute"/>'
             '<cvParam cvRef="MS" accession="MS:1000512" name="filter string" value="FTMS + p NSI d Full ms2 @etd50.00"/>'
             '<scanWindowList count="1"><scanWindow><cvParam cvRef="MS" accession="MS:1000501" name="scan window lower limit" value="50" '+MZU+'/><cvParam cvRef="MS" accession="MS:1000500" name="scan window upper limit" value="2500" '+MZU+'/></scanWindow></scanWindowList></scan></scanList>'
             f'<precursorList count="1"><precursor><isolationWindow><cvParam cvRef="MS" accession="MS:1000827" name="isolation window target m/z" value="{mz:.6f}" {MZU}/><cvParam cvRef="MS" accession="MS:1000828" name="isolation window lower offset" value="0.8" {MZU}/><cvParam cvRef="MS" accession="MS:1000829" name="isolation window upper offset" value="0.8" {MZU}/></isolationWindow>'
             f'<selectedIonList count="1"><selectedIon><cvParam cvRef="MS" accession="MS:1000744" name="selected ion m/z" value="{mz:.6f}" {MZU}/><cvParam cvRef="MS" accession="MS:1000041" name="charge state" value="{z}"/><cvParam cvRef="MS" accession="MS:1000042" name="peak intensity" value="1000000" {INU}/></selectedIon></selectedIonList>'
             '<activation><cvParam cvRef="MS" accession="MS:1000598" name="electron transfer dissociation" value=""/></activation></precursor></precursorList>'
             f'<binaryDataArrayList count="2">{arr(pk, "MS:1000514", "m/z array", MZU)}{arr(it, "MS:1000515", "intensity array", INU)}</binaryDataArrayList></spectrum>\n')
        f.write('</spectrumList>\n</run>\n</mzML>\n')


def run(cmd, folder, **env):
    with open(os.path.join(folder, "log"), "w") as log:
        subprocess.run(cmd, cwd=folder, stdout=log, stderr=subprocess.STDOUT, check=True, env={**os.environ, **env})


def folder_of(work, name):
    path = os.path.join(work, name)
    os.makedirs(path, exist_ok=True)
    return path


def sage(work):
    """{scan: (peptide, matched fragments)} of Sage with z ions only."""
    d = folder_of(work, "sage")
    config = {
        "database": {"enzyme": {"missed_cleavages": 2, "min_len": 7, "max_len": 40, "cleave_at": "KR", "restrict": None,
                                "c_terminal": True},
                     "ion_kinds": ["z"], "decoy_tag": "DECOY_", "generate_decoys": False,
                     "fasta": os.path.join(work, "syn_td.fasta"), "fragment_min_mz": 50.0, "fragment_max_mz": 3000.0,
                     "static_mods": {}, "variable_mods": {}},
        "precursor_tol": {"ppm": [-20, 20]}, "fragment_tol": {"da": [-0.008, 0.008]}, "precursor_charge": [2, 4],
        "isotope_errors": [0, 0], "min_matched_peaks": 4, "min_peaks": 5, "max_peaks": 300, "deisotope": False,
        "predict_rt": False, "report_psms": 1}
    with open(os.path.join(d, "sage.json"), "w") as f:
        json.dump(config, f, indent=1)
    run([os.environ.get("SAGE", "sage"), "sage.json", "-o", d, "--disable-telemetry-i-dont-want-to-improve-sage",
         os.path.join(work, "syn.mzML")], d)
    with open(os.path.join(d, "results.sage.tsv"), encoding="utf-8") as f:
        return {int(r["scannr"].split("scan=")[-1]): (r["peptide"], int(r["matched_peaks"]))
                for r in csv.DictReader(f, delimiter="\t")}


def msfragger(work, params):
    """The same of MSFragger with z ions only, its other parameters from a search of the benchmark."""
    d = folder_of(work, "msfragger")
    new = {"database_name": os.path.join(work, "syn_td.fasta"), "num_threads": "4", "calibrate_mass": "0",
           "deisotope": "0", "deneutralloss": "0", "remove_precursor_peak": "0", "fragment_mass_tolerance": "0.008",
           "fragment_mass_units": "0", "fragment_ion_series": "z", "ion_series_definitions": "", "output_format": "tsv",
           "minimum_peaks": "5", "use_topN_peaks": "300", "output_max_expect": "1000000", "clip_nTerm_M": "0",
           "min_matched_fragments": "4"}
    lines = []
    with open(params, encoding="utf-8") as f:
        for line in f:
            key = line.split("=")[0].strip()
            lines.append(f"{key} = {new.pop(key)}\n" if key in new else line)
    with open(os.path.join(d, "fragger.params"), "w", encoding="utf-8") as f:
        f.writelines(lines + [f"{k} = {v}\n" for k, v in new.items()])
    link = os.path.join(d, "syn.mzML")  # MSFragger writes its results next to the input
    if not os.path.lexists(link):
        os.symlink(os.path.join(work, "syn.mzML"), link)
    run(["java", "-Xmx8g", "-jar", os.path.abspath(os.environ["MSFRAGGER_JAR"]), "fragger.params", "syn.mzML"], d)
    with open(os.path.join(d, "syn.tsv"), encoding="utf-8") as f:
        return {int(r["scannum"]): (r["peptide"], int(r["num_matched_ions"])) for r in csv.DictReader(f, delimiter="\t")}


def prose(work):
    """The same of ProSE with its ions for electron-activated spectra; matched C-terminal ions."""
    d = folder_of(work, "prose")
    out = os.path.join(d, "syn.idXML")
    run([os.path.join(os.environ["OPENMS_BIN"], "ProSE"), "-ini", PARAMS, "-in", os.path.join(work, "syn.mzML"),
         "-database", os.path.join(work, "syn_td.fasta"), "-out", out, "-threads", "8", "-Search:rescore", "false",
         "-Search:fragment:mass_tolerance", "0.008", "-Search:fragment:mass_tolerance_unit", "Da",
         "-Search:calibration:enabled", "false"], d)
    hits = {}
    with open(out, encoding="utf-8") as f:
        text = f.read()
    for block in re.findall(r"<PeptideIdentification .*?</PeptideIdentification>", text, re.S):
        hit = re.search(r"<PeptideHit .*?</PeptideHit>", block, re.S).group(0)
        hits[int(re.search(r'spectrum_reference="[^"]*scan=(\d+)', block).group(1))] = (
            re.search(r'sequence="([^"]*)"', hit).group(1),
            int(re.search(r'name="matched_suffix_ions" value="(\d+)"', hit).group(1)))
    return hits


def offsets(work, hits):
    """The ranges of d in which at least 90% of the right peptide's ladder is matched."""
    with open(os.path.join(work, "syn.tsv"), encoding="utf-8") as f:
        info = {int(r["scan"]): r for r in csv.DictReader(f, delimiter="\t")}
    good = sorted({float(info[s]["d"]) for s, (peptide, n) in hits.items()
                   if info[s]["label"] == "sweep" and peptide == info[s]["peptide"] and n >= 0.9 * int(info[s]["ladder"])})
    bands = []
    for d in good:
        if bands and d - bands[-1][1] < 0.0061:
            bands[-1][1] = d
        else:
            bands.append([d, d])
    return bands


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--work", required=True)
    p.add_argument("--fragger-params")
    a = p.parse_args()
    work = os.path.abspath(a.work)
    os.makedirs(work, exist_ok=True)
    spectra(work)
    engines = [("ProSE", lambda: prose(work)), ("Sage", lambda: sage(work))]
    if a.fragger_params:
        engines.append(("MSFragger", lambda: msfragger(work, os.path.abspath(a.fragger_params))))
    rows = ["engine\tfrom\tto\tcentre"]
    for name, search in engines:
        for lo, hi in offsets(work, search()):
            rows.append(f"{name}\t{lo:.3f}\t{hi:.3f}\t{(lo + hi) / 2:.3f}")
    with open(os.path.join(work, "z_ion_masses.tsv"), "w", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")
    print("Offset of the matched ladder from the y ions (Da)", *rows, sep="\n")


if __name__ == "__main__":
    main()
