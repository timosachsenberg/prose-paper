#!/usr/bin/env bash
# The thread scaling (FigS7; datasets/DATASETS.md section 4.3, benchmark 3) on a node without the node build of P and
# without sudo: P is its native copy (tools/openms-0331f7eff4, unpacked from tools/openms-0331f7eff4-native.tar.gz),
# with the system libraries that the node lacks in tools/syslib_node/ (taken from P's Ubuntu 24.04 image, recorded with
# their SHA256 in the record). Decided 2026-12-12 (DATASETS.md section 5). Unattended: `start` runs everything in a
# user systemd unit, which an SSH disconnect does not stop (the user needs Linger=yes).
#
# usage: scaling_native.sh <root> start|run|status|record [--mem-gb N]
#                          [--grid 192,128,96,64,32,16,8,4,2,1]
#                          [--engines prose,sage,msfragger]
#   <root>   a folder of its own (a work folder of another run is refused); holds prose-paper/ (the repository),
#            tools/ (env.sh, sage-v0.14.7/, msfragger/, percolator-3.09/, openms-0331f7eff4/, syslib_node/, and java/,
#            a copy of OpenJDK, where the node has no Java) and
#            work/ (mzml/hfx_A2.mzML, db/hye_td.fasta); the record goes to
#            <root>/scaling_run/ (log, progress.log, machine.txt, done/), the results to <root>/work (out/, timings.tsv,
#            coverage.tsv, versions.txt, commands.log)
#   start    starts `run` as the user unit prose-scaling (again after a stop: the engines with a done marker are skipped)
#   run      the checks, then bench.py versions and bench.py scaling per engine (in the foreground; on a node without
#            Linger: setsid nohup scaling_native.sh <root> run, if user scopes work there after the logout)
#   status   the unit's state and the end of progress.log
#   record   writes the machine record again (scaling_run/machine_record.txt), in the form of prepare_node.sh's
#            machine.txt (summarize.py --machine)
# bench.py pins n threads to CPUs 0..n-1. They must be n different physical cores; only above the number of cores of the
# node may they hold SMT siblings, and then they must cover every core. machine.txt says which counts share cores.
set -Eeuo pipefail

die() { echo "scaling_native.sh: $*" >&2; exit 1; }
[ $# -ge 2 ] || die "usage: scaling_native.sh <root> start|run|status|record [--mem-gb N] [--grid ...] [--engines ...]"
R=$(cd "$1" && pwd) || die "no folder $1"
CMD=$2; shift 2
MEM_GB=200 GRID=192,128,96,64,32,16,8,4,2,1 ENGINES=prose,sage,msfragger
while [ $# -gt 0 ]; do
  case $1 in
    --mem-gb) MEM_GB=$2; shift 2 ;;
    --grid) GRID=$2; shift 2 ;;
    --engines) ENGINES=$2; shift 2 ;;
    *) die "unknown option $1" ;;
  esac
done
L=$R/scaling_run W=$R/work REPO=$R/prose-paper T=$R/tools
NATIVE=$T/openms-0331f7eff4 LIBS=$T/syslib_node UNIT=prose-scaling
mkdir -p "$L/done"
progress() { echo "$(date -u '+%F %T') $*" >> "$L/progress.log"; echo "$*"; }

# the machine record in the form of prepare_node.sh's machine.txt (summarize.py --machine reads it: role, memory cap,
# RAM, CPU, OS, the cap check), with the scaling run's own lines at the end of its head
write_record() {
  local out
  out=$(timeout 120 systemd-run --user --scope --quiet -p "MemoryMax=${MEM_GB}G" -p MemorySwapMax=0 -- sh -c \
    'c=/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup); cat "$c/memory.max" "$c/memory.swap.max"')
  {
    echo "# scaling_native.sh, $(date -Is)"
    echo "host: $(hostname -f 2> /dev/null || hostname)"
    echo "role: scaling"
    echo "memory cap: --mem-gb $MEM_GB"
    echo "grid: $GRID"
    echo "P of the timed runs: native copy $NATIVE, with the libraries of P's image (Ubuntu 24.04) in $LIBS"
    echo "malloc settings of this shell: $(env | grep -E '^(MALLOC_[A-Z_]*|GLIBC_TUNABLES)=' | paste -sd ' ' - | grep . || echo "none, the defaults of glibc")"
    echo "governor: $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2> /dev/null || echo unknown)"
    echo "boost: $(cat /sys/devices/system/cpu/cpufreq/boost 2> /dev/null || echo unknown)"
    echo "load: $(cut -d' ' -f1-3 /proc/loadavg)"
    echo; echo "## RAM"; grep -E '^(MemTotal|SwapTotal):' /proc/meminfo
    echo; echo "## CPU"; lscpu
    echo "SMT control: $(cat /sys/devices/system/cpu/smt/control 2> /dev/null || echo unknown)"
    echo; echo "## OS"; grep '^PRETTY_NAME=' /etc/os-release || true; uname -srvm; ldd --version 2>&1 | sed -n 1p
    echo; echo "## storage of $W"; df -hT "$W"; findmnt -T "$W" || true; lsblk -d -o NAME,MODEL,SIZE,ROTA,TRAN || true
    echo; echo "## machine model"; cat /sys/devices/virtual/dmi/id/{sys_vendor,product_name,bios_version,bios_date} 2> /dev/null || true
    for x in /sys/devices/system/node/node[0-9]*; do grep MemTotal "$x/meminfo" || true; done
    echo "transparent huge pages: $(cat /sys/kernel/mm/transparent_hugepage/enabled 2> /dev/null || echo unknown)"
    echo; echo "## software"; python3 --version; { java -version 2>&1 || echo "java: not found"; } | sed -n 1p; git --version
    echo; echo "## libraries added to P's native copy"; (cd "$LIBS" && sha256sum ./*)
    echo; echo "## cgroup"; stat -f -c %T /sys/fs/cgroup; cat /sys/fs/cgroup/cgroup.controllers 2> /dev/null || true
    echo; echo "## memory cap check (systemd-run --user --scope, MemoryMax=${MEM_GB}G, MemorySwapMax=0)"; echo "$out"
  } > "$1"
}

case $CMD in
  record)  # the machine record again, e.g. after the run (machine_record.txt; the run's own is machine.txt)
    write_record "$L/machine_record.txt"; cat "$L/machine_record.txt"
    exit 0 ;;
  status)
    systemctl --user show "$UNIT" -p ActiveState -p SubState -p ExecMainStatus 2>/dev/null || true
    tail -n 20 "$L/progress.log" 2>/dev/null || echo "no progress.log yet"
    exit 0 ;;
  start)
    systemctl --user is-active -q "$UNIT" && die "the unit $UNIT runs already"
    systemctl --user reset-failed "$UNIT" 2>/dev/null || true
    loginctl show-user "$(id -un)" -p Linger | grep -qx Linger=yes || die "Linger is off: the unit would stop at logout"
    systemd-run --user --unit "$UNIT" --collect -p KillMode=control-group \
      -p StandardOutput="append:$L/log" -p StandardError="append:$L/log" \
      bash "$(readlink -f "$0")" "$R" run --mem-gb "$MEM_GB" --grid "$GRID" --engines "$ENGINES"
    echo "started the unit $UNIT; the log: $L/log, the steps: $L/progress.log"
    exit 0 ;;
  run) ;;
  *) die "unknown command $CMD" ;;
esac

# a work folder of another run (its results, timings or commands) is refused: the driver would add to its tables and
# empty its search folders of the same name
if [ ! -e "$L/owner" ]; then
  for x in out timings.tsv coverage.tsv commands.log versions.txt; do
    [ ! -e "$W/$x" ] || die "$W/$x exists, but this work folder was not started by scaling_native.sh: give a new <root>"
  done
  echo "work folder $W of scaling_native.sh, first run $(date -u '+%F %T') UTC" > "$L/owner"
fi
progress "run: grid $GRID, --mem-gb $MEM_GB, engines $ENGINES"
# ---------------------------------------------------------------- the environment: tools, then P's native copy
case "${LD_LIBRARY_PATH:-}" in *openms-*) die "LD_LIBRARY_PATH already names an OpenMS copy" ;; esac
[ -z "${LD_PRELOAD:-}" ] || die "LD_PRELOAD is set; every timed run would load it"
source "$T/env.sh"
unset MSBOOSTER_JAR DIANN   # not part of the thread scaling
source "$NATIVE/env_native.sh"
export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$LIBS"
export PATH="$NATIVE/dotnet:$PATH"
[ ! -x "$T/java/bin/java" ] || export PATH="$T/java/bin:$PATH"

# ---------------------------------------------------------------- the checks, recorded in machine.txt
M=$L/machine.txt
write_record "$M"
cat "$M"

# every thread count: CPUs 0..n-1 are n different cores, or all cores of the node where n is larger than their number;
# taskset gets the CPUs of the highest count in a scope of this user
cores_of() { lscpu -p=CPU,CORE,SOCKET | grep -v '^#' | awk -F, -v n="$1" '$1 < n {print $3 "/" $2}' | sort -u | wc -l; }
all_cores=$(cores_of 1000000) smt=
for n in $(tr ',' '\n' <<< "$GRID" | sort -n); do
  [ "$n" -le "$(nproc --all)" ] || die "$n threads, but the node has $(nproc --all) CPUs"
  want=$((n < all_cores ? n : all_cores)) cores=$(cores_of "$n")
  [ "$cores" -eq "$want" ] || die "CPUs 0-$((n - 1)) are $cores different cores, not $want (SMT siblings among them?)"
  [ "$n" -le "$all_cores" ] || smt="$smt $n"
done
got=$(systemd-run --user --scope -q taskset -c "0-$((n - 1))" grep Cpus_allowed_list /proc/self/status | awk '{print $2}')
[ "$got" = "0-$((n - 1))" ] || die "taskset gets CPUs $got in a scope of this user, not 0-$((n - 1))"
echo "CPUs 0-$((n - 1)): $cores different cores of $all_cores, all of them got by taskset in a user scope; thread counts that share cores (SMT):${smt:- none}" >> "$M"

# P: every library found, libOpenMS from the native copy, the frozen revision
for t in ProSE FileConverter EntrapmentEvaluator; do
  ! ldd "$OPENMS_BIN/$t" | grep -q "not found" || die "$t: a library is not found: $(ldd "$OPENMS_BIN/$t" | grep 'not found')"
done
lib=$(ldd "$OPENMS_BIN/ProSE" | awk '$1 == "libOpenMS.so" {print $3}')
[ "$(realpath "$lib")" = "$(realpath "$NATIVE/OpenMS/lib/libOpenMS.so")" ] || die "ProSE loads libOpenMS.so from $lib"
help=$("$OPENMS_BIN/ProSE" --help 2>&1)   # not piped to grep -q, which closes the pipe at the match (SIGPIPE, pipefail)
[[ $help == *"Revision: 0331f7e"* ]] || die "ProSE is not revision 0331f7e"

# the inputs against the repository's lists
(cd "$W/mzml" && grep -E ' \*?(\./)?hfx_A2\.mzML$' "$REPO/datasets/mzml.sha256" | sed 's#  .*#  hfx_A2.mzML#' | sha256sum -c --strict -) \
  || die "work/mzml/hfx_A2.mzML differs from datasets/mzml.sha256"
(cd "$W/db" && grep -hE '[ */]hye_td\.fasta$' "$REPO"/datasets/*_dbs.sha256 | head -1 | sed 's#  .*#  hye_td.fasta#' | sha256sum -c --strict -) \
  || die "work/db/hye_td.fasta differs from the lists in datasets/"
echo "machine: passed" >> "$M"
progress "checks passed"

B=(python3 "$REPO/benchmarks/bench.py" --work "$W" --mem-gb "$MEM_GB")
"${B[@]}" versions
for e in ${ENGINES//,/ }; do
  if [ -e "$L/done/$e" ]; then progress "skip $e (done)"; continue; fi
  progress "start $e (load $(cut -d' ' -f1-3 /proc/loadavg))"
  set +e
  "${B[@]}" scaling --engine "$e" --grid "$GRID"
  code=$?
  set -e
  progress "end $e: exit $code (load $(cut -d' ' -f1-3 /proc/loadavg))"
  [ $code -eq 0 ] && touch "$L/done/$e"
done
"${B[@]}" collect   # coverage.tsv, which summarize.py --scaling-work reads with timings.tsv and versions.txt
progress "end"
