#!/bin/bash
# paper_run.sh: the paper run on the engine node (DATASETS.md section 5, run order items 6 to 11, as far as the
# driver scripts them), unattended and resumable. README.md next to this file, "The paper run", has the details.
#
#   bash paper_run.sh start      start the run as a unit of the user's systemd manager (it outlives the SSH session)
#   bash paper_run.sh status     the unit's state, the step it is in, the last lines of the progress log
#   bash paper_run.sh stop       end the run before its next step (the running step finishes)
#   bash paper_run.sh stop-now   stop the running step too: the driver records its search as interrupted, and the
#                                next start runs that step again
#   bash paper_run.sh run        the run itself, in this shell (start runs this in the unit)
#   DRY=1 bash paper_run.sh run  every driver call with --dry-run; records in <copy>/paper_run_dry, nothing marked done
#
# Run it as the benchmark's user in a login shell with a session bus (in the engine node's container: su - ubuntu),
# never in a shell in which env_native.sh was sourced. Each step logs to <records>/logs/<step>.log, writes one start
# and one end line to <records>/progress.log, and leaves <records>/done/<step> when it has ended (exit 0, or only
# engine failures that the driver recorded, e.g. Sage's failed_memory on the class II samples). A new start skips every
# step that is done, so after a stop, a reboot or a crash the run goes on where it ended. A step that ended otherwise
# (a stop signal, the disk watchdog, an error of the driver) is not marked: the run stops at a signal or the watchdog,
# and goes on after an error, which progress.log names (ERROR) and which the next start retries.
set -u
SELF=$(readlink -f "$0")
REPO=$(cd "$(dirname "$SELF")/../.." && pwd)            # <copy>/prose-paper
C=${PAPER_RUN_COPY:-$(dirname "$REPO")}                  # <copy>
L=$C/paper_run${DRY:+_dry}
UNIT=prose-paper-run
MINFREE_GB=${MINFREE_GB:-40}
P_REVISION=0331f7e   # P (DATASETS.md section 4.1): ProSE, FileConverter and EntrapmentEvaluator must print it
now() { date -u +%FT%TZ; }

case ${1:-} in
start)
  [ -z "${DRY:-}" ] || { echo "DRY=1: use 'DRY=1 bash paper_run.sh run' in this shell" >&2; exit 2; }
  if systemctl --user is-active --quiet "$UNIT"; then echo "$UNIT is already running" >&2; exit 1; fi
  mkdir -p "$L"
  rm -f "$L/STOP"
  # bash -l: the unit gets the login environment; node_env.sh is sourced inside the run. The unit does not inherit
  # this shell's environment, so the settings of this script are passed on
  SETENV=()
  for v in PAPER_RUN_COPY PAPER_RUN_ENV PAPER_RUN_RUNS PAPER_RUN_CAL MINFREE_GB; do
    [ -n "${!v:-}" ] && SETENV+=("--setenv=$v=${!v}")
  done
  systemd-run --user --unit="$UNIT" --collect -p KillMode=mixed -p TimeoutStopSec=300 "${SETENV[@]}" \
    bash -lc "exec bash '$SELF' run >> '$L/runner.out' 2>&1 < /dev/null" || exit 1
  sleep 5
  systemctl --user --no-pager status "$UNIT" | head -5
  echo "records: $L (progress.log, logs/, done/); 'bash $SELF status' shows the progress"
  exit 0 ;;
status)
  systemctl --user is-active "$UNIT" | sed "s/^/$UNIT: /"
  [ -s "$L/current" ] && echo "current step: $(cat "$L/current")"
  echo "done steps: $(ls "$L/done" 2>/dev/null | wc -l)"
  tail -n "${2:-8}" "$L/progress.log" 2>/dev/null
  exit 0 ;;
stop)
  mkdir -p "$L"; touch "$L/STOP"; echo "the run ends before its next step ($L/STOP)"; exit 0 ;;
stop-now)
  touch "$L/STOP" 2>/dev/null; systemctl --user stop "$UNIT"; systemctl --user is-active "$UNIT"; exit 0 ;;
run) ;;
*) sed -n '2,12p' "$SELF" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac

# ---------------------------------------------------------------- the run
mkdir -p "$L/logs" "$L/done"
PL=$L/progress.log
say() { echo "$(now) $*" >> "$PL"; }
TEST=${PAPER_RUN_ENV:+1}   # tests of this script only: PAPER_RUN_ENV, a file that sets B (and BW) for another machine
# shellcheck disable=SC1090
source "${PAPER_RUN_ENV:-$C/node_env.sh}" || { say "STOP: ${PAPER_RUN_ENV:-node_env.sh} refused to load"; exit 1; }
[ -n "${B:-}" ] || { say "STOP: no B (node_env.sh)"; exit 1; }
W=$(sed -n 's/.* --work \([^ ]*\).*/\1/p' <<< "$B")
[ -d "$W" ] || { say "STOP: work folder '$W' of B not found"; exit 1; }
if [ -n "${DRY:-}" ]; then B="$B --dry-run"; [ -n "${BW:-}" ] && BW="$BW --dry-run"; fi
cd "$REPO/benchmarks" || exit 1
RUNS=${PAPER_RUN_RUNS:-runs.tsv}   # tests of this script only: another run table
case $B in *"--runs "*) ;; *) [ "$RUNS" = runs.tsv ] || B="$B --runs $RUNS" ;; esac

free_gb() { df -BG --output=avail "$C" "$W" "$W/out" 2>/dev/null | tail -n +2 | tr -dc '0-9\n' | sort -n | head -1; }
watch_disk() {
  while sleep 60; do
    if [ "$(free_gb)" -lt "$MINFREE_GB" ]; then
      say "STOP: $(free_gb) GB free, below $MINFREE_GB; SIGTERM to the driver"
      touch "$L/STOP_DISK"
      pkill -TERM -u "$(id -u)" -f 'bench.py --work'
      return
    fi
  done
}
sample_mem() {  # every 30 s: the step, the summed RSS of this user's processes, the largest one, the free disk
  [ -s "$L/mem.tsv" ] || printf 'time\tstep\trss_sum_gb\ttop_rss_gb\ttop_comm\tfree_disk_gb\n' > "$L/mem.tsv"
  while sleep 30; do
    ps -u "$(id -u)" -o rss=,comm= --sort=-rss | awk -v t="$(now)" -v s="$(cat "$L/current" 2>/dev/null)" -v d="$(free_gb)" '
      NR == 1 {top = $1; comm = $2} {sum += $1}
      END {printf "%s\t%s\t%.1f\t%.1f\t%s\t%s\n", t, s, sum / 1048576, top / 1048576, comm, d}' >> "$L/mem.tsv"
  done
}
SIGNALLED= CHILD=
# systemd's stop (KillMode=mixed) sends SIGTERM to this script only: it passes it on to the running driver, which
# stops its engine and records the search as interrupted
trap 'SIGNALLED=1; [ -n "$CHILD" ] && kill -TERM "$CHILD" 2>/dev/null' TERM INT HUP
watch_disk & WD=$!
sample_mem & SM=$!
trap 'kill $WD $SM 2>/dev/null; rm -f "$L/current"' EXIT
rm -f "$L/STOP_DISK"

NOT_DONE=0
# step <label> [gate] -- <command...>: skipped when done; a gate step that does not end stops the run
step() {
  local label=$1 gate=; shift
  if [ "$1" = gate ]; then gate=1; shift; fi
  [ "$1" = -- ] && shift
  [ -e "$L/done/$label" ] && return 0
  if [ -e "$L/STOP" ]; then say "run ended before $label: STOP"; exit 4; fi
  if [ -e "$L/STOP_DISK" ] || [ -n "$SIGNALLED" ]; then say "run ended before $label: ${SIGNALLED:+signal}${SIGNALLED:-disk}"; exit 3; fi
  echo "$label" > "$L/current"
  local t0 rc; t0=$(date +%s)
  say "start $label: $*"
  "$@" > "$L/logs/$label.log" 2>&1 < /dev/null &
  CHILD=$!
  wait "$CHILD"; rc=$?
  while kill -0 "$CHILD" 2>/dev/null; do wait "$CHILD"; rc=$?; done   # a signal ends wait early: wait for the driver
  CHILD=
  local ended=
  if [ "$rc" = 0 ]; then ended="exit 0"
  elif [ -z "$gate" ] && [ "$rc" = 1 ] && grep -q "failed command(s), the other searches ran" "$L/logs/$label.log"; then
    ended="exit 1, engine failures recorded by the driver: $(grep -c '^  ' "$L/logs/$label.log")"
  fi
  if [ -n "$ended" ] && [ -z "$SIGNALLED" ] && [ ! -e "$L/STOP_DISK" ]; then
    say "end $label: $ended, $(( $(date +%s) - t0 )) s, $(free_gb) GB free"
    [ -z "${DRY:-}" ] && echo "$ended" > "$L/done/$label"
    return 0
  fi
  say "ERROR $label: exit $rc after $(( $(date +%s) - t0 )) s, not marked done ($L/logs/$label.log)"
  NOT_DONE=$((NOT_DONE + 1))
  if [ -n "$SIGNALLED" ] || [ -e "$L/STOP_DISK" ]; then say "run stopped in $label"; exit 3; fi
  if [ -n "$gate" ]; then say "STOP: $label is a check the run depends on"; exit 5; fi
}

# the search units of the run table in the driver's order: the immunopeptidomics samples, then the other runs
SAMPLES=$(awk -F'\t' 'NR == 1 { for (i = 1; i <= NF; i++) c[$i] = i; next }
                      $c["sample"] != "-" && !seen[$c["sample"]]++ { print $c["sample"] }' "$RUNS")
SINGLE=$(awk -F'\t' 'NR == 1 { for (i = 1; i <= NF; i++) c[$i] = i; next } $c["sample"] == "-" { print $c["id"] }' "$RUNS")
UNITS="$SAMPLES $SINGLE"
SINGLE_LIST=$(echo $SINGLE | tr ' ' ,)
SAMPLE_LIST=$(echo $SAMPLES | tr ' ' ,)
E="prose sage msfragger"

say "run${DRY:+ (dry)} on $(hostname); prose-paper $(git -C "$REPO" log -1 --format=%h); W $W; $(free_gb) GB free; $(nproc) CPUs"

# ---- checks the run depends on (every start)
check_clone() {
  local dirty; dirty=$(git -C "$REPO" status --porcelain --untracked-files=no) || { echo "git status failed"; return 1; }
  [ -z "$dirty" ] || { echo "the clone has changed files:"; echo "$dirty"; return 1; }
  echo "prose-paper $(git -C "$REPO" log -1 --format='%H %cd')"
}
check_P() {
  local t ok=0
  for t in ProSE FileConverter EntrapmentEvaluator; do
    "$OPENMS_BIN/$t" --version 2>&1 | grep -q "Revision: $P_REVISION" && echo "$t: Revision $P_REVISION" || { echo "$t is not P ($P_REVISION)"; ok=1; }
  done
  return $ok
}
rm -f "$L/done/check_clone" "$L/done/check_P"   # never skipped
step check_clone gate -- check_clone
step check_P gate -- check_P
rm -f "$L/done/check_clone" "$L/done/check_P"

# ---- run order item 6: task 5 on the node, in W_node (astral250pg_A2, ultra2_A2 through every stage)
if [ -n "${BW:-}" ]; then
  step A_versions gate -- $BW versions
  step A_databases gate -- $BW databases
  for id in astral250pg_A2 ultra2_A2; do
    step A_${id}_fetch gate -- $BW --only $id fetch
    step A_${id}_convert gate -- $BW --only $id convert
    for e in $E; do
      step A_${id}_${e}_search_td gate -- $BW --only $id search --engine $e --db td --timed
      step A_${id}_${e}_search_entrap gate -- $BW --only $id search --engine $e --db entrap
      for db in td entrap; do step A_${id}_${e}_count_$db gate -- $BW --only $id count --engine $e --db $db; done
    done
  done
  step A_collect gate -- $BW collect
elif [ -z "$TEST" ]; then
  say "STOP: no BW (W_node without its two vendor files, node_env.sh): task 5 cannot run"; exit 5
fi

# ---- run order items 7 and 8: the main searches (one step per engine, database and unit), counts, batch, collect
step versions gate -- $B versions
step databases gate -- $B databases
for e in $E; do
  for u in $UNITS; do step main_${e}_td_$u -- $B --only "$u" search --engine $e --db td --timed; done
  step main_${e}_count_td -- $B count --engine $e --db td
done
step collect_td -- $B collect
for db in entrap ref; do
  for e in $E; do
    for u in $UNITS; do step main_${e}_${db}_$u -- $B --only "$u" search --engine $e --db $db; done
    step main_${e}_count_$db -- $B count --engine $e --db $db
  done
done
for e in $E; do step batch_$e -- $B batch --engine $e; done
step collect_main -- $B collect

# ---- run order item 9: the arms (the timed low_memory arm first, then the untimed supplements)
if [ -n "$SAMPLE_LIST" ]; then
  for u in $SAMPLES; do
    step arm_low_memory_td_$u -- $B --only "$u" search --engine prose --db td --timed --extra '-Search:low_memory true' --tag low_memory
  done
  step arm_low_memory_count_td -- $B --only "$SAMPLE_LIST" count --engine prose --db td --tag low_memory
fi
CAL=hfx_A2,astral_A2,velos_125_R1,lumos_lfq_5192,lumos_tmt_5058,eclipse_tmtpro_10855,tims_plasma_30min
CAL=$CAL,2015_12_21_12_42_Orbitrap-Fusion-Lumos_FSN20115,pxd011695_HCD
[ -n "${PAPER_RUN_CAL:-}" ] && CAL=$PAPER_RUN_CAL   # tests of this script only
for db in td entrap; do   # task 10, the calibration supplement
  step cal_prose_cal_off_$db -- $B --only $CAL search --engine prose --db $db --extra '-Search:calibration:enabled false' --tag cal_off
  step cal_msfragger_cal1_$db -- $B --only $CAL search --engine msfragger --db $db --extra calibrate_mass=1 --tag cal1
  step cal_msfragger_cal0_$db -- $B --only $CAL search --engine msfragger --db $db --extra calibrate_mass=0 --tag cal0
  step cal_count_prose_cal_off_$db -- $B --only $CAL count --engine prose --db $db --tag cal_off
  step cal_count_msfragger_cal1_$db -- $B --only $CAL count --engine msfragger --db $db --tag cal1
  step cal_count_msfragger_cal0_$db -- $B --only $CAL count --engine msfragger --db $db --tag cal0
done
for db in td entrap; do   # task 17, the fragment-index supplement (after the timed runs, never beside one)
  step ion_index0_$db -- $B --only "$SINGLE_LIST" search --engine prose --db $db --extra '-Search:fragment:min_ion_index 0' --tag ion_index0
  step ion_index0_count_$db -- $B --only "$SINGLE_LIST" count --engine prose --db $db --tag ion_index0
done
step collect_final -- $B collect

# ---- the untimed supplements added on 2026-11-30 (DATASETS.md section 4.4): the other arrangement (O9), the q-value
# grid of the main arm (O13), the external Percolator control (O20), the prediction supplement (O21)
for u in $SAMPLES; do   # ProSE's other rescoring arrangement on the immunopeptidomics samples
  step arm_mode_joint_td_$u -- $B --only "$u" search --engine prose --db td --extra '-Search:rescore_reuse:mode joint' --tag mode_joint
done
[ -n "$SAMPLE_LIST" ] && step arm_mode_joint_count_td -- $B --only "$SAMPLE_LIST" count --engine prose --db td --tag mode_joint
for db in entrap ref; do   # EntrapmentEvaluator over the q-value grid of every counted main search
  for e in $E; do step qgrid_${e}_$db -- $B qgrid --engine $e --db $db; done
done
# external Percolator (-Y -U, seeds 1, 42, 137) on each engine's input, on the single tryptic runs: ProSE and Sage
# search once (seed 1, their Percolator input), the seeds 42 and 137 read that input; MSFragger's is the main .pin
BY=$(awk -F'\t' 'NR == 1 { for (i = 1; i <= NF; i++) c[$i] = i; next }
                 $c["sample"] == "-" && $c["ions"] == "by" { print $c["id"] }' "$RUNS")
for db in td entrap; do
  for u in $BY; do
    for e in prose sage; do
      step perc_${e}_s1_${db}_$u -- $B --only "$u" search --engine $e --db $db --rescore-external 1
      for s in 42 137; do
        step perc_${e}_s${s}_${db}_$u -- $B --only "$u" search --engine $e --db $db --rescore-external $s --pin-from per_file_percolator_s1
      done
    done
    for s in 1 42 137; do
      step perc_msfragger_s${s}_${db}_$u -- $B --only "$u" search --engine msfragger --db $db --rescore-external $s --pin-from per_file
    done
  done
  if [ -n "$BY" ]; then
    for e in $E; do
      for s in 1 42 137; do
        step perc_count_${e}_s${s}_$db -- $B --only "$(echo $BY | tr ' ' ,)" count --engine $e --db $db --tag percolator_s$s
      done
    done
  fi
done
# prediction: ProSE with PeptDeep (its instrument setting per dataset) and MSFragger with MSBooster (FragPipe 24.0:
# MSBooster 1.4.14, DIA-NN 1.8.2 beta 8; MSBOOSTER_JAR and DIANN from node_env.sh) on the datasets of DATASETS.md 4.4
PRED_RUNS=
for gi in hfx:QE astral:ThermoTOF lumos_lfq:Lumos eclipse_tmtpro:QE tims_plasma:timsTOF iprg2015:QE \
          astral_s1:ThermoTOF astral_250pg:ThermoTOF; do
  g=${gi%%:*} inst=${gi#*:}
  runs=$(awk -F'\t' -v g="$g" 'NR == 1 { for (i = 1; i <= NF; i++) c[$i] = i; next }
                                $c["group"] == g && $c["sample"] == "-" { print $c["id"] }' "$RUNS" | paste -sd,)
  [ -n "$runs" ] || continue
  PRED_RUNS=${PRED_RUNS:+$PRED_RUNS,}$runs
  for db in td entrap; do
    step pred_peptdeep_${db}_$g -- $B --only "$runs" search --engine prose --db $db --extra "-Search:peptdeep:enable true -Search:peptdeep:instrument $inst" --tag peptdeep
  done
done
if [ -n "$PRED_RUNS" ]; then
  for db in td entrap; do step pred_peptdeep_count_$db -- $B --only "$PRED_RUNS" count --engine prose --db $db --tag peptdeep; done
  if [ -n "${MSBOOSTER_JAR:-}" ] && [ -n "${DIANN:-}" ]; then
    step versions_msbooster -- $B versions   # versions.txt again, now with MSBooster and DIA-NN
    for db in td entrap; do
      for u in ${PRED_RUNS//,/ }; do
        step pred_msbooster_${db}_$u -- $B --only "$u" search --engine msfragger --db $db --msbooster --pin-from per_file
      done
      step pred_msbooster_count_$db -- $B --only "$PRED_RUNS" count --engine msfragger --db $db --tag msbooster
    done
  else
    say "ERROR pred_msbooster: MSBOOSTER_JAR or DIANN not set (node_env.sh): the MSBooster arm is not run"
    NOT_DONE=$((NOT_DONE + 1))
  fi
fi

# ---- run order items 10 and 11: the over-tuning numbers and the summary tables (the figures are drawn from the
# tables with summarize.py --figures-only on a machine with matplotlib and the fonts, README "The paper run"). The
# labels are new since the supplements above were added: a run that ended before them does these steps again
step collect_all -- $B collect
if [ -z "${DRY:-}" ]; then
  step final_overtuning_psm -- sh -c "python3 -B overtuning.py --work '$W' > '$L/overtuning_psm.txt'"
  step final_overtuning_peptide -- sh -c "python3 -B overtuning.py --work '$W' --level peptide > '$L/overtuning_peptide.txt'"
  # the tables (and report.md) for the figures, over every run; then the comparison of the development with the held-out
  # datasets (DATASETS.md 4.6), as the final-run check (--strict), whose FAILs name what is missing
  step final_summaries -- python3 -B summarize.py --work "$W" --runs "$RUNS" --out "$L/summary" --no-figures --expect-threads 16
  step final_summaries_strict -- python3 -B summarize.py --work "$W" --runs "$RUNS" --out "$L/summary_strict" --runs-counted comparison --no-figures --strict --expect-threads 16
fi
if [ "$NOT_DONE" -gt 0 ]; then say "run ended; $NOT_DONE step(s) not done (ERROR above): start again to retry them"; exit 6; fi
say "run done; $(free_gb) GB free"
