"""Synthetic FASTQ for `samtools import` (slice 3), in the shapes labs deliver: R1/R2 pairs with CASAVA comments and
index sequences, /1 /2 suffixes, interleaved, single-end, SAM tags in comments, gzip (one member and several, as
`cat R1.fq.gz R2.fq.gz` gives), BGZF, CRLF line ends, and a few damaged ones. Deterministic.

Usage: python3 -I corpus/synth_fq.py OUTDIR N_PAIRS SEED
"""
import gzip
import os
import random
import sys

out, n, seed = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rng = random.Random(seed)
os.makedirs(out, exist_ok=True)


def rec(name, comment, length):
    s = "".join(rng.choice("ACGT") if rng.random() > 0.005 else "N" for _ in range(length))
    q = "".join(chr(33 + rng.randrange(2, 42)) for _ in range(length))
    return f"@{name}{(' ' + comment) if comment else ''}\n{s}\n+\n{q}\n"


def write(fn, text, gz=False):
    p = os.path.join(out, fn)
    if gz:
        with open(p, "wb") as f:
            f.write(gzip.compress(text.encode(), compresslevel=6, mtime=0))
    else:
        with open(p, "w", newline="") as f:
            f.write(text)
    return p


pairs = []
for i in range(n):
    tile, x, y = rng.choice([1101, 1102, 2101]), rng.randrange(1000, 30000), rng.randrange(1000, 30000)
    name = f"SIM:1:FC1:1:{tile}:{x}:{y}"
    bc1 = "".join(rng.choice("ACGT") for _ in range(8))
    bc2 = "".join(rng.choice("ACGT") for _ in range(8))
    filt = "Y" if rng.random() < 0.03 else "N"
    length = rng.choice([100, 150, 151]) if rng.random() > 0.05 else rng.randrange(1, 151)
    pairs.append((name, bc1, bc2, filt, length))

r1 = "".join(rec(nm, f"1:{f}:0:{b1}+{b2}", ln) for nm, b1, b2, f, ln in pairs)
r2 = "".join(rec(nm, f"2:{f}:0:{b1}+{b2}", ln) for nm, b1, b2, f, ln in pairs)
write("casava_R1.fq", r1)
write("casava_R2.fq", r2)
write("casava_R1.fq.gz", r1, gz=True)
write("casava_R2.fq.gz", r2, gz=True)
# `cat R1.fq.gz R2.fq.gz | samtools import -i -s -`, as GenACGT feeds it: two gzip members in one stream.
with open(os.path.join(out, "cat_R1R2.fq.gz"), "wb") as f:
    f.write(gzip.compress(r1.encode(), mtime=0) + gzip.compress(r2.encode(), mtime=0))

s1 = "".join(rec(f"r{i}/1", None, 50) for i in range(n // 4))
s2 = "".join(rec(f"r{i}/2", None, 50) for i in range(n // 4))
write("slash_R1.fq", s1)
write("slash_R2.fq", s2)
inter = []
for i in range(n // 4):
    inter.append(rec(f"q{i}/1", None, 75))
    inter.append(rec(f"q{i}/2", None, 75))
write("interleaved.fq", "".join(inter))
# Interleaved with CASAVA comments: read numbers from the comment only.
write("interleaved_casava.fq", "".join(rec(nm, f"{k}:N:0:{b1}", 60) for nm, b1, _, _, _ in pairs[: n // 4] for k in (1, 2)))
write("single.fq", "".join(rec(f"se{i}", None, rng.choice([36, 100])) for i in range(n // 4)))
# SAM tags in the comment (import -T), tab separated, as `samtools fastq -T` writes them.
write("tags.fq", "".join(rec(f"t{i}", "\t".join(
    t for t in [f"RG:Z:rg{1 + i % 2}", f"BC:Z:ACGT{i % 7}", f"XA:i:{i}", f"XZ:Z:z{i}" if i % 3 else "", "AA:A:q" if i % 5 == 0 else ""] if t),
    40) for i in range(200)))
# Index reads in their own files (import --i1/--i2), and read files to go with them.
write("idx_I1.fq", "".join(rec(nm, None, 8) for nm, *_ in pairs[:300]))
write("idx_I2.fq", "".join(rec(nm, None, 8) for nm, *_ in pairs[:300]))
write("idx_R1.fq", "".join(rec(nm, None, 30) for nm, *_ in pairs[:300]))
write("idx_R2.fq", "".join(rec(nm, None, 30) for nm, *_ in pairs[:300]))
# CRLF line ends; an empty file; a record cut short; a quality line shorter than the sequence; no '@'.
write("crlf.fq", "".join(rec(f"c{i}", None, 20) for i in range(50)).replace("\n", "\r\n"))
write("empty.fq", "")
write("truncated.fq", "".join(rec(f"x{i}", None, 30) for i in range(20))[:-17])
write("badqual.fq", rec("ok", None, 10) + "@bad\nACGTACGT\n+\nIIII\n" + rec("after", None, 10))
write("noat.fq", "ACGT\n+\nIIII\n")
# Mismatched pair counts (R2 shorter) and mismatched names.
write("short_R2.fq", "".join(rec(f"r{i}/2", None, 50) for i in range(n // 4 - 3)))
