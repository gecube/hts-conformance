"""Benchmarks the ports against samtools 1.25 by spec/perf.tsv and checks the budgets there.

Each row runs on the oracle and on each port in the same run, interleaved (one repetition of every implementation,
then the next), and the ports are compared with samtools as ratios of medians: wall time, CPU (user + sys) and peak
RSS, taken with wait4(2). The result goes to harness/out/perf-<set>.json; --write-md puts the table into
PERFORMANCE.md.

  python3 -I harness/bench.py                         # the perf set (corpus/gen.sh --perf), every row
  python3 -I harness/bench.py --set ci                 # the normal corpus's 1M-read inputs (CI)
  python3 -I harness/bench.py --case 'view_|index' --threads 4 --impl go --reps 3

A run needs an idle machine: it refuses to start while the 1-minute load average is above --max-load or a heavy
process runs (the harness, cargo/rustc, go builds, swift, make, another samtools), and waits (then reruns) a row that
such a process overlapped. With HTS_BENCH_LOCK set, the file named there is held while benchmarking, so other work
that honours it can wait; it is released at exit and between rows after --lock-max seconds. --tolerate REGEX names
busy processes that are not ours to stop (a system daemon stuck on one core): they do not count as heavy, and the
result records them with their CPU at the start, next to --max-load.

Status per port and row: ok (within budget), short (samtools took less than min_wall: only RSS is checked), gap (over
budget, but within --regress of the recorded baseline, spec/perf-baseline-<set>-<platform>.json), over (over budget,
no baseline), regress (worse than the baseline by more than --regress), error (exit status differs from samtools'). The
exit status is 1 when any row is over, regress or error. --slack F multiplies the budgets and baselines (CI: noisy
runners). --update-baseline writes the baseline from this run.
"""
import argparse
import atexit
import datetime
import json
import os
import platform
import random
import re
import shlex
import signal
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.path.join(ROOT, "spec/perf.tsv")
OUT = os.path.join(ROOT, "harness/out")
SETS = {"perf": os.path.join(ROOT, "corpus/perf"), "ci": os.path.join(ROOT, "corpus/data")}
BIN = {"c": os.path.join(ROOT, "oracle/prefix/bin/samtools"),
       "rs": os.environ.get("SAMTOOLS_RS", os.path.join(os.path.dirname(ROOT), "samtools-rs/target/release/samtools")),
       "go": os.environ.get("SAMTOOLS_GO", os.path.join(os.path.dirname(ROOT), "samtools-go/bin/samtools"))}
HEAVY = re.compile(r"harness/diff\.py|harness/bench\.py|\bcargo\b|\brustc\b|\bgo (build|test|vet|run)\b|/compile |"
                   r"/link |swift-frontend|swift-build|\bmake\b|\bclang\b|\bld\b|samtools|bcftools|synth\w*\.py|\bbgzip\b")
MIB = 2 ** 20
TOLERATE = None  # --tolerate: compiled regular expression, or None
RSS_UNIT = 1 if sys.platform == "darwin" else 1024  # ru_maxrss: bytes on macOS, KiB on Linux


def parse_spec(path, set_name):
    budgets, options, inputs, rows = {}, {"min_wall": 0.25}, {}, []
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if line.startswith("#!budget"):
            _, impl, *kv = line.split()
            budgets[impl] = parse_budget(kv)
        elif line.startswith("#!option"):
            for kv in line.split()[1:]:
                k, v = kv.split("=")
                options[k] = float(v)
        elif line.startswith("#!input"):
            _, name, *kv = line.split()
            inputs[name] = dict(x.split("=", 1) for x in kv).get(set_name)  # None: not in this set
        elif line and not line.startswith("#") and not line.startswith("id\t"):
            rid, sl, threads, override, command = line.split("\t")
            rows.append({"id": rid, "slice": int(sl), "command": command,
                         "threads": [None] if threads == "-" else [int(t) for t in threads.split(",")],
                         "override": {} if override == "-" else parse_override(override)})
    return budgets, options, inputs, rows


def parse_budget(kv):
    b = {}
    for x in kv:
        k, v = x.split("=")
        if k == "rss":
            ratio, slack = v.split("+")
            b["rss"] = (float(ratio), float(slack))
        else:
            b[k] = float(v)
    return b


def parse_override(s):
    out = {}
    for part in s.split(";"):
        impl, kv = part.split(":", 1)
        out.setdefault(impl, {}).update(parse_budget([kv]))
    return out


def processes():
    p = subprocess.run(["ps", "-axo", "pid=,ppid=,pcpu=,command="], capture_output=True, text=True)
    procs = []
    for line in p.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4:
            procs.append((int(parts[0]), int(parts[1]), float(parts[2]), parts[3]))
    return procs


def foreign_heavy():
    """Heavy processes that are not this benchmark or its children."""
    procs = processes()
    children = {}
    for pid, ppid, _, _ in procs:
        children.setdefault(ppid, []).append(pid)
    mine, todo = set(), [os.getpid()]
    while todo:
        p = todo.pop()
        if p not in mine:
            mine.add(p)
            todo.extend(children.get(p, []))
    parent = {pid: ppid for pid, ppid, _, _ in procs}
    p = os.getppid()
    while p > 1 and p not in mine:  # this run's ancestors (the shell, nice, time) are not foreign either
        mine.add(p)
        p = parent.get(p, 1)
    return [(pid, cmd[:100]) for pid, ppid, cpu, cmd in procs
            if pid not in mine and (HEAVY.search(cmd) or (cpu > 80 and not tolerated(cmd)))]


def tolerated(cmd):
    return TOLERATE is not None and TOLERATE.search(cmd) is not None and not HEAVY.search(cmd)


def load1():
    return os.getloadavg()[0]


def idle(max_load):
    heavy = foreign_heavy()
    return load1() <= max_load and not heavy, heavy


class Lock:
    def __init__(self, path, max_hold):
        self.path, self.max_hold, self.since = path, max_hold, None
        atexit.register(self.release)
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, self._signal)

    def _signal(self, signum, frame):
        self.release()
        sys.exit(128 + signum)

    def acquire(self):
        if self.path and self.since is None:
            with open(self.path, "w") as f:
                f.write(f"harness/bench.py pid {os.getpid()} since {datetime.datetime.now().isoformat()}\n")
            self.since = time.monotonic()

    def release(self):
        if self.path and self.since is not None:
            try:
                os.unlink(self.path)
            except FileNotFoundError:
                pass
            self.since = None

    def overdue(self):
        return self.since is not None and time.monotonic() - self.since > self.max_hold


def wait_idle(args, lock, why, wait):
    """Waits until the machine is idle (and holds the lock); False after `wait` seconds."""
    deadline = time.monotonic() + wait
    while True:
        ok, heavy = idle(args.max_load)
        if ok:
            lock.acquire()
            time.sleep(1)
            ok, heavy = idle(args.max_load)  # re-check with the lock held
            if ok:
                return True
            lock.release()
        if time.monotonic() > deadline:
            print(f"busy ({why}): load {load1():.1f}, {heavy[:3]}", file=sys.stderr)
            return False
        time.sleep(10)


def run_once(argv, env, errpath):
    """Wall seconds, CPU seconds, peak RSS bytes, exit status, the end of stderr."""
    with open(errpath, "wb") as err:
        t0 = time.monotonic()
        p = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=err, env=env)
        _, status, ru = os.wait4(p.pid, 0)
        wall = time.monotonic() - t0
    p.returncode = code = os.waitstatus_to_exitcode(status)
    with open(errpath, "rb") as err:
        tail = err.read()[-300:].decode(errors="replace")
    return wall, ru.ru_utime + ru.ru_stime, ru.ru_maxrss * RSS_UNIT, code, tail


def resolve_inputs(inputs, set_dir, tmp):
    out, gens = {}, []
    for name, spec in inputs.items():
        if spec.startswith("lit:"):
            out[name] = spec[4:]
        elif spec.startswith("gen:"):
            out[name] = os.path.join(tmp, "gen." + spec[4:])
            gens.append(spec[4:])
        else:
            out[name] = os.path.join(set_dir, spec)
            if not os.path.exists(out[name]):
                raise SystemExit(f"{out[name]}: missing (perf set: corpus/gen.sh --perf; ci set: corpus/gen.sh)")
    if "fastq1" in gens or "fastq2" in gens:
        subprocess.run([BIN["c"], "fastq", "-n", "-1", out["fq1"], "-2", out["fq2"], "-0", "/dev/null",
                        "-s", "/dev/null", out["pe"]], check=True, stderr=subprocess.DEVNULL)
    if "regions" in gens:
        rng = random.Random(3)
        lines = []
        fai = [ln.split("\t") for ln in open(out["fa"] + ".fai")]
        for _ in range(2000):
            name, length = rng.choice(fai)[:2]
            length = int(length)
            beg = rng.randrange(1, max(2, length - 1000))
            lines.append(f"{name}:{beg}-{min(length, beg + rng.randrange(50, 1000))}\n")
        with open(out["regions"], "w") as f:
            f.writelines(lines)
    return out


def exe_for(row, impl):
    """samtools, or for a row that starts with `bcftools` the bcftools next to it (the oracle's, the port's)."""
    if row["command"].split(None, 1)[0] == "bcftools":
        return os.path.join(os.path.dirname(BIN[impl]), "bcftools")
    return BIN[impl]


def argv_for(row, threads, impl, files, tmp):
    t = f"-@ {threads}" if threads and threads > 1 else ""
    tt = f"--threads {threads}" if threads and threads > 1 else ""  # bcftools' spelling
    work = os.path.join(tmp, f"{impl}.{row['id']}")
    cmd = row["command"].replace("{t}", t).replace("{T}", tt).replace("{out}", work + ".out") \
        .replace("{tmp}", work + ".tmp")
    for name, val in files.items():
        cmd = cmd.replace("{" + name + "}", shlex.quote(val))
    argv = shlex.split(cmd)
    if argv[0] == "bcftools":
        argv = argv[1:]
    return [exe_for(row, impl)] + argv, work


def warm(paths):
    for p in paths:
        if os.path.isfile(p):
            with open(p, "rb") as f:
                while f.read(1 << 24):
                    pass


def cleanup(work):
    d = os.path.dirname(work)
    base = os.path.basename(work)
    for f in os.listdir(d):
        if f.startswith(base + "."):
            try:
                os.unlink(os.path.join(d, f))
            except IsADirectoryError:
                pass


def check(impl, res, c, budget, opts, baseline, args):
    """Status of one port on one row against samtools' medians and the budget."""
    if res["exit"] != c["exit"]:
        return "error", f"exit {res['exit']} (samtools {c['exit']})"
    slack = args.slack
    notes, found = [], set()
    rss_ratio, rss_slack = budget.get("rss", (2.0, 64.0))
    limit = (rss_ratio * c["rss"] / MIB + rss_slack) * slack
    if res["rss"] / MIB > limit:
        notes.append(f"rss {res['rss'] / MIB:.0f}M > {limit:.0f}M")
        found.add("over")
    short = c["wall"] < opts["min_wall"]
    if not short:
        for m in ("wall", "cpu"):
            ratio = res[m] / c[m] if c[m] > 0 else 0
            lim = budget.get(m, 99) * slack
            if ratio <= lim:
                continue
            base = (baseline or {}).get(m)
            if base is None:
                notes.append(f"{m} {ratio:.2f}x > {lim:.2f}x")
                found.add("over")
            elif ratio <= base * (1 + args.regress) * slack:
                notes.append(f"{m} {ratio:.2f}x > {lim:.2f}x (baseline {base:.2f}x)")
                found.add("gap")
            else:
                notes.append(f"{m} {ratio:.2f}x > baseline {base:.2f}x")
                found.add("regress")
    for st in ("regress", "over", "gap"):
        if st in found:
            return st, "; ".join(notes)
    return ("short" if short else "ok"), ""


def platform_key():
    return f"{sys.platform}-{platform.machine()}"


def machine_info():
    info = {"platform": platform_key(), "os": platform.platform(), "python": platform.python_version(),
            "cpus": os.cpu_count()}
    try:
        if sys.platform == "darwin":
            info["model"] = subprocess.run(["sysctl", "-n", "hw.model"], capture_output=True, text=True).stdout.strip()
            info["chip"] = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,
                                          text=True).stdout.strip()
            info["memory_gb"] = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True,
                                                   text=True).stdout) // 2 ** 30
        else:
            info["chip"] = next((ln.split(":", 1)[1].strip() for ln in open("/proc/cpuinfo")
                                 if ln.startswith("model name")), "")
    except (OSError, ValueError):
        pass
    return info


def fmt_cell(r):
    return f"{r['wall']:.2f}s / {r['cpu']:.2f}s / {r['rss'] / MIB:.0f}M"


def md_table(result):
    set_name = result["set"]
    lines = [f"Set `{set_name}`, {result['date']}, {result['machine'].get('chip', '')} "
             f"({result['machine'].get('model', '')}, {result['machine']['cpus']} CPUs), {result['machine']['os']}; "
             f"median of {result['reps']}, load average at start {result['load_start']:.1f}"
             + (f" (max {result['max_load']:g})" if "max_load" in result else "")
             + "".join(f"; busy process ignored (--tolerate): `{t['command']}` at {t['cpu']:.0f}% CPU"
                       for t in result.get("tolerated", [])) + ".", "",
             "| row | -@ | samtools wall / cpu / rss | " + " | ".join(
                 f"{i} wall / cpu / rss | {i}" for i in result["impls"] if i != "c") + " |",
             "|---|---|---|" + "---|---|" * (len(result["impls"]) - 1)]
    for r in result["rows"]:
        c = r["impl"]["c"]
        cells = [r["id"], str(r["threads"] or "-"), fmt_cell(c)]
        for i in result["impls"]:
            if i == "c":
                continue
            x = r["impl"][i]
            ratios = f"{x['wall'] / c['wall']:.2f}x / {x['cpu'] / c['cpu']:.2f}x / {x['rss'] / MIB:.0f}M" \
                if c["wall"] > 0 and c["cpu"] > 0 else fmt_cell(x)
            cells += [ratios, x["status"] + (f": {x['note']}" if x["note"] else "")]
        lines.append("| " + " | ".join(cells) + " |")
    if result.get("invalid"):
        lines += ["", "**Invalid run:** the machine was busy (forced); these numbers are only indicative."]
    return "\n".join(lines)


def write_md(result, path):
    set_name = result["set"]
    table = md_table(result)
    begin, end = f"<!-- bench:{set_name}:begin -->", f"<!-- bench:{set_name}:end -->"
    text = open(path, encoding="utf-8").read()
    if begin in text:
        text = text[:text.index(begin) + len(begin)] + "\n" + table + "\n" + text[text.index(end):]
    else:
        text += f"\n{begin}\n{table}\n{end}\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", default="perf", choices=sorted(SETS))
    ap.add_argument("--case", default="", help="regular expression on row ids")
    ap.add_argument("--slice", default="", help="comma-separated slices")
    ap.add_argument("--threads", default="", help="comma-separated -@ values to keep")
    ap.add_argument("--impl", default="rs,go", help="ports to compare with samtools")
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--max-load", type=float, default=2.0)
    ap.add_argument("--wait", type=float, default=0, help="seconds to wait for an idle machine at the start")
    ap.add_argument("--row-wait", type=float, default=900, help="seconds to wait for an idle machine before a row")
    ap.add_argument("--force", action="store_true", help="run on a busy machine; the result is marked invalid")
    ap.add_argument("--tolerate", default="", help="regular expression on command lines of busy processes to ignore")
    ap.add_argument("--slack", type=float, default=1.0, help="multiplies budgets and baselines (CI: 1.5)")
    ap.add_argument("--regress", type=float, default=0.10, help="allowed growth over the baseline ratio")
    ap.add_argument("--lock-max", type=float, default=1500)
    ap.add_argument("--update-baseline", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    ap.add_argument("--summary", help="also write the table (Markdown) to this file (CI: $GITHUB_STEP_SUMMARY)")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    budgets, opts, inputs, rows = parse_spec(SPEC, args.set)
    absent = {k for k, v in inputs.items() if v is None}  # rows that need an input this set lacks are left out
    inputs = {k: v for k, v in inputs.items() if v is not None}
    rows = [r for r in rows if re.search(args.case, r["id"])
            and (not args.slice or str(r["slice"]) in args.slice.split(","))
            and not any("{" + k + "}" in r["command"] for k in absent)]
    keep = {int(t) for t in args.threads.split(",")} if args.threads else None
    plan = [(r, t) for r in rows for t in r["threads"] if keep is None or t is None or t in keep]
    impls = ["c"] + [i for i in args.impl.split(",") if i]
    if args.list:
        for r, t in plan:
            print(r["id"], t or "-", r["command"])
        return 0
    for i in impls:
        for b in {exe_for(r, i) for r, _ in plan}:
            if not os.access(b, os.X_OK):
                raise SystemExit(f"{i}: no binary at {b}")
    set_dir = SETS[args.set]
    base_path = os.path.join(ROOT, f"spec/perf-baseline-{args.set}-{platform_key()}.json")
    baseline = json.load(open(base_path)) if os.path.exists(base_path) else {"results": {}}
    lock = Lock(os.environ.get("HTS_BENCH_LOCK"), args.lock_max)

    global TOLERATE
    TOLERATE = re.compile(args.tolerate) if args.tolerate else None
    invalid = False
    if args.force:
        invalid = not idle(args.max_load)[0]
        lock.acquire()
    elif not wait_idle(args, lock, "start", args.wait):
        print("the machine is busy; not benchmarking (--wait to wait, --force to run anyway, marked invalid)",
              file=sys.stderr)
        return 3
    load_start = load1()
    result = {"set": args.set, "date": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
              "machine": machine_info(), "load_start": load_start, "reps": args.reps, "impls": impls,
              "invalid": invalid, "max_load": args.max_load, "rows": []}
    if TOLERATE is not None:
        result["tolerate"] = args.tolerate
        result["tolerated"] = [{"command": os.path.basename(cmd.split()[0]), "cpu": cpu}
                               for _, _, cpu, cmd in processes() if tolerated(cmd)]
    env = dict(os.environ)
    failed = False
    with tempfile.TemporaryDirectory(prefix="bench-", dir=os.environ.get("HTS_BENCH_TMP")) as tmp:
        files = resolve_inputs(inputs, set_dir, tmp)
        for r, t in plan:
            if lock.overdue():
                lock.release()
                time.sleep(120)
            if not args.force and not wait_idle(args, lock, r["id"], args.row_wait):
                result["invalid"] = invalid = True
            used = [v for k, v in files.items() if "{" + k + "}" in r["command"]]
            warm(used)
            samples = {i: [] for i in impls}
            busy = False
            for rep in range(args.reps):
                order = impls[rep % len(impls):] + impls[:rep % len(impls)]
                for i in order:
                    argv, work = argv_for(r, t, i, files, tmp)
                    samples[i].append(run_once(argv, env, work + ".stderr"))
                    cleanup(work)
                if foreign_heavy():
                    busy = True
            row = {"id": r["id"], "slice": r["slice"], "threads": t, "busy": busy, "impl": {}}
            for i in impls:
                s = samples[i]
                walls = [x[0] for x in s]
                row["impl"][i] = {"wall": statistics.median(walls), "cpu": statistics.median(x[1] for x in s),
                                  "rss": max(x[2] for x in s), "exit": max(x[3] for x in s),
                                  "spread": (max(walls) - min(walls)) / max(statistics.median(walls), 1e-9),
                                  "stderr": s[-1][4][-300:] if s[-1][3] else ""}
            c = row["impl"]["c"]
            for i in impls[1:]:
                budget = dict(budgets.get(i, {}))
                budget.update(r["override"].get(i, {}))
                key = f"{r['id']}/{t or '-'}/{i}"
                st, note = check(i, row["impl"][i], c, budget, opts, baseline["results"].get(key), args)
                if busy:
                    note = (note + "; " if note else "") + "a heavy process overlapped this row"
                row["impl"][i].update(status=st, note=note)
                failed |= st in ("over", "regress", "error")
            result["rows"].append(row)
            print(f"{r['id']:<16} {t or '-':>2}  c {fmt_cell(c):<26}" + "".join(
                f"  {i} {row['impl'][i]['wall'] / max(c['wall'], 1e-9):5.2f}x {row['impl'][i]['cpu'] / max(c['cpu'], 1e-9):5.2f}x"
                f" {row['impl'][i]['rss'] / MIB:5.0f}M {row['impl'][i]['status']}" for i in impls[1:]), flush=True)
    lock.release()
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, f"perf-{args.set}.json"), "w") as f:
        json.dump(result, f, indent=1)
    if args.update_baseline and not invalid:
        b = {"set": args.set, "date": result["date"], "machine": result["machine"], "results": {}}
        if os.path.exists(base_path):
            b["results"] = json.load(open(base_path))["results"]
        for row in result["rows"]:
            c = row["impl"]["c"]
            for i in impls[1:]:
                x = row["impl"][i]
                b["results"][f"{row['id']}/{row['threads'] or '-'}/{i}"] = {
                    "wall": round(x["wall"] / c["wall"], 3) if c["wall"] else None,
                    "cpu": round(x["cpu"] / c["cpu"], 3) if c["cpu"] else None}
        with open(base_path, "w") as f:
            json.dump(b, f, indent=1, sort_keys=True)
    if args.write_md:
        write_md(result, os.path.join(ROOT, "PERFORMANCE.md"))
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as f:
            f.write(md_table(result) + "\n")
    if invalid:
        print("the machine was busy during this run: the numbers are marked invalid", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
