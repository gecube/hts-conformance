"""Differential harness: runs every command of spec/commands.tsv on the corpus with the oracle (C samtools) and with
each port, and compares them as the spec says.

Usage: python3 -I harness/diff.py [--impl rs,go] [--case REGEX] [--file REGEX] [--slice N] [--jobs N] [--timeout S]
                                  [--max-files N] [--list] [--bench]
Ports are found at target/release/samtools (rs) and go/bin/samtools (go), or SAMTOOLS_RS / SAMTOOLS_GO.
Failures go to harness/out/failures/<impl>/<case>/<kind>_<input>.txt (command, exit codes, a diff); a summary to harness/out/summary-<impls>.json.
"""
import argparse
import concurrent.futures as cf
import difflib
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORACLE = os.path.join(ROOT, "oracle/prefix/bin/samtools")
IMPLS = {
    "rs": os.environ.get("SAMTOOLS_RS", os.path.join(ROOT, "target/release/samtools")),
    "go": os.environ.get("SAMTOOLS_GO", os.path.join(ROOT, "go/bin/samtools")),
}
OUT = os.path.join(ROOT, "harness/out")


def load_spec():
    cases = []
    with open(os.path.join(ROOT, "spec/commands.tsv")) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            cid, sl, inputs, compare, args = line.rstrip("\n").split("\t")
            cases.append(dict(id=cid, slice=int(sl), inputs=inputs, compare=compare, args=args))
    return cases


def load_manifest():
    rows = []
    with open(os.path.join(ROOT, "corpus/data/manifest.tsv")) as f:
        next(f)
        for line in f:
            name, path, kind, indexed = line.rstrip("\n").split("\t")
            rows.append(dict(name=name, path=path, kind=kind, indexed=indexed == "1"))
    return rows


def inputs_for(case, manifest):
    sel = case["inputs"]
    if sel == "all":
        return [m for m in manifest if m["kind"] != "bad"]
    if sel == "every":
        return manifest
    if sel == "bad":
        return [m for m in manifest if m["kind"] == "bad"]
    if sel == "indexed":
        return [m for m in manifest if m["indexed"]]
    if sel == "synth":
        return [m for m in manifest if m["kind"] == "synth"]
    raise SystemExit(f"unknown input set {sel}")


_regions = {}


def regions_for(path):
    """Regions from the oracle's idxstats: a whole contig, half of it, a braced name with ':', unmapped '*'."""
    if path in _regions:
        return _regions[path]
    r = subprocess.run([ORACLE, "idxstats", path], capture_output=True, text=True)
    stats = [l.split("\t") for l in r.stdout.splitlines() if l]
    mapped = [(n, int(ln)) for n, ln, m, u in stats if n != "*" and int(m) > 0]
    regs = []
    if mapped:
        n, ln = mapped[0]
        regs.append(("whole", f"{{{n}}}" if ":" in n else n))
        q = f"{{{n}}}" if ":" in n else n
        regs.append(("half", f"{q}:1-{max(1, ln // 2)}"))
        regs.append(("from", f"{q}:{max(1, ln // 3)}"))
        if len(mapped) > 1:
            n2, ln2 = mapped[-1]
            q2 = f"{{{n2}}}" if ":" in n2 else n2
            regs.append(("last", f"{q2}:{max(1, ln2 // 4)}-{max(1, 3 * ln2 // 4)}"))
    regs.append(("unmapped", "*"))
    regs.append(("missing", "no_such_contig_xyz"))
    _regions[path] = regs
    return regs


def expand(case, manifest, file_re):
    """(instance id, input row, argv template list, stdin path)."""
    out = []
    for m in inputs_for(case, manifest):
        key = f"{m['kind']}/{m['name']}"  # up/ and sorted/ share names
        if file_re and not re.search(file_re, key):
            continue
        args = case["args"]
        if "{region}" in args:
            for rid, reg in regions_for(m["path"]):
                out.append((f"{key}#{rid}", m, args.replace("{region}", shlex.quote(reg))))
        elif "{regions2}" in args:
            regs = [r for _, r in regions_for(m["path"]) if r not in ("*", "no_such_contig_xyz")]
            if len(regs) >= 2:
                out.append((f"{key}#2", m, args.replace("{regions2}", shlex.quote(regs[0]) + " " + shlex.quote(regs[1]))))
        else:
            out.append((key, m, args))
    return out


def run(binary, args, inp, work, timeout):
    """Runs one command in `work`; returns dict(code, stdout, stderr, out_path, secs)."""
    stdin_path = None
    if " <{in}" in args:
        args = args.replace(" <{in}", "")
        stdin_path = inp
    in_path = inp
    if "copy_bai" in work:  # the command writes beside its input: give it a clone (APFS, no extra space)
        in_path = os.path.join(work, os.path.basename(inp))
        subprocess.run(["cp", "-c", inp, in_path], check=True)
    out_path = os.path.join(work, "out.bin")
    argv = [binary] + [a.replace("{in}", in_path).replace("{out}", out_path) for a in shlex.split(args)]
    t = time.monotonic()
    try:
        with open(stdin_path, "rb") if stdin_path else open(os.devnull, "rb") as stdin:
            p = subprocess.run(argv, stdin=stdin, capture_output=True, timeout=timeout, cwd=work)
        code, so, se = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        code, so, se = "timeout", e.stdout or b"", e.stderr or b""
    secs = time.monotonic() - t
    return dict(code=code, stdout=so, stderr=se, out=out_path, in_path=in_path, argv=argv, secs=secs)


def decode(path):
    p = subprocess.run([ORACLE, "view", "-h", "--no-PG", path], capture_output=True)
    return p.returncode, p.stdout, p.stderr


def text_diff(a, b, limit=40):
    al = a.decode("latin-1").splitlines(keepends=True)
    bl = b.decode("latin-1").splitlines(keepends=True)
    d = list(difflib.unified_diff(al, bl, "oracle", "port", n=1))
    return "".join(d[:limit]) + (f"... ({len(d) - limit} more diff lines)\n" if len(d) > limit else "")


def bytes_diff(a, b):
    n = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), min(len(a), len(b)))
    return f"sizes oracle={len(a)} port={len(b)}; first difference at byte {n}\n" \
           f"oracle: {a[n:n + 32].hex()}\nport:   {b[n:n + 32].hex()}\n"


def compare(case, o, p):
    """None when the port matches the oracle, else a text saying how it differs."""
    mode = case["compare"]
    if o["code"] == "timeout":
        return None if p["code"] == "timeout" else "oracle timed out"
    if p["code"] == "timeout":
        return "port timed out"
    if mode == "exit":
        return None if o["code"] == p["code"] else f"exit oracle={o['code']} port={p['code']}\n"
    if o["code"] != p["code"]:
        return f"exit oracle={o['code']} port={p['code']}\n--- port stderr:\n{p['stderr'][-2000:].decode('latin-1')}"
    if o["code"] != 0:
        return None  # both failed alike; nothing more to compare
    if mode == "stdout":
        return None if o["stdout"] == p["stdout"] else text_diff(o["stdout"], p["stdout"])
    if mode in ("out_bam", "stdout_bam"):
        paths = []
        for r, tag in ((o, "o"), (p, "p")):
            if mode == "stdout_bam":
                path = r["out"] + ".stdout.bam"
                with open(path, "wb") as f:
                    f.write(r["stdout"])
            else:
                path = r["out"]
            paths.append(path)
        (oc, ot, _), (pc, pt, pe) = decode(paths[0]), decode(paths[1])
        if pc != 0:
            return f"the oracle cannot read the port's BAM: {pe[-1000:].decode('latin-1')}"
        qc = subprocess.run([ORACLE, "quickcheck", "-u", paths[1]], capture_output=True).returncode
        if qc != 0:
            return "the oracle's quickcheck fails on the port's BAM (EOF block?)\n"
        return None if ot == pt else text_diff(ot, pt)
    if mode == "out_bytes":
        a, b = open(o["out"], "rb").read(), (open(p["out"], "rb").read() if os.path.exists(p["out"]) else b"")
        return None if a == b else bytes_diff(a, b)
    if mode == "copy_bai":
        oa, pb = o["in_path"] + ".bai", p["in_path"] + ".bai"
        a, b = open(oa, "rb").read(), (open(pb, "rb").read() if os.path.exists(pb) else b"")
        return None if a == b else bytes_diff(a, b)
    raise SystemExit(f"unknown compare mode {mode}")


def one(case, inst, impls, timeout):
    iid, m, args = inst
    results = {}
    with tempfile.TemporaryDirectory(prefix="hp-") as tmp:
        runs = {}
        for name, binary in [("c", ORACLE)] + [(k, IMPLS[k]) for k in impls]:
            work = os.path.join(tmp, name + ("-copy_bai" if case["compare"] == "copy_bai" else ""))
            os.makedirs(work)
            runs[name] = run(binary, args, m["path"], work, timeout)
        for k in impls:
            why = compare(case, runs["c"], runs[k])
            results[k] = dict(ok=why is None, why=why, secs=runs[k]["secs"], argv=runs[k]["argv"],
                              ocode=runs["c"]["code"], pcode=runs[k]["code"])
        results["c"] = dict(secs=runs["c"]["secs"], code=runs["c"]["code"])
    return case["id"], iid, results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--impl", default=",".join(k for k, v in IMPLS.items() if os.access(v, os.X_OK)))
    ap.add_argument("--case")
    ap.add_argument("--file")
    ap.add_argument("--slice", type=int)
    ap.add_argument("--jobs", type=int, default=max(1, os.cpu_count() // 2))
    ap.add_argument("--timeout", type=float, default=300)
    ap.add_argument("--max-files", type=int, help="at most N inputs per case (quick runs)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--bench", action="store_true", help="time each case on synth_big only, 3 runs, median")
    a = ap.parse_args()
    impls = [i for i in a.impl.split(",") if i]
    for i in impls:
        if not os.access(IMPLS[i], os.X_OK):
            raise SystemExit(f"{i}: no binary at {IMPLS[i]}")
    cases = [c for c in load_spec() if (not a.case or re.search(a.case, c["id"])) and (not a.slice or c["slice"] == a.slice)]
    manifest = load_manifest()
    if a.bench:
        manifest = [m for m in manifest if m["name"] == "synth_big"]
    work = []
    for c in cases:
        insts = expand(c, manifest, a.file)
        if a.max_files:
            insts = insts[: a.max_files]
        work += [(c, i) for i in insts] * (3 if a.bench else 1)
    if a.list:
        for c, (iid, m, args) in work:
            print(c["id"], iid, args)
        return
    if not impls:
        raise SystemExit("no port binaries built yet")
    for k in impls:  # only this run's ports: an rs run and a go run may go side by side
        shutil.rmtree(os.path.join(OUT, "failures", k), ignore_errors=True)
    tally = {}
    times = {}
    started = time.monotonic()
    with cf.ThreadPoolExecutor(1 if a.bench else a.jobs) as ex:
        for cid, iid, res in ex.map(lambda w: one(w[0], w[1], impls, a.timeout), work):
            for k in impls:
                t = tally.setdefault(cid, {}).setdefault(k, [0, 0])
                t[1] += 1
                times.setdefault(cid, {}).setdefault(k, []).append(res[k]["secs"])
                if res[k]["ok"]:
                    t[0] += 1
                else:
                    d = os.path.join(OUT, "failures", k, cid)
                    os.makedirs(d, exist_ok=True)
                    with open(os.path.join(d, re.sub(r"[^\w.#-]", "_", iid) + ".txt"), "w") as f:
                        f.write("$ " + " ".join(shlex.quote(x) for x in res[k]["argv"]) + "\n" + res[k]["why"])
            times.setdefault(cid, {}).setdefault("c", []).append(res["c"]["secs"])
    w = max([len(c) for c in tally] + [4])
    print(f"{'case':<{w}}  " + "  ".join(f"{k:>12}" for k in impls) + ("   time vs C" if a.bench else ""))
    for cid in [c["id"] for c in cases if c["id"] in tally]:
        cells = []
        for k in impls:
            ok, n = tally[cid][k]
            cells.append(f"{ok:>5}/{n:<5}{'  ' if ok == n else ' x'}")
        extra = ""
        if a.bench:
            med = lambda xs: sorted(xs)[len(xs) // 2]
            c0 = med(times[cid]["c"])
            extra = f"   C {c0:.2f}s " + " ".join(f"{k} {med(times[cid][k]) / c0:.2f}x" for k in impls)
        print(f"{cid:<{w}}  " + "  ".join(cells) + extra)
    totals = {k: [sum(tally[c][k][0] for c in tally), sum(tally[c][k][1] for c in tally)] for k in impls}
    print("total  " + "  ".join(f"{k}: {ok}/{n}" for k, (ok, n) in totals.items()) + f"   ({time.monotonic() - started:.0f}s)")
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, f"summary-{'-'.join(impls)}.json"), "w") as f:
        json.dump(dict(tally=tally, totals=totals), f, indent=1)
    sys.exit(0 if all(ok == n for ok, n in totals.values()) else 1)


if __name__ == "__main__":
    main()
