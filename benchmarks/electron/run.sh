#!/bin/bash
# The supplementary searches of the nine electron-based runs (DATASETS.md section 4.4, Table S6): Sage 0.14.7, which has
# no z+1 ions, with b, y, c and with b, y, c, z ions; MSFragger 4.4.1 without z ions, and with the z+1 ions defined
# explicitly as a further series. Not timed.
#
#   bash electron/run.sh W E [JOBS]
#
# W     work folder of the benchmark with mzml/ and db/ (benchmarks/README.md); it is only read
# E     output folder; every arm and run gets its own work folder E/<arm>/<run>, so searches can run side by side
# JOBS  searches at the same time, 16 threads each (default 1). MEM_GB: memory cap per search (default 200)
# Tools as for bench.py: OPENMS_BIN, SAGE, MSFRAGGER_JAR, PERCOLATOR. A search that ended ok is not run again.
#
# Writes E/counts_electron.tsv: counts.tsv of every work folder with the arm in front, for
#   summarize.py --electron-counts E/counts_electron.tsv        (O30: Table S6, FigS1, FigS4)
set -euo pipefail
[ $# -ge 2 ] || { sed -n '2,14p' "$0"; exit 2; }
HERE=$(cd "$(dirname "$0")/.." && pwd)
W=$(cd "$1" && pwd); mkdir -p "$2"; E=$(cd "$2" && pwd); JOBS=${3:-1}; MEM_GB=${MEM_GB:-200}
export HERE W E MEM_GB

one() { # arm, run
  local arm=$1 id=$2 dir="$E/$1/$2" db ions failed=0
  mkdir -p "$dir/mzml" "$dir/db"
  ln -sf "$W/mzml/$id.mzML" "$dir/mzml/"
  ln -sf "$W"/db/*_td.fasta "$dir/db/"
  step() { # name of the log, then the options of bench.py
    local name=$1; shift
    python3 -B "$HERE/bench.py" --work "$dir" --only "$id" --mem-gb "$MEM_GB" "$@" >> "$dir/$name.log" 2>&1 \
      || { echo "$arm $id: $name failed ($dir/$name.log)" >&2; failed=1; return 1; }
  }
  search() { # name, then the options of bench.py; done.<name> marks a search that ended ok
    local name=$1; shift
    [ -f "$dir/done.$name" ] || { step "search.$name" "$@" && touch "$dir/done.$name"; }
  }
  case $arm in
    sage_*)
      [ "$arm" = sage_byc ] && ions=b,y,c || ions=b,y,c,z
      for db in td entrap; do
        search lda.$db --sage-electron $ions search --engine sage --db $db &&
          step count --sage-electron $ions count --engine sage --db $db
        search percolator.$db --sage-electron $ions search --engine sage --db $db --rescore-external 1 &&
          step count --sage-electron $ions count --engine sage --db $db --tag percolator_s1
      done ;;
    msfragger_byc)
      search td search --engine msfragger --db td --tag byc --extra fragment_ion_series=b,y,c &&
        step count count --engine msfragger --db td --tag byc ;;
    msfragger_zrad) # the offset counts from the sum of the residues: z+1 = y (+18.010565) - 16.018724
      search td search --engine msfragger --db td --tag zrad \
        --extra "fragment_ion_series=b,y,c ion_series_definitions='zx C 1.991841'" &&
        step count count --engine msfragger --db td --tag zrad ;;
  esac
  step collect collect
  echo "$(date +%T) $arm $id $([ $failed = 0 ] && echo ok || echo FAILED)"
  return $failed
}
export -f one

arms="sage_byc sage_bycz msfragger_byc msfragger_zrad"
runs=$(awk -F'\t' 'NR == 1 { for (i = 1; i <= NF; i++) c[$i] = i; next } $c["ions"] == "bycz" { print $c["id"] }' "$HERE/runs.tsv")
todo=$runs
[ -z "${ONLY:-}" ] || todo=$(tr ',' '\n' <<< "$ONLY") # ONLY=<run>,...: search only these runs
status=0
for arm in $arms; do for id in $todo; do echo "$arm $id"; done; done |
  xargs -P "$JOBS" -L 1 bash -c 'one "$0" "$1"' || status=1
{
  first=1
  for arm in $arms; do for id in $runs; do
    f="$E/$arm/$id/counts.tsv"; [ -f "$f" ] || continue
    [ $first = 0 ] || { printf 'arm\t'; head -n 1 "$f"; first=0; }
    tail -n +2 "$f" | sed "s/^/$arm\t/"
  done; done
} > "$E/counts_electron.tsv"
echo "$(($(wc -l < "$E/counts_electron.tsv") - 1)) rows in $E/counts_electron.tsv"
exit $status
