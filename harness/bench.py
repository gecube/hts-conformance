"""Times the oracle and the ports on the 1M-read BAMs with the same thread count: wall (median of 3), CPU, peak RSS.
Slices 1-2 run on synth_big; --slice 3 runs collate, fixmate, fastq, markdup and import on pebig (paired, as an
aligner writes them) and mdbig (fixmate -m and sorted).

Usage: python3 -I harness/bench.py [--threads 1,4] [--reps 3] [--slice 3]
"""
import argparse
import os
import re
import statistics
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = {"c": os.path.join(ROOT, "oracle/prefix/bin/samtools"),
       "rs": os.environ.get("SAMTOOLS_RS", os.path.join(os.path.dirname(ROOT), "samtools-rs/target/release/samtools")),
       "go": os.environ.get("SAMTOOLS_GO", os.path.join(os.path.dirname(ROOT), "samtools-go/bin/samtools"))}
BIG = os.path.join(ROOT, "corpus/data/synth/big.bam")
PE = os.path.join(ROOT, "corpus/data/pebig/big.bam")
MD = os.path.join(ROOT, "corpus/data/mdbig/big.bam")
CMDS3 = [  # (label, args, takes -@); {pe} paired as written, {md} markdup-ready, {fq} a FASTQ made by the oracle
    ("collate -O", "collate -O -u {t} --no-PG {pe} {tmp}", True),
    ("collate -f -O", "collate -f -O -u {t} --no-PG {pe} {tmp}", True),
    ("fixmate -m", "fixmate -m {t} --no-PG {pe} {out}", True),
    ("fastq -1 -2 (gz)", "fastq -n -F 0x900 {t} -c 1 -1 {out}.1.fq.gz -2 {out}.2.fq.gz -0 /dev/null -s /dev/null {md}", True),
    ("markdup", "markdup {t} --no-PG {md} {out}", True),
    ("markdup -S -d 100", "markdup -S -d 100 {t} -T {tmp} --no-PG {md} {out}", True),
    ("import -1 -2", "import -1 {fq}.1.fq -2 {fq}.2.fq -O bam {t} --no-PG -o {out}", True),
]
CMDS = [  # (label, args, takes -@)
    ("view -h (SAM out)", "view -h --no-PG {t} {in}", True),
    ("view -b (BAM out)", "view -b --no-PG {t} -o {out} {in}", True),
    ("view -c", "view -c {t} {in}", True),
    ("view region", "view {t} {in} chr1", True),
    ("index", "index {t} -o {out} {in}", True),
    ("flagstat", "flagstat {t} {in}", True),
    ("idxstats", "idxstats {in}", False),
]


def once(argv):
    p = subprocess.run(["/usr/bin/time", "-l"] + argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if p.returncode != 0:
        raise SystemExit(f"failed: {argv}\n{p.stderr[-500:]}")
    m = re.search(r"([\d.]+) real\s+([\d.]+) user\s+([\d.]+) sys", p.stderr)
    rss = int(re.search(r"(\d+)\s+maximum resident set size", p.stderr).group(1))
    return float(m.group(1)), float(m.group(2)) + float(m.group(3)), rss


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--threads", default="1,4")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--slice", type=int, default=0)
    a = ap.parse_args()
    impls = [k for k, v in BIN.items() if os.access(v, os.X_OK)]
    print(f"synth_big: {os.path.getsize(BIG) / 1e6:.0f} MB, 1M reads; wall = median of {a.reps}; cpu = user+sys; rss = peak")
    print(f"{'command':<20} {'-@':>3}  " + "  ".join(f"{k + ' wall/cpu/rss':>24}" for k in impls))
    with tempfile.TemporaryDirectory(prefix="bench-") as tmp:
        fq = os.path.join(tmp, "in")
        if a.slice == 3:
            subprocess.run([BIN["c"], "fastq", "-n", "-1", fq + ".1.fq", "-2", fq + ".2.fq", "-0", "/dev/null",
                            "-s", "/dev/null", MD], check=True, stderr=subprocess.DEVNULL)
        for label, args, threaded in (CMDS3 if a.slice == 3 else CMDS):
            for t in [int(x) for x in a.threads.split(",")] if threaded else [1]:
                cells = []
                base = None
                for k in impls:
                    out = os.path.join(tmp, f"{k}.out")
                    argv = [BIN[k]] + args.replace("{t}", f"-@ {t}" if threaded and t > 1 else "").replace(
                        "{in}", BIG).replace("{out}", out).replace("{pe}", PE).replace("{md}", MD).replace(
                        "{fq}", fq).replace("{tmp}", os.path.join(tmp, "t")).split()
                    runs = [once(argv) for _ in range(a.reps)]
                    wall = statistics.median(r[0] for r in runs)
                    cpu = statistics.median(r[1] for r in runs)
                    rss = max(r[2] for r in runs) / 2**20
                    base = base or wall
                    ratio = "" if k == "c" or not base else f" ({wall / base:.2f}x)"
                    cells.append(f"{wall:5.2f}s/{cpu:5.2f}s/{rss:4.0f}M{ratio}")
                print(f"{label:<20} {t if threaded else '-':>3}  " + "  ".join(f"{c:>24}" for c in cells))


if __name__ == "__main__":
    main()
