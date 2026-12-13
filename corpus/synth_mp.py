"""Synthetic data for slice 5 (bcftools mpileup and call): a small reference and paired-end reads from one diploid
sample with planted variants, written as an aligner would (the oracle sorts and indexes them).

Usage:
  python3 -I corpus/synth_mp.py ref OUT.fa [seed]
  python3 -I corpus/synth_mp.py sam REF.fa SEX [seed] > out.sam     SEX: M or F (X and Y as the sex has them)
  python3 -I corpus/synth_mp.py sites REF.fa N [seed] > sites.tsv   CHROM<TAB>POS, half at planted variants (-R/-T)

The reference: chr1 (300 kb), chr2 (120 kb), chrX (80 kb, its first 10 kb pseudo-autosomal and copied to chrY), chrY
(40 kb), chrM (16,569). It has homopolymers and short tandem repeats (where indel calling is hard), blocks of N,
soft-masked (lower-case) stretches, a few IUPAC codes, and a 3 kb segment present twice (its reads get MAPQ 0 or 1).

The sample: SNVs (het, hom, 3% tri-allelic, some adjacent pairs), indels of 1-8 bases put at their leftmost position
in a repeat (as aligners report them), haploid X outside the PAR and Y for M, no Y for F, chrM haploid with two
heteroplasmic sites. Reads: two read groups, 2x151 with NovaSeq-binned qualities and 2x101 with HiSeq-like ones;
errors follow the qualities; inserts N(350, 70) so mates often overlap, and a few shorter than a read (adapter,
soft-clipped); 30x on autosomes and X/Y as ploidy has it, 600x on chrM, a 2 kb stretch of chr2 at 3x and 1 kb at 0x.
About 3% duplicate pairs (flagged), 0.5% QC-failed, 0.5% with the mate unmapped, secondary and supplementary records,
5% of reads with MAPQ 3-30. Deterministic for a seed.
"""
import random
import re
import sys

CONTIGS = [("chr1", 300_000), ("chr2", 120_000), ("chrX", 80_000), ("chrY", 40_000), ("chrM", 16_569)]
PAR = 10_000  # chrX:1-10000, copied to chrY:1-10000
DUP_FROM, DUP_TO, DUP_LEN = ("chr1", 200_000), ("chr2", 50_000), 3_000
LOW = ("chr2", 80_000, 82_000)    # 3x
NONE = ("chr2", 90_000, 91_000)   # no reads
LINE = 60
COMP = str.maketrans("ACGTNacgtn", "TGCANtgcan")


def make_ref(path, seed):
    rng = random.Random(seed)
    seqs = {}
    for name, n in CONTIGS:
        s = []
        while len(s) < n:
            r = rng.random()
            if r < 0.0005:
                s += [rng.choice("ACGT")] * rng.randint(8, 20)  # homopolymer
            elif r < 0.0008:
                unit = "".join(rng.choice("ACGT") for _ in range(rng.randint(2, 4)))
                s += list(unit * rng.randint(5, 15))  # STR
            else:
                s.append(rng.choice("ACGT"))
        seqs[name] = s[:n]
    # N blocks, soft-masked stretches, IUPAC codes
    for name, at, ln in (("chr1", 150_000, 500), ("chr2", 30_000, 100)):
        seqs[name][at:at + ln] = ["N"] * ln
    for name, at in (("chr1", 60_000), ("chr2", 100_000), ("chrX", 40_000)):
        seqs[name][at:at + 1000] = [c.lower() for c in seqs[name][at:at + 1000]]
    for at in (5_000, 15_000, 25_000, 110_000):
        seqs["chr2"][at] = rng.choice("RYKMSW")
    # a segment present twice, and the PAR copied to Y
    (fa, fo), (ta, to) = DUP_FROM, DUP_TO
    seqs[ta][to:to + DUP_LEN] = seqs[fa][fo:fo + DUP_LEN]
    seqs["chrY"][:PAR] = seqs["chrX"][:PAR]
    with open(path, "w") as f:
        for name, _ in CONTIGS:
            f.write(f">{name}\n")
            s = "".join(seqs[name])
            for i in range(0, len(s), LINE):
                f.write(s[i:i + LINE] + "\n")


def read_ref(path):
    seqs, name, buf = {}, None, []
    for line in open(path):
        line = line.rstrip("\n")
        if line.startswith(">"):
            if name:
                seqs[name] = "".join(buf)
            name, buf = line[1:].split()[0], []
        else:
            buf.append(line)
    if name:
        seqs[name] = "".join(buf)
    return seqs


def left_normalize_del(ref, p, k):
    """Deletion of ref[p:p+k] (0-based): move left while the base before equals the last deleted one."""
    while p > 0 and ref[p - 1].upper() == ref[p + k - 1].upper():
        p -= 1
    return p


def left_normalize_ins(ref, p, ins):
    """Insertion of `ins` before ref[p]: move left while the base before equals the inserted sequence's last base."""
    while p > 0 and ref[p - 1].upper() == ins[-1]:
        ins = ins[-1] + ins[:-1]
        p -= 1
    return p, ins


def plant(ref, rng, rate_snv, rate_indel, lo=0, hi=None):
    """Variants on one haplotype pair: a list of (pos0, ref_len, alt, haplotypes) with haplotypes a subset of {0, 1}."""
    hi = len(ref) if hi is None else hi
    out = []
    p = lo + 50
    while p < hi - 50:
        r = rng.random()
        b = ref[p].upper()
        if b not in "ACGT":
            p += 1
            continue
        if r < rate_snv:
            hap = rng.choice(((0,), (1,), (0,), (1,), (0, 1), (0, 1)))
            alts = [x for x in "ACGT" if x != b]
            a = rng.choice(alts)
            if len(hap) == 1 and rng.random() < 0.03:  # tri-allelic: the other haplotype has another base
                out.append((p, 1, a, hap))
                out.append((p, 1, rng.choice([x for x in alts if x != a]), (1 - hap[0],)))
            elif rng.random() < 0.02 and ref[p + 1].upper() in "ACGT":  # two adjacent SNVs on one haplotype
                out.append((p, 2, a + rng.choice([x for x in "ACGT" if x != ref[p + 1].upper()]), hap))
                p += 1
            else:
                out.append((p, 1, a, hap))
            p += 3
        elif r < rate_snv + rate_indel:
            hap = rng.choice(((0,), (1,), (0, 1)))
            k = rng.randint(1, 8)
            if rng.random() < 0.5:
                if all(c.upper() in "ACGT" for c in ref[p:p + k + 1]):
                    q = left_normalize_del(ref, p, k)
                    if q > lo + 20 and not out or (out and q > out[-1][0] + out[-1][1] + 2):
                        out.append((q, k, "", hap))
            else:
                ins = "".join(rng.choice("ACGT") for _ in range(k))
                q, ins = left_normalize_ins(ref, p, ins)
                if q > lo + 20 and (not out or q > out[-1][0] + out[-1][1] + 2):
                    out.append((q, 0, ins, hap))
            p += k + 10
        else:
            p += 1
    return sorted(out)


def haplotype(ref, variants, h):
    """The sequence of haplotype h and, for each of its bases, the 0-based reference position (-1 for inserted bases)."""
    seq, pos = [], []
    i = 0
    for p, k, alt, hap in variants:
        if h not in hap or p < i:
            continue
        seq.extend(ref[i:p])
        pos.extend(range(i, p))
        if k == 0:  # insertion before ref[p]
            seq.extend(alt)
            pos.extend([-1] * len(alt))
            i = p
        elif alt == "":  # deletion of ref[p:p+k]
            i = p + k
        else:  # substitution of k bases
            seq.extend(alt)
            pos.extend(range(p, p + k))
            i = p + k
    seq.extend(ref[i:])
    pos.extend(range(i, len(ref)))
    return "".join(seq), pos


def cigar_of(pos, ref):
    """CIGAR for haplotype bases with these reference positions: inserted bases at the ends are soft-clipped."""
    ops = []

    def add(op, n):
        if ops and ops[-1][0] == op:
            ops[-1][1] += n
        else:
            ops.append([op, n])
    first = next((j for j, x in enumerate(pos) if x >= 0), None)
    if first is None:
        return None, None, 0
    last = max(j for j, x in enumerate(pos) if x >= 0)
    if first:
        add("S", first)
    prev = None
    for j in range(first, last + 1):
        x = pos[j]
        if x < 0:
            add("I", 1)
            continue
        if prev is not None and x > prev + 1:
            add("D", x - prev - 1)
        add("M", 1)
        prev = x
    if last < len(pos) - 1:
        add("S", len(pos) - 1 - last)
    return "".join(f"{n}{op}" for op, n in ops), pos[first], first


def nm_of(seq, pos, ref):
    nm = 0
    prev = None
    for b, x in zip(seq, pos):
        if x < 0:
            nm += 1
            continue
        if prev is not None and x > prev + 1:
            nm += x - prev - 1
        if b != ref[x].upper():
            nm += 1
        prev = x
    return nm


def quals_novaseq(rng, n):
    out = []
    for i in range(n):
        r = rng.random() + (0.04 if i > n - 15 else 0)
        out.append(37 if r < 0.90 else 25 if r < 0.96 else 11 if r < 0.99 else 2)
    return out


def quals_hiseq(rng, n):
    return [max(2, min(41, int(round(rng.gauss(37 - 0.07 * i, 3.5))))) for i in range(n)]


def mutate(rng, seq, q):
    s = list(seq)
    for i, qq in enumerate(q):
        if s[i] not in "ACGTN":  # an IUPAC code in the reference: the sample has one of its bases
            s[i] = rng.choice("ACGT")
        if rng.random() < 10 ** (-qq / 10):
            s[i] = rng.choice([x for x in "ACGT" if x != s[i]])
    return "".join(s)


def sam(ref_path, sex, seed):
    rng = random.Random(f"{seed}:{sex}")
    ref = read_ref(ref_path)
    out = sys.stdout
    out.write("@HD\tVN:1.6\tSO:unsorted\n")
    for name, _ in CONTIGS:
        out.write(f"@SQ\tSN:{name}\tLN:{len(ref[name])}\n")
    sm = f"SYN{sex}"
    out.write(f"@RG\tID:rgA\tSM:{sm}\tLB:libA\tPL:ILLUMINA\n@RG\tID:rgB\tSM:{sm}\tLB:libB\tPL:ILLUMINA\n")
    out.write("@PG\tID:bwa\tPN:bwa\tVN:0.7.17\tCL:bwa mem ref.fa r1.fq r2.fq\n")
    # haplotype pairs per contig, with depth multipliers: (contig, hap index, depth, lo, hi)
    plans = []
    for name, n in CONTIGS:
        r = ref[name]
        if name == "chrM":
            v = plant(r, rng, 1 / 600, 0, 0, n)
            v = [(p, k, a, (0, 1)) for p, k, a, _ in v]  # homoplasmic
            for p in (3000, 9000):  # heteroplasmic: one haplotype at 20% of the depth
                b = r[p].upper()
                v.append((p, 1, [x for x in "ACGT" if x != b][0], (1,)))
            v.sort()
            plans.append((name, v, ((0, 480), (1, 120)), 0, n))
            continue
        if name == "chrY":
            if sex == "F":
                continue
            v = plant(r, rng, 1 / 1500, 1 / 9000, 0, n)
            v = [(p, k, a, (0,)) for p, k, a, _ in v]
            plans.append((name, v, ((0, 15),), PAR, n))  # Y outside the PAR (PAR reads come from X)
            continue
        v = plant(r, rng, 1 / 800, 1 / 5000, 0, n)
        if name == "chrX" and sex == "M":
            plans.append((name, v, ((0, 15), (1, 15)), 0, PAR))
            hv = [(p, k, a, (0,)) for p, k, a, h in v if p >= PAR and 0 in h]
            plans.append((name, hv, ((0, 15),), PAR, n))
            continue
        plans.append((name, v, ((0, 15), (1, 15)), 0, n))
    recs = []
    serial = [0]

    def qname():
        serial[0] += 1
        return f"SYN:{serial[0] // 1000 + 1}:{1101 + serial[0] % 7}:{rng.randrange(1000, 30000)}:{serial[0]}"
    for name, v, haps, lo, hi in plans:
        r = ref[name]
        for h, depth in haps:
            seq, pos = haplotype(r, v, h)
            # haplotype index range covering reference [lo, hi)
            idx = [j for j, x in enumerate(pos) if x >= 0]
            a = next(j for j in idx if pos[j] >= lo)
            b = max(j for j in idx if pos[j] < hi) + 1
            span = b - a
            for rg, rl in (("rgA", 151), ("rgB", 101)):
                npairs = int(span * depth / 2 / (2 * rl))
                for _ in range(npairs):
                    frag = max(60, int(rng.gauss(350, 70)))
                    if frag >= span - 2:
                        continue
                    s0 = a + rng.randrange(0, span - frag)
                    rp = pos[s0] if pos[s0] >= 0 else pos[s0 + 1]
                    if name == LOW[0] and LOW[1] <= rp < LOW[2] and rng.random() > 0.1:
                        continue
                    if name == NONE[0] and NONE[1] - frag <= rp < NONE[2]:
                        continue
                    recs.extend(pair(rng, qname(), name, r, seq, pos, s0, frag, rl, rg))
    # supplementary and secondary records for some reads already made
    extra = []
    for rec in rng.sample(recs, len(recs) // 200):
        f = rec.split("\t")
        if int(f[1]) & 0x900 or f[2] == "*":
            continue
        g = list(f)
        if rng.random() < 0.5:
            g[1] = str(int(f[1]) | 0x100)
            g[4] = "0"
            g[9], g[10] = "*", "*"
        else:
            g[1] = str(int(f[1]) | 0x800)
            g[5] = f"{len(f[9]) // 2}H{len(f[9]) - len(f[9]) // 2}M"
            g[9], g[10] = f[9][len(f[9]) // 2:], f[10][len(f[9]) // 2:]
        g[3] = str(min(len(ref[f[2]]) - 300, max(1, int(f[3]) + rng.randrange(-5000, 5000))))
        g[11:] = [x for x in g[11:] if not x.startswith("NM:")]
        extra.append("\t".join(g))
    for line in recs + extra:
        out.write(line + "\n")


def pair(rng, qn, contig, ref, hseq, hpos, s0, frag, rl, rg):
    """One template from haplotype bases [s0, s0+frag): R1/R2 as an FR pair (which mate is forward is random)."""
    fseq, fpos = hseq[s0:s0 + frag], hpos[s0:s0 + frag]
    adapter = "AGATCGGAAGAGCACACGTCTGAACTCCAGTCAC" * 5
    if frag >= rl:
        fw = (fseq[:rl], fpos[:rl])
        rv = (fseq[frag - rl:], fpos[frag - rl:])
    else:  # read-through: the rest of each read is adapter, soft-clipped
        fw = (fseq + adapter[:rl - frag], fpos + [-1] * (rl - frag))
        rv = (adapter[:rl - frag].translate(COMP)[::-1] + fseq, [-1] * (rl - frag) + fpos)
    qual_f = quals_novaseq if rg == "rgA" else quals_hiseq
    dup = rng.random() < 0.03
    qc = rng.random() < 0.005
    unm = rng.random() < 0.005
    mq_low = rng.random() < 0.05
    dfrom, dto = DUP_FROM, DUP_TO
    in_dup = any(contig == c and any(c0 - frag <= (x if x >= 0 else 0) < c0 + DUP_LEN for x in fpos[:1])
                 for c, c0 in (dfrom, dto))
    first_fw = rng.random() < 0.5
    mates = []
    for which, (s, p) in enumerate((fw, rv)):
        cig, pos0, _ = cigar_of(p, ref)
        q = qual_f(rng, len(s))
        if which == 1:
            q = q[::-1]  # reverse-strand reads are stored reversed: low qualities at the start
        s = mutate(rng, s.upper(), q)
        mates.append(dict(seq=s, cig=cig, pos=pos0 + 1, q=q, rev=which == 1, nm=nm_of(s, p, ref) if cig else 0))
    if mates[0]["cig"] is None or mates[1]["cig"] is None:
        return []
    mapq = 0 if in_dup and rng.random() < 0.7 else 1 if in_dup else rng.randint(3, 30) if mq_low else 60
    tl = mates[1]["pos"] + sum(int(x) for x in re.findall(r"(\d+)[MD]", mates[1]["cig"])) - mates[0]["pos"]
    order = (0, 1) if first_fw else (1, 0)
    lines = []
    out_copies = [qn] + ([qn + "d"] if dup else [])
    for copy, name in enumerate(out_copies):
        for k, i in enumerate(order):
            m, o = mates[i], mates[1 - i]
            flag = 0x1 | 0x2 | (0x40 if k == 0 else 0x80)
            flag |= 0x10 if m["rev"] else 0
            flag |= 0x20 if o["rev"] else 0
            if copy == 1:
                flag |= 0x400
            if qc:
                flag |= 0x200
            mq = mapq
            cig, pos, nm = m["cig"], m["pos"], m["nm"]
            mpos = o["pos"]
            if unm and i == 1:  # this mate unmapped, placed at its mate
                flag = (flag | 0x4) & ~0x2 & ~0x10
                cig, pos, mq = "*", o["pos"], 0
            if unm and i == 0:
                flag = (flag | 0x8) & ~0x2 & ~0x20
                mpos = m["pos"]
            tlen = 0 if unm else (tl if not m["rev"] else -tl)
            seq = m["seq"] if not m["rev"] else m["seq"]
            qs = "".join(chr(33 + x) for x in m["q"])
            tags = f"RG:Z:{rg}" + (f"\tNM:i:{nm}" if cig != "*" else "")
            lines.append(f"{name}\t{flag}\t{contig}\t{pos}\t{mq}\t{cig}\t=\t{mpos}\t{tlen}\t{seq}\t{qs}\t{tags}")
    return lines


def sites(ref_path, n, seed):
    rng = random.Random(seed)
    ref = read_ref(ref_path)
    vrng = random.Random(f"{seed}:M")
    picked = set()
    for name, ln in CONTIGS:
        for p, k, a, h in plant(ref[name], vrng, 1 / 800, 1 / 5000, 0, ln):
            if rng.random() < 0.5:
                picked.add((name, p + 1))
    picked = set(sorted(picked)[: n // 2])
    names = [c for c, _ in CONTIGS]
    while len(picked) < n:
        c = rng.choices(names, [ln for _, ln in CONTIGS])[0]
        picked.add((c, rng.randrange(1, len(ref[c]) + 1)))
    order = {c: i for i, c in enumerate(names)}
    for c, p in sorted(picked, key=lambda x: (order[x[0]], x[1])):
        sys.stdout.write(f"{c}\t{p}\n")


def main():
    mode = sys.argv[1]
    if mode == "ref":
        make_ref(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 11)
    elif mode == "sam":
        sam(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 12)
    elif mode == "sites":
        sites(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 13)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
