"""Synthetic edge cases for samtools mpileup (the text pileup): a small reference and reads that exercise every part of
its output that slice 5's aligner-like data leave out.

Usage:
  python3 -I corpus/synth_smp.py ref OUT.fa             the reference (c1 2000, c2 1500 in the header but 1200 here,
                                                        c3 300 with no reads, c4 500); lower case and IUPAC codes
  python3 -I corpus/synth_smp.py sam REF.fa [RG] [seed] > out.sam   the reads (read group RG, default a)

The reads: CIGARs with N (spliced), I, D, I next to D, P pads, soft and hard clips, an insertion or a deletion at a
read's first or last base; SEQ "*" and QUAL "*"; MAPQ 0, 255 and above 93; low base qualities; proper pairs whose
mates overlap, orphans (paired, not proper), duplicates, secondary, QC-failed and supplementary records, a placed
unmapped read; 40 reads stacked at one position (to reach a depth cap); reads past the end of c2's sequence; aux
tags of every type (A, c, C, s, S, i, I, f, Z, H, B) and two read groups. Deterministic for a seed.
"""
import random
import sys

CONTIGS = [("c1", 2000, 2000), ("c2", 1500, 1200), ("c3", 300, 300), ("c4", 500, 500)]  # name, header LN, FASTA length
IUPAC = "RYSWKMBDHVN"


def make_ref(path, seed=5):
    rng = random.Random(seed)
    with open(path, "w") as f:
        for name, _, n in CONTIGS:
            s = [rng.choice("ACGT") for _ in range(n)]
            for i in range(100, 160):
                s[i] = s[i].lower()
            for i in rng.sample(range(n), 6):
                s[i] = rng.choice(IUPAC)
            f.write(f">{name}\n")
            seq = "".join(s)
            for i in range(0, n, 60):
                f.write(seq[i:i + 60] + "\n")


def load_ref(path):
    seqs, cur = {}, None
    for line in open(path):
        line = line.strip()
        if line.startswith(">"):
            cur = line[1:].split()[0]
            seqs[cur] = []
        elif cur:
            seqs[cur].append(line)
    return {k: "".join(v).upper() for k, v in seqs.items()}


def build(rng, ref, pos, ops, err=0.03):
    """SEQ for a CIGAR given as [(len, op)], from ref at 0-based pos; mismatches at rate err."""
    seq, p = [], pos
    for n, op in ops:
        if op in "M=X":
            for _ in range(n):
                b = ref[p] if p < len(ref) else "N"
                if b not in "ACGT" or rng.random() < err:
                    b = rng.choice("ACGTN" if rng.random() < 0.1 else "ACGT")
                seq.append(b)
                p += 1
        elif op in "IS":
            seq += [rng.choice("ACGT") for _ in range(n)]
        elif op in "DN":
            p += n
    return "".join(seq)


def quals(rng, n):
    return "".join(chr(33 + (rng.randint(2, 12) if rng.random() < 0.15 else rng.randint(20, 41))) for _ in range(n))


def cig(ops):
    return "".join(f"{n}{op}" for n, op in ops) or "*"


def tags(rng, i, rg):
    t = [f"RG:Z:{rg}" + ("2" if i % 3 == 0 else "")]
    k = i % 6
    if k == 0:
        t += ["XA:A:" + rng.choice("xyz"), f"Xc:i:{rng.randint(-100, 100)}", "XB:B:c,1,-2,3"]
    elif k == 1:
        t += [f"XS:i:{rng.randint(-30000, 30000)}", f"XU:i:{rng.randint(70000, 4000000000)}", "XH:H:1AE301"]
    elif k == 2:
        t += [f"XF:f:{rng.uniform(-1000, 1000):.4f}", "XZ:Z:hello world"]
    elif k == 3:
        t += [f"XF:f:{rng.choice([0.0, 1e-7, 123456789.0, 0.5])}", f"AS:i:{rng.randint(0, 255)}"]
    elif k == 4:
        t += [f"AS:i:{rng.randint(0, 255)}", f"XN:i:{rng.randint(-2147483648, -1)}"]
    return t


def reads(ref_path, rg, seed):
    rng = random.Random(seed)
    ref = load_ref(ref_path)
    out = []
    shapes = [
        [(40, "M")],
        [(20, "M"), (200, "N"), (25, "M")],
        [(15, "M"), (3, "I"), (20, "M")],
        [(15, "M"), (4, "D"), (20, "M")],
        [(15, "M"), (2, "I"), (3, "D"), (20, "M")],
        [(15, "M"), (2, "D"), (1, "D"), (18, "M")],
        [(12, "M"), (1, "P"), (2, "I"), (1, "P"), (20, "M")],
        [(12, "M"), (2, "P"), (16, "M")],
        [(5, "S"), (30, "M"), (7, "S")],
        [(4, "H"), (3, "S"), (28, "M"), (2, "H")],
        [(2, "I"), (30, "M")],
        [(30, "M"), (2, "I")],
        [(3, "S"), (2, "I"), (25, "M"), (1, "D"), (5, "M")],
        [(10, "M"), (30, "N"), (2, "D"), (10, "M"), (5, "I"), (10, "N"), (12, "M")],
        [(10, "=",), (5, "X"), (20, "M")],
    ]
    n = 0

    def emit(qname, flag, ctg, pos, mapq, ops, rnext="*", pnext=0, tlen=0, seq=None, qual=None, extra=()):
        nonlocal n
        n += 1
        if seq is None:
            seq = build(rng, ref[ctg], pos, ops)
        if qual is None:
            qual = quals(rng, len(seq)) if seq != "*" else "*"
        out.append("\t".join([qname, str(flag), ctg, str(pos + 1), str(mapq), cig(ops), rnext, str(pnext), str(tlen),
                              seq, qual] + tags(rng, n, rg) + list(extra)))

    # every shape, both strands, along c1 and c4
    for ctg, ln in (("c1", 2000), ("c4", 500)):
        for i in range(160 if ctg == "c1" else 40):
            ops = shapes[i % len(shapes)]
            span = sum(k for k, op in ops if op in "MDN=X")
            pos = rng.randint(0, ln - span - 1)
            flag = 16 if rng.random() < 0.5 else 0
            mapq = rng.choice([0, 3, 15, 25, 31, 40, 60, 60, 60, 255, 120])
            emit(f"r{rg}{ctg}_{i}", flag, ctg, pos, mapq, ops)
    # pairs: proper and overlapping, orphans (paired, not proper), mate unmapped
    for i in range(60):
        pos = rng.randint(0, 1900)
        mpos = pos + rng.randint(0, 30)
        kind = i % 4
        f1, f2 = (99, 147) if kind < 2 else (97, 145) if kind == 2 else (73, 133)
        tl = mpos + 40 - pos
        if kind == 3:  # mate unmapped, placed with the read
            emit(f"p{rg}{i}", f1, "c1", pos, 60, [(40, "M")], "=", pos + 1, 0)
            emit(f"p{rg}{i}", f2, "c1", pos, 0, [], "=", pos + 1, 0, seq=build(rng, ref["c1"], pos, [(40, "M")]))
            continue
        emit(f"p{rg}{i}", f1, "c1", pos, 60, [(40, "M")], "=", mpos + 1, tl)
        emit(f"p{rg}{i}", f2, "c1", mpos, 60, [(40, "M")], "=", pos + 1, -tl)
    # flags the default filter drops, and records with SEQ or QUAL "*"
    for i, flag in enumerate([1024, 256, 512, 2048, 1024 | 16, 0, 16, 0, 16]):
        pos = 500 + 7 * i
        if i < 5:
            emit(f"f{rg}{i}", flag, "c1", pos, 50, [(40, "M")])
        elif i < 7:
            emit(f"s{rg}{i}", flag, "c1", pos, 50, [(40, "M")], seq="*", qual="*")
        else:
            emit(f"q{rg}{i}", flag, "c1", pos, 50, [(40, "M")], qual="*")
    # a stack at one position for the depth cap, MAPQ 255 and 100
    for i in range(40):
        emit(f"d{rg}{i}", 16 * (i % 2), "c1", 1500, [60, 255, 100, 20][i % 4], [(30, "M"), (1, "I"), (10, "M")] if i % 5 == 0
             else [(40, "M")])
    # c2: reads inside the FASTA's 1200 bases, across its end, and starting past it (header LN 1500)
    for i in range(30):
        pos = rng.choice([rng.randint(0, 1100), rng.randint(1170, 1199), rng.randint(1200, 1450)])
        emit(f"e{rg}{i}", 16 * (i % 2), "c2", pos, 60, [(30, "M"), (2, "D"), (10, "M")] if i % 3 == 0 else [(40, "M")])
    return out


def header(rg):
    h = ["@HD\tVN:1.6\tSO:unsorted"]
    h += [f"@SQ\tSN:{name}\tLN:{ln}" for name, ln, _ in CONTIGS]
    h += [f"@RG\tID:{rg}\tSM:S{rg}", f"@RG\tID:{rg}2\tSM:S{rg}"]
    return h


if __name__ == "__main__":
    if sys.argv[1] == "ref":
        make_ref(sys.argv[2])
    elif sys.argv[1] == "sam":
        rg = sys.argv[3] if len(sys.argv) > 3 else "a"
        seed = int(sys.argv[4]) if len(sys.argv) > 4 else 7
        lines = header(rg) + reads(sys.argv[2], rg, seed)
        sys.stdout.write("\n".join(lines) + "\n")
    else:
        raise SystemExit(__doc__)
