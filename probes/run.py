#!/usr/bin/env python3
"""Maps what noodles (Rust) and biogo/hts (Go) read correctly, against htslib, on htslib's, samtools' and bcftools'
own test files. Run with `python3 -I probes/run.py` from anywhere.

For every test file whose extension names a format, the oracle (htslib 1.25 tools) and both probes print one
canonical text; the texts are compared and each case is classified:

  match          identical text
  format         same data, different text (the normalizations needed are named: header order, float rendering, ...)
  mismatch       different data
  lib-error      the library fails on input the oracle reads
  unsupported    the library has no reader for the kind (probe exit 3)
  both-reject    the oracle and the library both reject the input
  lenient        the oracle rejects the input, the library reads it

Writes findings/GAPS.md and, for inspection, a JSON of all cases under the scratch directory (--json).

Build the probes first (release builds, in target-probes/):

  (cd probes/rs && CARGO_TARGET_DIR=../../target-probes cargo build --release)
  (cd probes/go && go build -o ../../target-probes/probe-go .)
  P=oracle/prefix; clang -O2 -I$P/include probes/c/idxdump.c $P/lib/libhts.a $P/lib/libdeflate.a -lz -lbz2 -lm \
      -lpthread -o target-probes/idxdump
"""

import argparse
import concurrent.futures as cf
import gzip
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "oracle" / "src"
TEST_DIRS = ["htslib-1.25/test", "samtools-1.25/test", "bcftools-1.25/test"]
BIN = ROOT / "oracle" / "prefix" / "bin"
TARGET = ROOT / "target-probes"
PROBES = {"noodles": TARGET / "release" / "probe", "biogo": TARGET / "probe-go"}
# name -> (binary, extra environment, kinds it runs on or None for all)
LIBS = {
    "noodles": (PROBES["noodles"], {}, None),
    # the lazy record types (sam::Record, bam::Record, vcf::Record, bcf::Record) written as they are
    "noodles-lazy": (PROBES["noodles"], {"PROBE_LAZY": "1"}, {"sam", "bam", "vcf", "bcf"}),
    "biogo": (PROBES["biogo"], {}, None),
}
IDXDUMP = TARGET / "idxdump"
TIMEOUT = 120

KINDS_BY_EXT = [
    (".sam.gz", ["sam"]), (".sam", ["sam"]), (".bam", ["bam"]), (".cram", ["cram"]),
    (".vcf.gz", ["vcf"]), (".vcf", ["vcf"]), (".bcf", ["bcf"]),
    (".fa.gz", ["fasta", "fai"]), (".fa", ["fasta", "fai"]), (".fasta", ["fasta", "fai"]),
    (".fq.gz", ["fastq", "fqi"]), (".fq", ["fastq", "fqi"]), (".fastq", ["fastq", "fqi"]),
    (".bai", ["bai"]), (".csi", ["csi"]), (".tbi", ["tbi"]), (".crai", ["crai"]),
]
FORMAT_ORDER = ["sam", "bam", "cram", "vcf", "bcf", "fasta", "fai", "fastq", "fqi", "bai", "csi", "tbi", "crai"]


def kinds_for(path):
    name = path.name
    for ext, kinds in KINDS_BY_EXT:
        if name.endswith(ext):
            return kinds
    return []


HTSFILE_KIND = [("CRAM", "cram"), ("BAM", "bam"), ("SAM", "sam"), ("BCF", "bcf"), ("VCF", "vcf")]


def sniff(path, kind):
    """The kind htslib detects from the content, for the alignment and variant kinds (a test file may carry the
    wrong extension, e.g. VCF text named .bcf)."""
    if kind not in ("sam", "bam", "cram", "vcf", "bcf"):
        return kind
    rc, out, _ = run([str(BIN / "htsfile"), str(path)])
    text = out.decode("latin-1")
    for word, k in HTSFILE_KIND:
        if re.search(r":\s+" + word + r"\b", text):
            return k
    return kind


def collect():
    files = []
    for d in TEST_DIRS:
        for p in sorted((SRC / d).rglob("*")):
            if p.is_file() and not p.is_symlink():
                for k in kinds_for(p):
                    files.append((p, sniff(p, k)))
    return files


def run(cmd, env=None, stdin=None):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT, env=env, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return 124, b"", b"timeout"


# ---------------------------------------------------------------- references for CRAM

def build_ref_map(scratch):
    """M5 -> FASTA paths and (name, length) -> FASTA paths, from `samtools dict` over every test FASTA
    (`samtools dict` reads the FASTA and writes nothing next to it)."""
    m5, byname = {}, {}
    for d in TEST_DIRS:
        for p in sorted((SRC / d).rglob("*")):
            if not p.is_file() or not re.search(r"\.(fa|fasta|fa\.gz)$", p.name):
                continue
            rc, out, _ = run([str(BIN / "samtools"), "dict", str(p)])
            if rc != 0:
                continue
            for line in out.decode("latin-1").splitlines():
                mm = re.search(r"\tM5:([0-9a-f]{32})", line)
                if mm:
                    m5.setdefault(mm.group(1), []).append(p)
                sn, ln = re.search(r"\tSN:([^\t]+)", line), re.search(r"\tLN:(\d+)", line)
                if sn and ln:
                    byname.setdefault((sn.group(1), ln.group(1)), []).append(p)
    return m5, byname


def cram_reference(path, maps, env):
    """The test FASTA whose sequences match the CRAM's @SQ M5s, else (as the test scripts pass -T) its names and
    lengths."""
    m5map, byname = maps
    rc, out, _ = run([str(BIN / "samtools"), "view", "-H", str(path)], env=env)
    if rc != 0:
        return None
    text = out.decode("latin-1")
    want = re.findall(r"\tM5:([0-9a-f]{32})", text)
    score = Counter()
    for w in want:
        for p in m5map.get(w, []):
            score[p] += 1
    if not score:
        sqs = [(m.group(1), m.group(2)) for m in re.finditer(r"^@SQ\tSN:([^\t\n]+)\tLN:(\d+)", text, re.M)]
        for sq in sqs:
            for p in byname.get(sq, []):
                score[p] += 1
        score = Counter({p: n for p, n in score.items() if n == len(sqs)})
    if not score:
        return None
    best = max(score.items(), key=lambda kv: (kv[1], kv[0].parent == path.parent, -len(str(kv[0]))))
    return best[0]


# ---------------------------------------------------------------- oracle

def oracle(path, kind, ref, tmp, env):
    s = str(path)
    if kind in ("sam", "bam", "cram"):
        cmd = [str(BIN / "samtools"), "view", "-h", "--no-PG"]
        if ref:
            cmd += ["-T", ref]
        return run(cmd + [s], env=env)
    if kind in ("vcf", "bcf"):
        return run([str(BIN / "bcftools"), "view", "--no-version", s], env=env)
    if kind in ("fasta", "fai"):
        fai, gzi = str(tmp / "o.fai"), str(tmp / "o.gzi")
        idx = ["--fai-idx", fai, "--gzi-idx", gzi]
        rc, out, err = run([str(BIN / "samtools"), "faidx"] + idx + [s], env=env)
        if rc != 0:
            return rc, out, err
        text = Path(fai).read_bytes()
        if kind == "fai":
            return 0, text, err
        regions = tmp / "regions.txt"
        names = [line.split(b"\t")[0] for line in text.splitlines() if line]
        # a name with a colon is written {name}, as htslib's region syntax wants, and the braces taken off again
        regions.write_bytes(b"".join((b"{" + n + b"}" if b":" in n else n) + b"\n" for n in names))
        if not names:
            return 0, b"", err
        rc, out, err = run([str(BIN / "samtools"), "faidx"] + idx + ["-n", "60", "-r", str(regions), s], env=env)
        out = re.sub(rb"(?m)^>\{(.*)\}$", rb">\1", out)
        return rc, out, err
    if kind == "fqi":
        fai = str(tmp / "o.fqi")
        rc, out, err = run([str(BIN / "samtools"), "fqidx", "--fai-idx", fai, "--gzi-idx", str(tmp / "o.gzi"), s],
                           env=env)
        if rc != 0:
            return rc, out, err
        return 0, Path(fai).read_bytes(), err
    if kind == "fastq":
        # htslib's FASTQ reader (the one `samtools import` uses): it strips a /1 or /2 name suffix into the flags,
        # which is put back here.
        rc, out, err = run([str(BIN / "samtools"), "view", "--no-PG", s], env=env)
        lines = []
        for line in out.decode("latin-1").splitlines():
            f = line.split("\t")
            if len(f) < 11:
                continue
            name, flag = f[0], int(f[1])
            if flag & 1:
                if flag & 64 and not flag & 128:
                    name += "/1"
                elif flag & 128 and not flag & 64:
                    name += "/2"
            lines.append(f"{name}\t{f[9]}\t{f[10]}")
        return rc, ("".join(x + "\n" for x in lines)).encode("latin-1"), err
    if kind in ("bai", "csi", "tbi"):
        return run([str(IDXDUMP), s], env=env)
    if kind == "crai":
        try:
            with gzip.open(s, "rb") as fh:
                data = fh.read()
        except Exception as e:  # noqa: BLE001
            return 1, b"", str(e).encode()
        lines = []
        for line in data.decode("latin-1").splitlines():
            f = line.split()
            if not f:
                continue
            if len(f) != 6 or not all(re.fullmatch(r"-?\d+", x) for x in f):
                return 1, b"", b"malformed crai line"
            lines.append("\t".join(str(int(x)) for x in f))
        return 0, ("".join(x + "\n" for x in lines)).encode(), b""
    raise ValueError(kind)


# ---------------------------------------------------------------- comparison

def fnum(x):
    try:
        return float(x)
    except ValueError:
        return None


def float_eq(a, b):
    if a == b:
        return True
    fa, fb = fnum(a), fnum(b)
    if fa is None or fb is None:
        return a.lower() == b.lower() and a.lower() in ("nan", "inf", "-inf", "+inf", "infinity", "-infinity")
    if math.isnan(fa) and math.isnan(fb):
        return True
    if fa == fb:
        return True
    return abs(fa - fb) <= 1e-5 * max(abs(fa), abs(fb)) or abs(fa - fb) < 1e-37


def first_diff(a, b):
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return i, x, y
    if len(a) != len(b):
        i = min(len(a), len(b))
        return i, a[i] if i < len(a) else "<none>", b[i] if i < len(b) else "<none>"
    return None


def cut(s, n=160):
    s = s if isinstance(s, str) else str(s)
    s = s.replace(os.path.expanduser("~"), "~")  # no local home paths in GAPS.md
    return s if len(s) <= n else s[:n] + "..."


# SAM ------------------------------------------------------------

def norm_sam_header_line(line):
    f = line.split("\t")
    if f[0] == "@CO":
        return line
    return "\t".join([f[0]] + sorted(f[1:]))


def sam_tag_eq(a, b):
    """Compare two SAM optional fields TAG:TYPE:VALUE; returns None if equal exactly, a note if equal after
    normalization, False if different."""
    if a == b:
        return None
    pa, pb = a.split(":", 2), b.split(":", 2)
    if len(pa) != 3 or len(pb) != 3 or pa[0] != pb[0]:
        return False
    if pa[1] == "f" and pb[1] == "f":
        return "float" if float_eq(pa[2], pb[2]) else False
    if pa[1] == "B" and pb[1] == "B":
        va, vb = pa[2].split(","), pb[2].split(",")
        if len(va) != len(vb):
            return False
        if va[0] != vb[0]:
            return False
        if va[0] == "f":
            return "float" if all(float_eq(x, y) for x, y in zip(va[1:], vb[1:])) else False
        return False
    if pa[1] == "H" and pb[1] == "H" and pa[2].upper() == pb[2].upper():
        return "hex-case"
    return False


NT16_HTS = {}
for _i, _c in enumerate("=ACMGRSVTWYHKDBN"):
    NT16_HTS[_c] = _c
NT16_HTS["U"] = "T"


def seq_nt16(seq):
    return "".join(NT16_HTS.get(c, "N") for c in seq.upper())


SAM_COLS = ["QNAME", "FLAG", "RNAME", "POS", "MAPQ", "CIGAR", "RNEXT", "PNEXT", "TLEN", "SEQ", "QUAL"]


def lib_header_fixups(oh, lh, notes):
    """Undo benign library rewrites of header lines, noting each."""
    out = []
    o_hd_so = any(x.startswith("@HD") and "\tSO:" in x for x in oh)
    for x in lh:
        y = x
        if x.startswith("@HD") and not o_hd_so and "\tSO:unknown" in x:
            y = x.replace("\tSO:unknown", "")
            notes.add("adds @HD SO:unknown")
        if "\tUR:file:" in y and not any("\tUR:file:" in z for z in oh):
            y2 = re.sub(r"\tUR:file:(//)?", "\tUR:", y)
            if y2 != y:
                notes.add("UR rewritten as a file: URL")
                y = y2
        out.append(y)
    return out


def compare_sam(o, l):
    notes, problems = set(), []
    oh = [x for x in o if x.startswith("@")]
    lh = [x for x in l if x.startswith("@")]
    orr = [x for x in o if not x.startswith("@")]
    lr = [x for x in l if not x.startswith("@")]
    if oh != lh:
        lh2 = lib_header_fixups(oh, lh, notes)
        no, nl = [norm_sam_header_line(x) for x in oh], [norm_sam_header_line(x) for x in lh2]
        if oh == lh2:
            pass
        elif sorted(no) == sorted(nl):
            if no != nl:
                notes.add("header line order")
            if sorted(oh) != sorted(lh2):
                notes.add("header field order")
        else:
            so, sl = Counter(map(norm_sam_header_line, oh)), Counter(map(norm_sam_header_line, lh2))
            only_o = [x for x in oh if (so - sl)[norm_sam_header_line(x)]]
            only_l = [x for x in lh2 if (sl - so)[norm_sam_header_line(x)]]
            problems.append(f"header: oracle only {cut(only_o[:2], 200)}; library only {cut(only_l[:2], 200)}")
    if len(orr) != len(lr):
        d = first_diff(orr, lr)
        problems.append(f"records: oracle {len(orr)}, library {len(lr)}; first difference at record {d[0] + 1}: "
                        f"oracle `{cut(d[1])}` library `{cut(d[2])}`")
        return False, "; ".join(problems)
    seen = Counter()
    first = {}
    for i, (a, b) in enumerate(zip(orr, lr)):
        if a == b:
            continue
        fa, fb = a.split("\t"), b.split("\t")
        if len(fa) < 11 or len(fb) < 11:
            key = "columns"
            seen[key] += 1
            first.setdefault(key, f"record {i + 1}: oracle `{cut(a)}` library `{cut(b)}`")
            continue
        for j in range(11):
            x, y = fa[j], fb[j]
            if x == y:
                continue
            col = SAM_COLS[j]
            if col == "SEQ" and seq_nt16(x) == seq_nt16(y):
                notes.add("SEQ letters as htslib's 4-bit codes (case, U, non-IUPAC)")
                continue
            if col == "FLAG" and x.isdigit() and y.isdigit() and int(x) == int(y) | 4 and \
                    (fb[2] == "*" or fb[5] == "*" or fb[3] == "0"):
                notes.add("htslib sets 0x4 when RNAME, POS or CIGAR is unset")
                continue
            seen[col] += 1
            first.setdefault(col, f"record {i + 1} {col}: oracle `{cut(x, 80)}` library `{cut(y, 80)}`")
        ta, tb = fa[11:], fb[11:]
        if ta == tb:
            continue
        if sorted(ta) == sorted(tb):
            notes.add("tag order")
            continue
        da = {t[:2]: t for t in ta}
        db = {t[:2]: t for t in tb}
        if set(da) != set(db) or len(ta) != len(tb):
            sa, sb = set(da), set(db)
            key = f"tags {sorted(sa - sb)}/{sorted(sb - sa)}"
            seen[key] += 1
            first.setdefault(key, f"record {i + 1} tags: oracle only {sorted(sa - sb)}, library only {sorted(sb - sa)}")
            continue
        if [t[:2] for t in ta] != [t[:2] for t in tb]:
            notes.add("tag order")
        for k in da:
            r = sam_tag_eq(da[k], db[k])
            if r is False:
                key = f"tag {k}"
                seen[key] += 1
                first.setdefault(key, f"record {i + 1} tag {k}: oracle `{cut(da[k], 80)}` library `{cut(db[k], 80)}`")
            elif r:
                notes.add(r)
    for key, n in seen.most_common():
        problems.append(first[key] + (f" ({n} records)" if n > 1 else ""))
    if problems:
        return False, "; ".join(problems[:4])
    return True, "; ".join(sorted(notes))


# VCF ------------------------------------------------------------

def parse_struct(line):
    """##KEY=<A=1,B="x,y"> -> (KEY, {A: 1, B: x,y}) with quotes removed; None if not structured."""
    m = re.match(r"##([^=]+)=<(.*)>$", line)
    if not m:
        return None
    body, d, i = m.group(2), {}, 0
    order = []
    while i < len(body):
        j = body.find("=", i)
        if j < 0:
            return None
        key = body[i:j]
        i = j + 1
        if i < len(body) and body[i] == '"':
            k, val = i + 1, []
            while k < len(body) and body[k] != '"':
                if body[k] == "\\" and k + 1 < len(body):
                    k += 1
                val.append(body[k])
                k += 1
            value = "".join(val)
            i = k + 1
        else:
            k = body.find(",", i)
            k = len(body) if k < 0 else k
            value = body[i:k]
            i = k
        d[key] = value
        order.append(key)
        if i < len(body) and body[i] == ",":
            i += 1
    return m.group(1), tuple(sorted(d.items()))


PASS_LINE = '##FILTER=<ID=PASS,Description="All filters passed">'


IUPAC_FIRST = {"R": "A", "Y": "C", "S": "C", "W": "A", "K": "G", "M": "A", "B": "C", "D": "A", "H": "A", "V": "A"}


def iupac_reduce(ref):
    return "".join(IUPAC_FIRST.get(c.upper(), c) if c.upper() in IUPAC_FIRST else c for c in ref)


def vcf_hnorm(x, strip=False):
    ps = parse_struct(x)
    if ps and strip:
        ps = (ps[0], tuple((k, v.strip()) for k, v in ps[1]))
    return str(ps) if ps else x


def compare_vcf(o, l):
    notes, problems = set(), []
    oh = [x for x in o if x.startswith("##")]
    lh = [x for x in l if x.startswith("##")]
    oc = [x for x in o if x.startswith("#") and not x.startswith("##")]
    lc = [x for x in l if x.startswith("#") and not x.startswith("##")]
    orr = [x for x in o if not x.startswith("#")]
    lr = [x for x in l if not x.startswith("#")]
    if oh != lh:
        a, b = list(oh), list(lh)
        if PASS_LINE in a and PASS_LINE not in b:
            a.remove(PASS_LINE)
            notes.add("no implicit PASS header line")
        if a != b:
            na, nb = [vcf_hnorm(x) for x in a], [vcf_hnorm(x) for x in b]
            if sorted(a) == sorted(b):
                notes.add("header line order")
            elif sorted(na) == sorted(nb):
                if na != nb:
                    notes.add("header line order")
                notes.add("header quoting/field order")
            elif sorted(vcf_hnorm(x, True) for x in a) == sorted(vcf_hnorm(x, True) for x in b):
                notes.add("htslib trims spaces at the ends of quoted header values")
            else:
                sa, sb = Counter(na), Counter(nb)
                ro = [x for x in a if (sa - sb)[vcf_hnorm(x)]]
                rl = [x for x in b if (sb - sa)[vcf_hnorm(x)]]
                problems.append(f"header: oracle only {cut(ro[:2], 220)}; library only {cut(rl[:2], 220)}")
    if oc != lc:
        problems.append(f"#CHROM line: oracle `{cut(oc)}` library `{cut(lc)}`")
    if len(orr) != len(lr):
        d = first_diff(orr, lr)
        problems.append(f"records: oracle {len(orr)}, library {len(lr)}; first difference at record {d[0] + 1}: "
                        f"oracle `{cut(d[1])}` library `{cut(d[2])}`")
        return False, "; ".join(problems)
    cols = ["CHROM", "POS", "ID", "REF", "ALT", "QUAL", "FILTER", "INFO", "FORMAT"]
    seen, first = Counter(), {}
    for i, (a, b) in enumerate(zip(orr, lr)):
        if a == b:
            continue
        fa, fb = a.split("\t"), b.split("\t")
        if len(fa) != len(fb):
            key = "columns"
            seen[key] += 1
            first.setdefault(key, f"record {i + 1} column count {len(fa)} vs {len(fb)}: oracle `{cut(a)}` "
                                  f"library `{cut(b)}`")
            continue
        for j, (x, y) in enumerate(zip(fa, fb)):
            if x == y:
                continue
            col = cols[j] if j < len(cols) else "sample"
            if col == "QUAL" and float_eq(x, y):
                notes.add("float")
                continue
            if col == "REF" and iupac_reduce(x) == y:
                notes.add("REF IUPAC codes reduced to a base when writing (VCF 4.3 §1.6.1.4)")
                continue
            if col == "INFO":
                r = info_eq(x, y)
                if r is not False:
                    notes.update(r)
                    continue
                key = "INFO " + info_diff_key(x, y)
            elif j >= 9:
                r = sample_eq(fa[8], x, y)
                if r is not False:
                    notes.update(r)
                    continue
                key = "sample"
            else:
                key = col
            seen[key] += 1
            xs, ys = x, y
            if col == "INFO":
                dx = dict(kv.split("=", 1) if "=" in kv else (kv, "") for kv in x.split(";"))
                dy = dict(kv.split("=", 1) if "=" in kv else (kv, "") for kv in y.split(";"))
                k = next((k for k in dx if dx[k] != dy.get(k)), None)
                if k is not None and k in dy:
                    a, b = dx[k], dy[k]
                    n = next((m for m, (p, q) in enumerate(zip(a, b)) if p != q), min(len(a), len(b)))
                    lo = max(0, n - 30)
                    xs, ys = f"{k}=...{a[lo:n + 40]}", f"{k}=...{b[lo:n + 40]}"
            first.setdefault(key, f"record {i + 1} {col}: oracle `{cut(xs, 100)}` library `{cut(ys, 100)}`"
                                  f" (at {fa[0]}:{fa[1]})")
    for key, n in seen.most_common():
        problems.append(first[key] + (f" ({n} records)" if n > 1 else ""))
    if problems:
        return False, "; ".join(problems[:4])
    return True, "; ".join(sorted(notes))


def info_diff_key(x, y):
    dx = dict(kv.split("=", 1) if "=" in kv else (kv, None) for kv in x.split(";"))
    dy = dict(kv.split("=", 1) if "=" in kv else (kv, None) for kv in y.split(";"))
    ks = sorted(k for k in set(dx) | set(dy) if dx.get(k, "<absent>") != dy.get(k, "<absent>"))
    return ",".join(ks[:3])


def values_eq(x, y):
    if x == y:
        return set()
    xs, ys = x.split(","), y.split(",")
    if len(xs) != len(ys):
        return False
    if all(float_eq(p, q) for p, q in zip(xs, ys)):
        return {"float"}
    return False


def info_eq(x, y):
    xa, ya = x.split(";"), y.split(";")
    notes = set()
    dx = dict(kv.split("=", 1) if "=" in kv else (kv, None) for kv in xa)
    dy = dict(kv.split("=", 1) if "=" in kv else (kv, None) for kv in ya)
    if list(dx) != list(dy):
        if set(dx) != set(dy):
            return False
        notes.add("INFO order")
    for k in dx:
        if dx[k] == dy[k]:
            continue
        if dx[k] is None or dy[k] is None:
            return False
        r = values_eq(dx[k], dy[k])
        if r is False:
            return False
        notes |= r
    return notes


def sample_eq(fmt, x, y):
    xs, ys = x.split(":"), y.split(":")
    notes = set()
    if len(xs) != len(ys):
        # trailing missing subfields may be dropped
        a, b = list(xs), list(ys)
        while a and a[-1] in (".", "./.", ".|."):
            a.pop()
        while b and b[-1] in (".", "./.", ".|."):
            b.pop()
        if a == b:
            return {"trailing missing sample fields"}
        if len(a) != len(b):
            return False
        xs, ys = a, b
        notes.add("trailing missing sample fields")
    for p, q in zip(xs, ys):
        if p == q:
            continue
        r = values_eq(p, q)
        if r is False:
            return False
        notes |= r
    return notes


# FASTQ ------------------------------------------------------------

NT16 = {c: c for c in "=ACMGRSVTWYHKDBN"}


def nt16(seq):
    return "".join(NT16.get(c, "N") for c in seq.upper())


def compare_fastq(o, l):
    if len(o) != len(l):
        d = first_diff(o, l)
        return False, f"records: oracle {len(o)}, library {len(l)}; first difference at {d[0] + 1}: " \
                      f"oracle `{cut(d[1])}` library `{cut(d[2])}`" if d else "count"
    notes = set()
    for i, (a, b) in enumerate(zip(o, l)):
        if a == b:
            continue
        fa, fb = a.split("\t"), b.split("\t")
        if len(fa) == 3 and len(fb) == 3 and fa[0] == fb[0] and fa[2] == fb[2] and nt16(fa[1]) == nt16(fb[1]):
            notes.add("htslib maps bases through seq_nt16 (case, non-IUPAC to N)")
            continue
        return False, f"record {i + 1}: oracle `{cut(a)}` library `{cut(b)}`"
    return True, "; ".join(sorted(notes))


# index ------------------------------------------------------------

def merge_chunks(s):
    if s in ("", "error"):
        return s
    cs = sorted(tuple(map(int, c.split("-"))) for c in s.split(","))
    out = []
    for u, v in cs:
        if out and (u <= out[-1][1] or u >> 16 == out[-1][1] >> 16):
            out[-1][1] = max(out[-1][1], v)
        else:
            out.append([u, v])
    return out


def compare_index(o, l):
    notes = set()
    a, b = list(o), list(l)
    if any(x.startswith("aux_unparsed") for x in b):
        a = [x for x in a if not x.startswith(("conf\t", "name\t"))]
        b = [x for x in b if not x.startswith("aux_unparsed")]
        notes.add("CSI auxiliary data (tabix configuration and names) left unparsed")
    if a == b:
        return True, "; ".join(sorted(notes))
    da = [x for x in a if not x.startswith("chunks\t")]
    db = [x for x in b if not x.startswith("chunks\t")]
    if da != db:
        d = first_diff(da, db)
        return False, f"line {d[0] + 1}: oracle `{cut(d[1])}` library `{cut(d[2])}`"
    ca = [x for x in a if x.startswith("chunks\t")]
    cb = [x for x in b if x.startswith("chunks\t")]
    if len(ca) != len(cb):
        return False, "chunk line count"
    for x, y in zip(ca, cb):
        if x == y:
            continue
        xf, yf = x.split("\t"), y.split("\t")
        mx, my = merge_chunks(xf[2] if len(xf) > 2 else ""), merge_chunks(yf[2] if len(yf) > 2 else "")
        if mx == my:
            notes.add("query chunks merged differently (same blocks)")
            continue
        return False, f"whole-reference query chunks for ref {xf[1]}: oracle `{cut(xf[2] if len(xf) > 2 else '', 90)}`" \
                      f" library `{cut(yf[2] if len(yf) > 2 else '', 90)}`"
    return True, "; ".join(sorted(notes))


def drop_duplicate_names(kind, lines):
    """htslib's faidx/fqidx keep only the first of several sequences with the same name."""
    seen, out, skip = set(), [], False
    for x in lines:
        if kind == "fasta":
            if x.startswith(">"):
                skip = x in seen
                seen.add(x)
            if not skip:
                out.append(x)
        else:
            name = x.split("\t")[0]
            if name not in seen:
                out.append(x)
            seen.add(name)
    return out


def compare_lines(o, l, kind=None):
    if o == l:
        return True, ""
    if kind in ("fasta", "fai", "fqi"):
        l2 = drop_duplicate_names(kind, l)
        if l2 != l and o == l2:
            return True, "keeps sequences with duplicate names (htslib keeps the first)"
    d = first_diff(o, l)
    return False, f"line {d[0] + 1}: oracle `{cut(d[1])}` library `{cut(d[2])}`"


def compare(kind, otext, ltext):
    o = otext.decode("latin-1").splitlines()
    l = ltext.decode("latin-1").splitlines()
    if o == l:
        return True, ""
    if kind in ("sam", "bam", "cram"):
        return compare_sam(o, l)
    if kind in ("vcf", "bcf"):
        return compare_vcf(o, l)
    if kind == "fastq":
        return compare_fastq(o, l)
    if kind in ("bai", "csi", "tbi"):
        return compare_index(o, l)
    return compare_lines(o, l, kind)


# ---------------------------------------------------------------- driver

def first_err(b):
    lines = [x for x in b.decode("latin-1").splitlines() if x.strip()]
    errs = [x for x in lines if re.search(r"error|fail|invalid|unsupported|panic|unexpected|truncat", x, re.I)]
    return cut((errs or lines or [""])[0], 200)


def one(path, kind, ref, scratch, env, libs):
    tmp = Path(tempfile.mkdtemp(dir=scratch))
    try:
        refarg = None
        if ref:
            link = tmp / ("ref" + "".join(Path(ref).suffixes[-2:] if str(ref).endswith(".gz") else [Path(ref).suffix]))
            link.symlink_to(ref)
            refarg = str(link)
        orc, oout, oerr = oracle(path, kind, refarg, tmp, env)
        res = {"file": str(path.relative_to(SRC)), "kind": kind, "ref": str(Path(ref).relative_to(SRC)) if ref else None,
               "oracle_rc": orc, "oracle_err": first_err(oerr) if orc else "", "libs": {}}
        for lib in libs:
            binary, extra, kinds = LIBS[lib]
            if kinds is not None and kind not in kinds:
                res["libs"][lib] = {"class": "n/a", "detail": "", "rc": None}
                continue
            cmd = [str(binary), kind, str(path)]
            if refarg and binary == PROBES["noodles"]:
                cmd.append(refarg)
            lrc, lout, lerr = run(cmd, env={**env, **extra})
            if lrc == 3:
                cls, detail = "unsupported", ""
            elif orc != 0:
                cls, detail = ("both-reject", first_err(lerr)) if lrc != 0 else ("lenient", "")
            elif lrc != 0:
                cls, detail = "lib-error", first_err(lerr)
            else:
                ok, detail = compare(kind, oout, lout)
                cls = ("format" if detail else "match") if ok else "mismatch"
            res["libs"][lib] = {"class": cls, "detail": detail, "rc": lrc}
        return res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# Causes, established by reducing the cases (see findings/): (library regex, kind regex, regex on "file | detail",
# note). The first rule that matches annotates the case in GAPS.md.
CAUSES = [
    ("noodles-lazy", "sam", r"invalid delimiter", "lazy `sam::Record`: an empty B array followed by another field "
     "(`ML:B:C<TAB>MN:i:4`) fails to parse (RecordBuf reads it): findings/noodles-sam-lazy-empty-array.md"),
    ("noodles-lazy", "bcf|vcf", r"vcf_file\.bcf", "the lazy record infers the first allele's phasing as VCF 4.4 §6.3.3 "
     "says; only the RecordBuf decoder fails"),
    # ---- noodles: SAM/BAM/CRAM
    ("noodles", "sam", r"number too large", "@SQ LN or a position past 2^31-1: SAM §1.3/§1.4 limit them (htslib's "
     "64-bit positions are an extension); read OK, the SAM writer refuses. Spec-allowed"),
    ("noodles", "sam", r"(c2#pad|xx#tlen2?|test_header)\.sam", "`@CO` with no TAB; SAM §1.3 requires `^@CO\\t.*`, htslib "
     "accepts. Spec-allowed"),
    ("noodles", "sam", r"reset/seq\.sam", "`@HD VN:1` does not match `/^[0-9]+\\.[0-9]+$/` (SAM §1.3). Spec-allowed"),
    ("noodles", "sam", r"auxf#values\.sam", "tag `A!` (SAM §1.5: `[A-Za-z][A-Za-z0-9]`) and lowercase hex in an H value "
     "(SAM §1.5: `[0-9A-F]`). Spec-allowed"),
    ("noodles", "sam", r"test_input_1_d\.sam", "`AS:I:50`: type `I` is BAM-only (SAM §1.5 types `AifZHB`). Spec-allowed"),
    ("noodles", "sam", r"view\.003", "CIGAR op `B` (htslib extension, not in SAM §1.4). Spec-allowed"),
    ("noodles", "sam", r"merge\.bed\.[12]\.sam", "RNAME not in @SQ; htslib warns and makes the read unmapped, SAM §1.4 "
     "requires it in @SQ. Spec-allowed"),
    ("noodles", "bam", r"invalid mate alignment start|number too small", "BAM next_pos < -1 (e.g. -129696966 with RNEXT `*`); SAM §4.2 "
     "allows -1 only. Spec-allowed"),
    ("noodles", "bam", r"colons\.bam", "reference name `chr1,chr3`: commas are not allowed (SAM §1.2.1); read OK, the "
     "SAM writer refuses. Spec-allowed"),
    ("noodles", "cram", r"auxf#values_java", "tag `A!` (SAM §1.5); read OK, the SAM writer refuses. Spec-allowed"),
    ("noodles", "cram", r"panicked", "panics instead of failing when a slice needs a reference the repository lacks, "
     "and decoding a reference-less (RR=false) multi-reference slice: findings/noodles-cram-no-reference-panic.md"),
    ("noodles", "cram", r"truncated", "no EOF container (CRAM §9); htslib warns and returns no records either"),
    ("noodles", "cram", r"checksum mismatch", "CRAM 2.0/2.1 (no container CRC32 before 3.0); noodles has no CRAM 2 "
     "support and no plans for it (zaeleus/noodles#374), the error reads as a checksum mismatch"),
    ("noodles", "cram", r"tags: oracle only \['MD', 'NM'\]", "htslib regenerates MD/NM on decode, noodles does not "
     "(CRAM §10.5 allows either; zaeleus/noodles#516, open); unmapped MAPQ 0 vs 255 is also #516; a missing QUAL read "
     "as Q0 is zaeleus/noodles#474"),
    ("noodles", "cram", r"QUAL: oracle `\*`", "missing QUAL decoded as Q0 x length: zaeleus/noodles#474 (open)"),
    ("noodles", "cram", r"TLEN", "three records of one template at identical coordinates (two flagged READ1|READ2): "
     "the sign htslib gives the middle one is not what noodles reconstructs; SAM §1.4 leaves the sign of middle "
     "segments undefined. Two-record pairs at identical coordinates agree"),
    # ---- noodles: VCF/BCF
    ("noodles", "vcf", r"annotate\.olap", "VCF 4.3 file redefines reserved INFO `DB` (Number=1,Type=String); the 4.3 "
     "spec forbids it (hts-specs failed_meta_format_011.vcf), noodles rejects by design (zaeleus/noodles#404)"),
    ("noodles", "vcf", r"annotate\.rename|annotate14|norm\.merge\.3|test-vcf-hdr-in", "header line without "
     "Description/Number, or with spaces around `=`; required by VCF §1.4. Spec-allowed"),
    ("noodles", "vcf", r"annotate21|annovar", "INFO key `A-A` / `1000g2012apr_eur` / `LJB2_GERP++` in a VCFv4.0/4.1 file: "
     "read OK, the writer applies the 4.3 key regex to every version: findings/noodles-vcf-info-key-regex.md"),
    ("noodles", "vcf", r"end-overlap-tscript|filter-missing-floats", "trailing `;` in INFO (empty field); htslib "
     "ignores it. Spec-allowed"),
    ("noodles", "vcf", r"ex2\.vcf", "`HOMSEQ` (Number=., Type=String) given without a value. Spec-allowed"),
    ("noodles", "vcf", r"norm\.vcf", "`AC=` (empty value). Spec-allowed"),
    ("noodles", "vcf", r"query\.(filter\.5|func\.1|pbinom\.1)", "spaces after the INFO column (`AD=0,0,0  `). "
     "Spec-allowed"),
    ("noodles", "vcf", r"setGT\.4", "more sample columns than #CHROM names. Spec-allowed"),
    ("noodles", "vcf", r"norm\.setref|query\.filter\.15", "REF `.` or `*` (VCF §1.6.1: A,C,G,T,N); read OK, the "
     "writer refuses. Spec-allowed"),
    ("noodles", "vcf", r"view64bit\.1", "INFO Integer -2147483641, in the range VCF §1.3 reserves (−2^31..−2^31+7); "
     "read OK, the writer refuses. Spec-allowed"),
    ("noodles", "vcf", r"view64bit|longrefs/index\.vcf", "64-bit INFO integers or POS (htslib extension; VCF Integer "
     "is 32-bit). Spec-allowed"),
    ("noodles", "vcf", r"noroundtrip", "FORMAT `GT:GT` (duplicate keys are not allowed, VCF §1.6.2). Spec-allowed"),
    ("noodles", "vcf", r"%2C", "the writer percent-encodes `,` in a Number=1 String (EXP=a,b -> a%2Cb) even in "
     "VCFv4.2: findings/noodles-vcf-percent-encoding.md"),
    ("noodles", "vcf", r"##SAMPLE", "`##SAMPLE` values with nested `<...>`: noodles splits them at commas and drops "
     "`MetadataResource`; not valid structured-line syntax (VCF §1.4), but htslib keeps the line"),
    ("noodles", "vcf", r"vcf44_1", "VCF 4.4 GT `/.` and `|.`: noodles keeps the explicit `/` (VCF 4.4 §1.6.2: an "
     "omitted first indicator means `|` for haploid); htslib prints `/.` as `.`, which changes it. The oracle is wrong"),
    ("noodles", "vcf", r"REF: oracle", "REF IUPAC codes"),
    ("noodles", "bcf", r"vcf_file\.bcf", "haploid GT with the phase bit clear (`0x06 0x81`), as VCF 4.3 §6.3.3 "
     "encodes it: the RecordBuf decoder keeps the bit, the writer rejects it: findings/noodles-bcf-gt-first-allele-phasing.md"),
    # ---- noodles: FASTA/FASTQ
    ("noodles", "fasta|fai", r"faidx\.fa", "a record with an empty name (`>`); htslib indexes it"),
    ("noodles", "fasta|fai", r"EDUMMY0002|dict\.fa", "spaces/TABs inside or after sequence lines are kept as "
     "sequence characters (as biogo does). htslib is not consistent either: faidx leaves them out of the length "
     "but its fetch returns them (dropping bases at the end), and CRAM decoding with such a reference fails "
     "(`Malformed reference file`). A difference, no spec"),
    ("noodles|biogo", "fai", r"consensus\.beyond", "last line without a newline: htslib's line width counts the "
     "missing newline, noodles and biogo do not"),
    ("noodles|biogo", "fasta|fai", r"consensus(\.12)?\.fa", "lines of different lengths within a sequence: faidx "
     "refuses; noodles reads the records sequentially"),
    ("noodles", "fastq|fqi", r"multiline|fastqs", "multi-line FASTQ (sequence and qualities wrapped): "
     "findings/noodles-fastq-multiline.md"),
    ("noodles", "fastq|fqi", r"6\.(empty|truncated)", "empty or truncated gzip FASTQ: htslib cannot detect the format"),
    ("noodles", "sam", r"1_name_sort\.expected", "empty file: htslib cannot detect a format, noodles reads no header "
     "and no records"),
    # ---- biogo
    ("biogo", "sam", r"(mp_2018|reset/seq)\.sam", "last line has no newline and is dropped silently: "
     "findings/biogo-sam-last-line.md"),
    ("biogo", "sam|bam", r"header: oracle only \['@CO", "@CO text cut at the first TAB: "
     "findings/biogo-sam-header-rewrites.md"),
    ("biogo", "sam", r"xx#u\.sam", "SEQ `U` becomes `N` (htslib maps U to T; SAM §4.2.3 maps other letters to N)"),
    ("biogo", "bam", r"tag ha:", "H values read from BAM are hex-encoded twice: findings/biogo-hex-tag.md"),
    ("biogo", "sam", r"index out of range \[1\] with length 1", "panics on an empty B array (`ML:B:C`): "
     "findings/biogo-sam-empty-aux-values.md"),
    ("biogo", "sam", r'invalid aux tag field: "[A-Za-z][A-Za-z0-9]:[ZH]:"', "rejects an empty Z or H value, which "
     "SAM §1.5 allows: findings/biogo-sam-empty-aux-values.md"),
    ("biogo", "sam", r"reference length out of range", "@SQ LN past 2^31-1 (SAM §1.3). Spec-allowed"),
    ("biogo", "sam", r'malformed header line: .*"@CO"', "`@CO` with no TAB (SAM §1.3). Spec-allowed"),
    ("biogo", "sam", r'"AS:I:50"', "type `I` in SAM text (SAM §1.5). Spec-allowed"),
    ("biogo", "sam", r"sequence/CIGAR length mismatch", "CIGAR with `B` or with `S` between M ops (not SAM §1.4); "
     "the message is misleading. Spec-allowed"),
    ("biogo", "sam", r"no reference with name", "RNAME not in @SQ (SAM §1.4). Spec-allowed"),
    ("biogo", "bam", r"reference already used", "BAM whose text header has no @SQ for the binary reference list: "
     "findings/biogo-bam-refs-without-sq-text.md"),
    ("biogo", "fasta|fai", r"duplicate sequence identifier", "duplicate names: biogo refuses, htslib keeps the first"),
    ("biogo", "fasta|fai", r"faidx\.fa", "a record with an empty name (`>`); htslib indexes it"),
    ("biogo", "fasta|fai", r"consensus\.overlaps\.2|norm\.breakend\.1", "blank line after a sequence shifts the next "
     "record's offset by one: findings/biogo-fai-blank-line.md"),
    ("biogo", "fai|fasta", r"dict\.fa", "spaces/TABs inside sequence lines kept as sequence characters (as "
     "noodles); htslib's faidx is inconsistent there (see the noodles entry). A difference, no spec"),
]


def cause(lib, r):
    x = r["libs"][lib]
    hay = f"{r['file']} | {x['detail']}"
    for name in [lib, lib.removesuffix("-lazy")]:
        for lr, kr, rx, note in CAUSES:
            if re.fullmatch(lr, name) and re.fullmatch(kr, r["kind"]) and re.search(rx, hay):
                return note
    return ""


CLASSES = ["match", "format", "mismatch", "lib-error", "unsupported", "both-reject", "lenient"]


def write_md(results, path):
    libs = list(LIBS)
    kinds = [k for k in FORMAT_ORDER if any(r["kind"] == k for r in results)]
    L = []
    L.append("# What noodles and biogo/hts read, against htslib 1.25")
    L.append("")
    L.append("Generated by `python3 -I probes/run.py` (about 20 s) from the test files of htslib, samtools and bcftools "
             "1.25 (`oracle/src/*/test`; the copies of htslib bundled in samtools and bcftools skipped). Probes: "
             "`probes/rs` over noodles " + NOODLES_VERSION + "; `probes/go` over biogo/hts " + BIOGO_VERSION +
             " (the latest tag; master is the same commit). Every record is parsed: noodles into `RecordBuf` "
             "(**noodles**) and, for SAM/BAM/VCF/BCF, also through the lazy record types (**noodles-lazy**); both are "
             "printed by noodles' own SAM/VCF writers, so a few errors are the writer's (marked `write:`; for "
             "noodles-lazy that includes fields the lazy record parses only when the writer reads them).")
    L.append("")
    L.append("Oracle: `samtools view -h --no-PG [-T ref]` (SAM/BAM/CRAM; the CRAM reference is the test FASTA whose "
             "M5, or else names and lengths, match the @SQ lines; `REF_PATH` points at an empty directory), `bcftools "
             "view --no-version` (VCF/BCF), `samtools faidx --fai-idx` then `-n 60` for every name (FASTA) and the "
             ".fai it builds (fai), htslib's FASTQ reader through `samtools view` (FASTQ: name, sequence, qualities; "
             "the /1 /2 it moves into FLAG put back), `samtools fqidx --fai-idx` (fqi), `probes/c/idxdump` over libhts "
             "(BAI/CSI/TBI: tabix configuration and names, per-reference mapped/unmapped counts, unplaced count, "
             "chunks of a whole-reference query), the decompressed lines (CRAI). The kind comes from the extension, "
             "corrected by `htsfile` for alignment and variant files; compression is sniffed by the probes.")
    L.append("")
    L.append("Classes: **match** identical text; **format** same data, different text (the normalization is named "
             "below); **mismatch** different data; **lib-error** the library fails where htslib reads (`w` = of "
             "which in the writer); **unsupported** no reader in the library; **both-reject** htslib and the library "
             "both reject; **lenient** htslib rejects, the library reads. Many test files are deliberately invalid: "
             "most lib-errors below are the library holding to the spec where htslib is lenient (marked "
             "*Spec-allowed*).")
    L.append("")
    L.append("## Counts")
    L.append("")
    L.append("| format | files | htslib rejects | library | " + " | ".join(CLASSES) + " |")
    L.append("|---|--:|--:|---|" + "--:|" * len(CLASSES))
    for k in kinds:
        rs = [r for r in results if r["kind"] == k]
        orej = sum(1 for r in rs if r["oracle_rc"] != 0)
        for lib in libs:
            if all(r["libs"][lib]["class"] == "n/a" for r in rs):
                continue
            c = Counter(r["libs"][lib]["class"] for r in rs)
            cells = []
            for x in CLASSES:
                n = c.get(x, 0)
                if x == "lib-error" and n:
                    w = sum(1 for r in rs if r["libs"][lib]["class"] == x and "write:" in r["libs"][lib]["detail"])
                    cells.append(f"{n} ({w} w)" if w else str(n))
                else:
                    cells.append(str(n) if n else "")
            L.append(f"| {k} | {len(rs)} | {orej or ''} | {lib} | " + " | ".join(cells) + " |")
    L.append("")
    L.append("## Formatting-only differences")
    L.append("")
    for lib in libs:
        c = Counter()
        for r in results:
            x = r["libs"][lib]
            if x["class"] == "format":
                for n in x["detail"].split("; "):
                    c[(r["kind"], n)] += 1
        if c:
            L.append(f"- **{lib}**: " + "; ".join(f"{k} {n} ({v})" for (k, n), v in sorted(c.items())))
    L.append("")
    L.append("Notes: *float* is noodles writing `f`/`B:f`/VCF Float values with the shortest round-trip digits where "
             "htslib uses `%g` (findings/noodles-sam-float-format.md); *header line/field order* is noodles and biogo "
             "writing headers grouped by kind with standard fields first (noodles: zaeleus/noodles#413); *no "
             "implicit PASS header line* is htslib adding `##FILTER=<ID=PASS>`; *trailing missing sample fields* is "
             "htslib dropping trailing `:.`; *adds @HD SO:unknown* and *UR rewritten* are biogo "
             "(findings/biogo-sam-header-rewrites.md; the UR rewrite changes `https:` URLs and relative paths, so "
             "it is a data change, kept here only because the value is otherwise the same); *hex-case* is biogo "
             "writing H values in lower case, which SAM §1.5 (`[0-9A-F]`) does not allow (findings/biogo-hex-tag.md); *CSI auxiliary data left unparsed* is biogo's "
             "`csi.Index.Auxilliary` (raw bytes: no tabix configuration or names from a CSI).")
    L.append("")
    for lib in libs:
        L.append(f"## {lib}")
        L.append("")
        for cls in ["mismatch", "lib-error", "lenient", "unsupported"]:
            rs = [r for r in results if r["libs"][lib]["class"] == cls]
            if not rs:
                continue
            L.append(f"### {lib}: {cls} ({len(rs)})")
            L.append("")
            if cls == "unsupported":
                by = Counter(r["kind"] for r in rs)
                L.append("Kinds: " + ", ".join(f"{k} ({v})" for k, v in sorted(
                    by.items(), key=lambda kv: FORMAT_ORDER.index(kv[0]))) + ".")
                L.append("")
                continue
            groups = defaultdict(list)
            for r in rs:
                groups[cause(lib, r)].append(r)
            for note, grs in sorted(groups.items(), key=lambda kv: (kv[0] == "", -len(kv[1]))):
                if note:
                    first = grs[0]["libs"][lib]["detail"].replace("|", "\\|")
                    files = ", ".join(f"`{r['file']}`" + (f" ({r['kind']})" if r["kind"] not in ("sam", "vcf") else "")
                                      for r in grs[:12]) + (f", and {len(grs) - 12} more" if len(grs) > 12 else "")
                    L.append(f"- {note}. {len(grs)} file{'s' if len(grs) > 1 else ''}: {files}. First: {cut(first, 260)}")
                else:
                    for r in grs:
                        det = r["libs"][lib]["detail"].replace("|", "\\|")
                        oerr = r["oracle_err"].replace("|", "\\|")
                        extra = f" — htslib: {oerr}" if cls == "lenient" and oerr else ""
                        L.append(f"- `{r['file']}` ({r['kind']}): {cut(det, 300)}{extra}")
            L.append("")
    L.append("## noodles: RecordBuf against the lazy records")
    L.append("")
    diff = [r for r in results if r["libs"]["noodles-lazy"]["class"] not in ("n/a", r["libs"]["noodles"]["class"])]
    for r in diff:
        a, b = r["libs"]["noodles"], r["libs"]["noodles-lazy"]
        L.append(f"- `{r['file']}`: RecordBuf {a['class']}, lazy {b['class']} ({cut(b['detail'] or a['detail'], 120)})")
    L.append("")
    L.append("## Both reject (agreement)")
    L.append("")
    for k in kinds:
        rs = [r for r in results if r["kind"] == k and r["oracle_rc"] != 0]
        if not rs:
            continue
        L.append(f"- {k}: " + ", ".join(
            f"`{r['file']}`" + "".join(f" [{lib}: {r['libs'][lib]['class']}" + (
                ", panics" if "panic" in r["libs"][lib]["detail"] else "") + "]"
                for lib in libs if r["libs"][lib]["class"] not in ("both-reject", "n/a", "unsupported"))
            + "".join(f" [{lib} panics]" for lib in libs if r["libs"][lib]["class"] == "both-reject"
                      and "panic" in r["libs"][lib]["detail"])
            for r in rs))
    L.append("")
    path.write_text("\n".join(L) + "\n")


NOODLES_VERSION = "?"
BIOGO_VERSION = "?"


def versions():
    global NOODLES_VERSION, BIOGO_VERSION
    lock = ROOT / "probes" / "rs" / "Cargo.lock"
    if lock.exists():
        m = re.search(r'name = "noodles"\nversion = "([^"]+)"', lock.read_text())
        crates = re.findall(r'name = "(noodles-[a-z]+)"\nversion = "([^"]+)"', lock.read_text())
        if m:
            NOODLES_VERSION = m.group(1) + " (" + ", ".join(f"{a} {b}" for a, b in crates if a in (
                "noodles-sam", "noodles-bam", "noodles-cram", "noodles-vcf", "noodles-bcf", "noodles-csi",
                "noodles-tabix", "noodles-fasta", "noodles-fastq")) + ")"
    gomod = ROOT / "probes" / "go" / "go.mod"
    if gomod.exists():
        m = re.search(r"github.com/biogo/hts (v\S+)", gomod.read_text())
        if m:
            BIOGO_VERSION = m.group(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--only", help="regex on the relative file path")
    ap.add_argument("--kind", help="comma-separated kinds")
    ap.add_argument("--json", help="where to write all results (default: <scratch>/results.json)")
    ap.add_argument("--scratch", default=os.environ.get("TMPDIR", "/tmp"))
    ap.add_argument("--no-md", action="store_true")
    args = ap.parse_args()
    versions()
    scratch = Path(tempfile.mkdtemp(prefix="probes-", dir=args.scratch))
    refpath = scratch / "empty-ref-path"
    refpath.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("REF_CACHE", "REF_PATH", "HTS_PATH")}
    env["REF_PATH"] = str(refpath)  # never fetch references from the network
    files = collect()
    if args.only:
        files = [(p, k) for p, k in files if re.search(args.only, str(p.relative_to(SRC)))]
    if args.kind:
        ks = args.kind.split(",")
        files = [(p, k) for p, k in files if k in ks]
    m5map = build_ref_map(scratch) if any(k == "cram" for _, k in files) else ({}, {})
    refs = {p: cram_reference(p, m5map, env) for p, k in files if k == "cram"}
    results = []
    with cf.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = [ex.submit(one, p, k, refs.get(p), scratch, env, list(LIBS)) for p, k in files]
        for i, f in enumerate(cf.as_completed(futs)):
            results.append(f.result())
            if (i + 1) % 100 == 0:
                print(f"{i + 1}/{len(futs)}", file=sys.stderr)
    results.sort(key=lambda r: (FORMAT_ORDER.index(r["kind"]), r["file"]))
    jpath = Path(args.json) if args.json else scratch / "results.json"
    jpath.write_text(json.dumps(results, indent=1))
    if not args.no_md:
        write_md(results, ROOT / "findings" / "GAPS.md")
    for lib in LIBS:
        c = Counter(r["libs"][lib]["class"] for r in results)
        print(lib, dict(c))
    print("results:", jpath)
    shutil.rmtree(refpath, ignore_errors=True)


if __name__ == "__main__":
    main()
