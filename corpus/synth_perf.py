"""Synthetic paired-end data for the performance set: aligner-like, large, deterministic.

Usage:
  python3 -I corpus/synth_perf.py ref OUT.fa [seed]             the reference (FASTA, 60 columns)
  python3 -I corpus/synth_perf.py sam REF.fa PAIRS [seed] > out.sam
  python3 -I corpus/synth_perf.py regions REF.fa N [seed] > regions.txt

Unlike synth.py (edge cases, every aux type), these reads look like a short-read aligner's output: 151 bp pairs
from a random genome with a few mismatches, Illumina instrument names with tile and x/y, NovaSeq-binned qualities,
NM/MD/AS/XS/MC/RG tags, about 8% duplicate pairs (a quarter of them optical), 1% pairs with an unmapped mate and 0.3%
unmapped pairs at the end. Pairs come out in the order an aligner writes them (mates adjacent, not sorted).
"""
import random
import sys

CONTIGS = [("chr1", 50_000_000), ("chr2", 40_000_000), ("chr3", 30_000_000), ("chr4", 20_000_000),
           ("chr5", 10_000_000), ("chrM", 16_569)]
LINE = 60
READ = 151
QBINS = "F:,#"  # NovaSeq: Q37, Q25, Q11, Q2


def make_ref(path, seed):
    rng = random.Random(seed)
    table = bytes(b"ACGT"[i & 3] for i in range(256))
    with open(path, "wb") as f:
        for name, length in CONTIGS:
            seq = rng.randbytes(length).translate(table)
            f.write(b">" + name.encode() + b"\n")
            for i in range(0, length, LINE):
                f.write(seq[i:i + LINE] + b"\n")


def read_ref(path):
    seqs, name, parts = {}, None, []
    with open(path, "rb") as f:
        for line in f:
            if line.startswith(b">"):
                if name:
                    seqs[name] = b"".join(parts).decode()
                name, parts = line[1:].split()[0].decode(), []
            else:
                parts.append(line.rstrip(b"\n"))
    if name:
        seqs[name] = b"".join(parts).decode()
    return seqs


def regions(ref, n, seed):
    rng = random.Random(seed)
    seqs = read_ref(ref)
    names = [c for c, _ in CONTIGS]
    weights = [len(seqs[c]) for c in names]
    out = sys.stdout
    for name in rng.choices(names, weights, k=n):
        length = len(seqs[name])
        beg = rng.randrange(1, length - 1000)
        out.write(f"{name}:{beg}-{beg + rng.randrange(50, 1000)}\n")


def quality_pool(rng, n):
    pool = []
    for _ in range(n):
        q = []
        state = 0
        for i in range(READ):
            r = rng.random()
            if state == 0:
                state = 1 if r < 0.04 else (2 if r < 0.05 else 0)
            elif state in (1, 2):
                state = 0 if r < 0.5 else state
            if i > READ - 15 and rng.random() < 0.08:
                state = 2
            q.append(QBINS[state] if rng.random() > 0.001 else "#")
        pool.append("".join(q))
    return pool


def sam(ref, pairs, seed):
    rng = random.Random(seed)
    seqs = read_ref(ref)
    names = [c for c, _ in CONTIGS if c != "chrM"]
    weights = [len(seqs[c]) for c in names]
    quals = quality_pool(rng, 4096)
    tiles = [f"{s}{w}{t:02d}" for s in (1, 2) for w in (1, 2, 3, 4, 5, 6) for t in range(1, 79)]
    other = {"A": "CGT", "C": "AGT", "G": "ACT", "T": "ACG"}
    out = sys.stdout
    w = out.write
    w("@HD\tVN:1.6\tSO:unsorted\tGO:query\n")
    for name, _ in CONTIGS:
        w(f"@SQ\tSN:{name}\tLN:{len(seqs[name])}\n")
    w("@RG\tID:L1\tSM:NA00001\tLB:lib1\tPL:ILLUMINA\tPU:HVK2CDSXY.1\n")
    w("@RG\tID:L2\tSM:NA00001\tLB:lib1\tPL:ILLUMINA\tPU:HVK2CDSXY.2\n")
    w("@PG\tID:bwa\tPN:bwa\tVN:0.7.18-r1243\tCL:bwa mem -t 16 -R @RG\\tID:L1 ref.fa r1.fq r2.fq\n")

    def mismatch(s):
        """The read's bases with 0-3 mismatches; returns (seq, NM, MD)."""
        k = rng.choices((0, 1, 2, 3), (70, 20, 7, 3))[0]
        if not k:
            return s, 0, str(len(s))
        at = sorted(rng.sample(range(len(s)), k))
        b, md, last = list(s), [], 0
        for i in at:
            md.append(str(i - last) + s[i])
            b[i] = rng.choice(other[s[i]])
            last = i + 1
        md.append(str(len(s) - last))
        return "".join(b), k, "".join(md)

    def shape(contig, pos):
        """CIGAR, SEQ, reference span, NM, MD for one mapped read at pos (1-based)."""
        g = seqs[contig]
        r = rng.random()
        if r < 0.95:
            s, nm, md = mismatch(g[pos - 1:pos - 1 + READ])
            return f"{READ}M", s, READ, nm, md
        if r < 0.98:
            c = rng.randrange(5, 40)
            s, nm, md = mismatch(g[pos - 1:pos - 1 + READ - c])
            clip = "".join(rng.choice("ACGT") for _ in range(c))
            return f"{READ - c}M{c}S", s + clip, READ - c, nm, md
        a = rng.randrange(20, READ - 20)
        if r < 0.99:
            i = rng.randrange(1, 4)
            left, right = g[pos - 1:pos - 1 + a], g[pos - 1 + a:pos - 1 + READ - i]
            ins = "".join(rng.choice("ACGT") for _ in range(i))
            return f"{a}M{i}I{READ - a - i}M", left + ins + right, READ - i, i, str(READ - i)
        d = rng.randrange(1, 6)
        left, right = g[pos - 1:pos - 1 + a], g[pos - 1 + a + d:pos - 1 + READ + d]
        return f"{a}M{d}D{READ - a}M", left + right, READ + d, d, f"{a}^{g[pos - 1 + a:pos - 1 + a + d]}{READ - a}"

    serial = 0
    unmapped_tail = []
    pending_dups = []
    for p in range(pairs):
        if pending_dups and (rng.random() < 0.5 or p == pairs - 1):
            base, optical = pending_dups.pop(rng.randrange(len(pending_dups)))
        else:
            base, optical = None, False
        serial += 1
        lane = 1 if rng.random() < 0.5 else 2
        if base and optical:
            tile, x, y = base["tile"], base["x"] + rng.randrange(-80, 81), base["y"] + rng.randrange(-80, 81)
        else:
            tile, x, y = rng.choice(tiles), rng.randrange(1000, 32000), rng.randrange(1000, 37000)
        qname = f"A00742:381:HVK2CDSXY:{lane}:{tile}:{x}:{y}"
        rg = f"L{lane}"
        if rng.random() < 0.003:
            unmapped_tail.append((qname, rg))
            continue
        if base:
            contig, pos1, pos2, rev1 = base["contig"], base["pos1"], base["pos2"], base["rev1"]
        else:
            contig = rng.choices(names, weights)[0]
            insert = max(READ + 10, min(900, int(rng.gauss(380, 80))))
            pos1 = rng.randrange(1, len(seqs[contig]) - insert - 10)
            pos2 = pos1 + insert - READ
            rev1 = rng.random() < 0.5
        if not base and rng.random() < 0.08:
            pending_dups.append(({"contig": contig, "pos1": pos1, "pos2": pos2, "rev1": rev1,
                                  "tile": tile, "x": x, "y": y}, rng.random() < 0.25))
        mate_unmapped = rng.random() < 0.01
        c1, s1, span1, nm1, md1 = shape(contig, pos1)
        if mate_unmapped:
            c2, s2, span2 = "*", "".join(rng.choice("ACGT") for _ in range(READ)), 0
        else:
            c2, s2, span2, nm2, md2 = shape(contig, pos2)
        q1, q2 = rng.choice(quals), rng.choice(quals)
        q1 = q1[:len(s1)] if len(s1) <= READ else q1 + "F" * (len(s1) - READ)
        q2 = q2[:len(s2)] if len(s2) <= READ else q2 + "F" * (len(s2) - READ)
        mq1 = 60 if rng.random() > 0.06 else rng.choice((0, 0, 3, 17, 27))
        mq2 = 60 if rng.random() > 0.06 else rng.choice((0, 0, 3, 17, 27))
        if mate_unmapped:
            f1 = 0x1 | 0x8 | 0x40 | (0x10 if rev1 else 0)
            f2 = 0x1 | 0x4 | 0x80 | (0x20 if rev1 else 0)
            w(f"{qname}\t{f1}\t{contig}\t{pos1}\t{mq1}\t{c1}\t=\t{pos1}\t0\t{s1}\t{q1}\t"
              f"NM:i:{nm1}\tMD:Z:{md1}\tAS:i:{READ - 5 * nm1}\tXS:i:{rng.randrange(0, 60)}\tRG:Z:{rg}\n")
            w(f"{qname}\t{f2}\t{contig}\t{pos1}\t0\t*\t=\t{pos1}\t0\t{s2}\t{q2}\t"
              f"MC:Z:{c1}\tAS:i:0\tXS:i:0\tRG:Z:{rg}\n")
            continue
        # FR pairs: the leftmost read is forward; rev1 says whether read 1 is the reverse (rightmost) one.
        tlen = pos2 + span2 - pos1
        left = (f"{c1}\t{s1}\t{q1}\t{mq1}\t{nm1}\t{md1}", pos1)
        right = (f"{c2}\t{s2}\t{q2}\t{mq2}\t{nm2}\t{md2}", pos2)
        first, second = (right, left) if rev1 else (left, right)
        for fl, (fields, pos), (mfields, mpos) in ((0x40, first, second), (0x80, second, first)):
            cig, seq, qual, mq, nm, md = fields.split("\t")
            mcig = mfields.split("\t")[0]
            forward = pos == pos1
            flag = 0x1 | 0x2 | fl | (0x20 if forward else 0x10)
            w(f"{qname}\t{flag}\t{contig}\t{pos}\t{mq}\t{cig}\t=\t{mpos}\t{tlen if forward else -tlen}\t{seq}\t"
              f"{qual}\tNM:i:{nm}\tMD:Z:{md}\tMC:Z:{mcig}\tAS:i:{READ - 5 * int(nm)}\t"
              f"XS:i:{rng.randrange(0, 60)}\tRG:Z:{rg}\n")
    for qname, rg in unmapped_tail:
        s1 = "".join(rng.choice("ACGT") for _ in range(READ))
        s2 = "".join(rng.choice("ACGT") for _ in range(READ))
        w(f"{qname}\t77\t*\t0\t0\t*\t*\t0\t0\t{s1}\t{rng.choice(quals)}\tAS:i:0\tXS:i:0\tRG:Z:{rg}\n")
        w(f"{qname}\t141\t*\t0\t0\t*\t*\t0\t0\t{s2}\t{rng.choice(quals)}\tAS:i:0\tXS:i:0\tRG:Z:{rg}\n")


def main():
    mode = sys.argv[1]
    if mode == "ref":
        make_ref(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    elif mode == "sam":
        sam(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 2)
    elif mode == "regions":
        regions(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 3)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
