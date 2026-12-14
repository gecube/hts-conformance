"""Synthetic genome and reads for slice 7 (minibwa index and map). Deterministic for a seed.

The genome is small (about 2.5 Mb) but has what makes short-read mapping hard: interspersed repeat families at several
divergences (Alu-like, L1-like), an alpha-satellite-like array, STRs, a segmental duplication, an X-transposed block
on Y, GC-rich and AT-rich stretches, N gaps, IUPAC codes, soft-masked (lowercase) repeats, and contigs shorter than a
read. The reads come from a diploid male sample made from it (SNVs, indels, a deletion, an inversion, a novel
insertion, a translocation), with Illumina-like errors and binned qualities, adapter read-through, N bases,
duplicates, unmappable contamination and chrM at high copy.

Usage:
  python3 -I corpus/synth_mb.py ref SEED > ref.fa
  python3 -I corpus/synth_mb.py reads REF.fa KIND N SEED PREFIX
     KIND pe150, pe100, pe250, trim (adapter- and quality-trimmed 150s): PREFIX_1.fq, PREFIX_2.fq (N pairs)
          il    the pe150 pairs interleaved in one file, R1 then R2 under one name: PREFIX.fq
          slash pe150 pairs with /1 and /2 name suffixes, no comments, interleaved: PREFIX.fq
          fa    pe150 pairs as FASTA (no qualities): PREFIX_1.fa, PREFIX_2.fa
          se    single-end 150s: PREFIX.fq
          long  accurate long reads, 1-15 kb: PREFIX.fq
  python3 -I corpus/synth_mb.py bad DIR      malformed read files (truncated, length mismatch, empty, no header)
  python3 -I corpus/synth_mb.py edgeref DIR  small references an indexer can trip on (edge_*.fa)
"""
import random
import sys

COMP = str.maketrans("ACGTNacgtnRYSWKMBDHVryswkmbdhv", "TGCANtgcanYRSWMKVHDByrswmkvhdb")
ADAPTER = "AGATCGGAAGAGCACACGTCTGAACTCCAGTCACGGCTACGATCTCGTATGCCGTCTTCTGCTTG"
ADAPTER2 = "AGATCGGAAGAGCGTCGTGTAGGGAAAGAGTGTAGATCTCGGTGGTCGCCGTATCATT"
IUPAC = "RYSWKMBDHV"


def rc(s):
    return s.translate(COMP)[::-1]


def rand_seq(rnd, n, gc=0.41):
    at = (1 - gc) / 2
    g = gc / 2
    return "".join(rnd.choices("ACGT", weights=(at, g, g, at), k=n))


def mutate(rnd, s, rate, indel=0.0):
    """Substitutions at `rate`, small indels at `indel` per base."""
    out = []
    i = 0
    n = len(s)
    while i < n:
        r = rnd.random()
        if r < rate:
            c = s[i]
            out.append(rnd.choice([b for b in "ACGT" if b != c.upper()]))
            i += 1
        elif r < rate + indel / 2:
            out.append(rand_seq(rnd, rnd.randint(1, 4)))
        elif r < rate + indel:
            i += rnd.randint(1, 4)
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def reference(seed):
    rnd = random.Random(seed)
    alu = rand_seq(rnd, 300, 0.55)
    l1 = rand_seq(rnd, 6000, 0.40)
    alpha = rand_seq(rnd, 171, 0.38)

    def build(n, gc):
        parts = []
        left = n
        while left > 0:
            k = min(left, rnd.randint(2000, 30000))
            r = rnd.random()
            if r < 0.30 and k > 400:
                # an Alu-like copy, 3-20% diverged, either strand, soft-masked half the time
                a = mutate(rnd, alu, rnd.uniform(0.03, 0.20), 0.005)
                a = a if rnd.random() < 0.5 else rc(a)
                a = a.lower() if rnd.random() < 0.5 else a
                parts.append(rand_seq(rnd, k - len(a), gc) + a)
            elif r < 0.36 and k > 3000:
                # an L1-like copy, often 5'-truncated
                start = rnd.choice([0, rnd.randint(0, 5500)])
                a = mutate(rnd, l1[start:], rnd.uniform(0.02, 0.10), 0.003)
                a = a if rnd.random() < 0.5 else rc(a)
                parts.append(a.lower() if rnd.random() < 0.3 else a)
            elif r < 0.50:
                # an STR: 1-6 bp unit, 8-60 copies, with a few broken copies
                u = rand_seq(rnd, rnd.randint(1, 6))
                rep = "".join(mutate(rnd, u, 0.02) for _ in range(rnd.randint(8, 60)))
                parts.append(rand_seq(rnd, k, gc) + rep)
            elif r < 0.55:
                parts.append(rand_seq(rnd, k, rnd.choice([0.25, 0.65])))  # AT- or GC-rich
            elif r < 0.56:
                parts.append("A" * rnd.randint(20, 60) + rand_seq(rnd, k, gc))  # poly-A
            else:
                parts.append(rand_seq(rnd, k, gc))
            left -= k
        return list("".join(parts)[:n])

    chrom = {}
    chrom["chr1"] = build(1_200_000, 0.41)
    chrom["chr2"] = build(800_000, 0.40)
    chrom["chrX"] = build(300_000, 0.39)
    chrom["chrY"] = build(120_000, 0.39)
    # an alpha-satellite-like array (about 34 kb of 2-4% diverged 171-mers) in chr1
    arr = "".join(mutate(rnd, alpha, rnd.uniform(0.02, 0.04)) for _ in range(200))
    chrom["chr1"][600_000:600_000 + len(arr)] = list(arr)
    # a 25 kb segmental duplication, chr1 to chr2, 0.5% diverged
    seg = "".join(chrom["chr1"][100_000:125_000])
    chrom["chr2"][400_000:425_000] = list(mutate(rnd, seg, 0.005, 0.0005))
    # an X-transposed block: 30 kb of chrX on chrY, 1% diverged
    xt = "".join(chrom["chrX"][150_000:180_000])
    chrom["chrY"][40_000:70_000] = list(mutate(rnd, xt, 0.01, 0.001))
    # gaps: 10 kb of N in chr1, 50 N in chr2, N at chrX's start
    chrom["chr1"][900_000:910_000] = ["N"] * 10_000
    chrom["chr2"][700_000:700_050] = ["N"] * 50
    chrom["chrX"][0:500] = ["N"] * 500
    # IUPAC codes now and then
    for name in ("chr1", "chr2", "chrX"):
        for _ in range(len(chrom[name]) // 50_000):
            chrom[name][rnd.randrange(len(chrom[name]))] = rnd.choice(IUPAC)
    chrom["chrM"] = list(rand_seq(rnd, 16_569, 0.44))
    chrom["chrUn_small"] = list(rand_seq(rnd, 2_000))
    chrom["chrTiny"] = list(rand_seq(rnd, 120))
    gap = list(rand_seq(rnd, 20_000))
    for s in range(0, 20_000, 4_000):
        gap[s:s + 300] = ["N"] * 300
    chrom["chrGappy"] = gap
    out = sys.stdout
    comments = {"chr1": " synthetic chromosome 1", "chrM": " mitochondrion"}
    for name, seq in chrom.items():
        s = "".join(seq)
        out.write(f">{name}{comments.get(name, '')}\n")
        for i in range(0, len(s), 60):
            out.write(s[i:i + 60] + "\n")


def read_fasta(path):
    seqs = {}
    name = None
    buf = []
    with open(path) as f:
        for line in f:
            if line.startswith(">"):
                if name:
                    seqs[name] = "".join(buf)
                name = line[1:].split()[0]
                buf = []
            else:
                buf.append(line.strip())
    if name:
        seqs[name] = "".join(buf)
    return seqs


def resolve(s, rnd):
    return "".join(c if c in "ACGT" else ("N" if c == "N" else rnd.choice("ACGT")) for c in s.upper())


def sample(ref, rnd):
    """A diploid male: two haplotypes of each autosome, one X, one Y, chrM; with SNVs, indels and SVs."""
    hap = []
    for name in ("chr1", "chr2"):
        base = resolve(ref[name], rnd)
        for h in range(2):
            hap.append((name, mutate(rnd, base, 0.001, 0.0002), 1))
    x = resolve(ref["chrX"], rnd)
    y = resolve(ref["chrY"], rnd)
    m = resolve(ref["chrM"], rnd)
    small = resolve(ref["chrUn_small"], rnd)
    # SVs, from the far end of each haplotype so earlier positions stay put: deletions (50 bp to 5 kb), inversions
    # (300 bp to 5 kb), novel insertions (50 to 800 bp), tandem duplications (200 bp to 3 kb), and pieces of chrX
    # (2 to 20 kb, either strand) translocated into the autosomes.
    for k in range(4):
        name, s, c = hap[k]
        h = list(s)
        for at in sorted(rnd.sample(range(10_000, len(h) - 30_000, 997), 12), reverse=True):
            kind = rnd.choice(["del", "inv", "ins", "dup", "tra"])
            if kind == "del":
                del h[at:at + rnd.randint(50, 5000)]
            elif kind == "inv":
                e = at + rnd.randint(300, 5000)
                h[at:e] = list(rc("".join(h[at:e])))
            elif kind == "ins":
                h[at:at] = list(rand_seq(rnd, rnd.randint(50, 800)))
            elif kind == "dup":
                e = at + rnd.randint(200, 3000)
                h[e:e] = h[at:e]
            else:
                xs = rnd.randrange(1000, len(x) - 25_000)
                piece = x[xs:xs + rnd.randint(2000, 20_000)]
                h[at:at] = list(piece if rnd.random() < 0.5 else rc(piece))
        hap[k] = (name, "".join(h), c)
    hap.append(("chrX", mutate(rnd, x, 0.0008, 0.0001), 1))
    hap.append(("chrY", mutate(rnd, y, 0.0008, 0.0001), 1))
    hap.append(("chrM", mutate(rnd, m, 0.002), 20))  # high copy
    hap.append(("chrUn_small", small, 1))
    return hap


QBINS = [("F", 0.0005), (":", 0.004), (",", 0.06), ("#", 0.4)]


def sequence_read(rnd, frag, length, adapter):
    """One read off a fragment: errors rising along the read, binned qualities, read-through into the adapter."""
    s = frag[:length]
    if len(s) < length:
        s += adapter[:length - len(s)]
        if len(s) < length:
            s += rand_seq(rnd, length - len(s))
    seq = []
    qual = []
    tail = rnd.random() < 0.05  # a read whose end goes bad
    for i, c in enumerate(s):
        p = i / max(1, length - 1)
        if tail and p > 0.8:
            b = rnd.choices(QBINS, weights=(1, 2, 4, 3))[0]
        else:
            b = rnd.choices(QBINS, weights=(90 - 30 * p, 8 + 20 * p, 2 + 8 * p, 0.2 + 2 * p))[0]
        q, err = b
        if c == "N" or (q == "#" and rnd.random() < 0.3):
            seq.append("N")
            qual.append("#")
            continue
        if rnd.random() < err:
            c = rnd.choice([x for x in "ACGT" if x != c])
        seq.append(c)
        qual.append(q)
    return "".join(seq), "".join(qual)


def pairs(ref, kind, n, seed):
    rnd = random.Random(seed)
    hap = sample(ref, rnd)
    weights = [len(s) * c for _, s, c in hap]
    length = {"pe100": 100, "pe250": 250}.get(kind, 150)
    mean, sd = {"pe100": (300, 50), "pe250": (550, 100)}.get(kind, (380, 80))
    tile = 1101
    out = []
    i = 0
    while len(out) < n:
        i += 1
        if i % 2000 == 0:
            tile += 1
        x, y = rnd.randint(1000, 30000), rnd.randint(1000, 30000)
        name = f"SIM:7:HXX3:1:{tile}:{x}:{y}"
        r = rnd.random()
        if r < 0.02:
            # unmappable contamination
            frag = rand_seq(rnd, max(60, int(rnd.gauss(mean, sd))), 0.5)
        else:
            _, s, _ = rnd.choices(hap, weights=weights)[0]
            flen = max(40, min(1200, int(rnd.gauss(mean, sd))))
            if rnd.random() < 0.03:
                flen = rnd.randint(30, length)  # short insert: read-through into the adapter
            if len(s) <= flen:
                continue
            st = rnd.randrange(len(s) - flen)
            frag = s[st:st + flen]
            if rnd.random() < 0.5:
                frag = rc(frag)
            if "N" * 20 in frag:
                continue
        r1 = sequence_read(rnd, frag, length, ADAPTER)
        r2 = sequence_read(rnd, rc(frag), length, ADAPTER2)
        if kind == "trim":
            r1, r2 = trim(rnd, r1, frag, length), trim(rnd, r2, frag, length)
        out.append((name, r1, r2))
        if rnd.random() < 0.01:  # a PCR duplicate with its own errors
            y += rnd.randint(1, 50)
            out.append((f"SIM:7:HXX3:1:{tile}:{x}:{y}", sequence_read(rnd, frag, length, ADAPTER),
                        sequence_read(rnd, rc(frag), length, ADAPTER2)))
    return out[:n]


def trim(rnd, r, frag, length):
    s, q = r
    keep = min(len(s), len(frag)) if len(frag) < length else len(s)
    if rnd.random() < 0.2:
        keep = min(keep, rnd.randint(30, length))
    return s[:keep], q[:keep]


def fq(f, name, comment, r):
    f.write(f"@{name}{comment}\n{r[0]}\n+\n{r[1]}\n")


def reads(ref_path, kind, n, seed, prefix):
    ref = read_fasta(ref_path)
    if kind == "long":
        rnd = random.Random(seed)
        hap = sample(ref, rnd)
        weights = [len(s) * c for _, s, c in hap]
        with open(prefix + ".fq", "w") as f:
            k = 0
            while k < n:
                _, s, _ = rnd.choices(hap, weights=weights)[0]
                ln = rnd.randint(1000, 15000)
                if len(s) <= ln:
                    continue
                st = rnd.randrange(len(s) - ln)
                frag = s[st:st + ln]
                if "N" * 20 in frag:
                    continue
                if rnd.random() < 0.5:
                    frag = rc(frag)
                seq = mutate(rnd, frag, 0.001, 0.001)
                f.write(f"@m64011_210101_000000/{k + 1}/ccs\n{seq}\n+\n{''.join(rnd.choices('~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~5', k=len(seq)))}\n")
                k += 1
        return
    ps = pairs(ref, "pe150" if kind in ("il", "slash", "fa", "se") else kind, n, seed)
    if kind in ("pe150", "pe100", "pe250", "trim"):
        with open(prefix + "_1.fq", "w") as a, open(prefix + "_2.fq", "w") as b:
            for name, r1, r2 in ps:
                fq(a, name, " 1:N:0:ACGTACGT+TTGACCAA", r1)
                fq(b, name, " 2:N:0:ACGTACGT+TTGACCAA", r2)
    elif kind == "il":
        with open(prefix + ".fq", "w") as f:
            for name, r1, r2 in ps:
                fq(f, name, " 1:N:0:ACGTACGT", r1)
                fq(f, name, " 2:N:0:ACGTACGT", r2)
    elif kind == "slash":
        with open(prefix + ".fq", "w") as f:
            for name, r1, r2 in ps:
                fq(f, name + "/1", "", r1)
                fq(f, name + "/2", "", r2)
    elif kind == "fa":
        with open(prefix + "_1.fa", "w") as a, open(prefix + "_2.fa", "w") as b:
            for name, r1, r2 in ps:
                a.write(f">{name}\n{r1[0]}\n")
                b.write(f">{name}\n{r2[0]}\n")
    elif kind == "se":
        with open(prefix + ".fq", "w") as f:
            for name, r1, _ in ps:
                fq(f, name, "", r1)
    else:
        sys.exit(f"unknown kind {kind}")


def bad(d):
    good = "@r1\nACGTACGTACGTACGTACGTACGTACGTACGTACGTACGT\n+\nFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF\n"
    files = {
        "empty.fq": "",
        "truncated.fq": good + "@r2\nACGTACGTAC\n+\n",
        "qual_short.fq": good + "@r3\nACGTACGTACGTACGTACGT\n+\nFFFFF\n",
        "no_header.fq": "ACGTACGT\n+\nFFFFFFFF\n",
        "blank_lines.fq": good + "\n\n" + good.replace("r1", "r4"),
        "crlf.fq": good.replace("\n", "\r\n"),
        "lower_iupac.fq": "@r5\nacgtnRYKMacgtacgtacgtacgtacgtacgtacgtac\n+\nFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF\n",
        "long_name.fq": "@" + "n" * 300 + "\n" + good.split("\n", 1)[1],
        "zero_length.fq": "@r6\n\n+\n\n" + good,
    }
    for name, text in files.items():
        with open(f"{d}/{name}", "w") as f:
            f.write(text)


def edgeref(d):
    """Small references with what an indexer can trip on."""
    rnd = random.Random(5)
    lines = lambda s, w=60: "".join(s[i:i + w] + "\n" for i in range(0, len(s), w))
    files = {
        # one base; all N; IUPAC only; lowercase; one unwrapped line; a header with a tab and spaces; ragged lines
        "edge_basic.fa": ">one\nA\n>allN\n" + lines("N" * 150) + ">iupac\n" + lines("".join(rnd.choices(IUPAC + "N", k=200)))
        + ">lower\n" + lines(rand_seq(rnd, 1000).lower()) + ">oneline\n" + rand_seq(rnd, 5000) + "\n"
        + ">withcomment\tsome text  here\n" + lines(rand_seq(rnd, 700), 70) + ">ragged\n"
        + "".join(rand_seq(rnd, rnd.randint(1, 80)) + "\n" for _ in range(40)),
        "edge_empty_contig.fa": ">a\n" + lines(rand_seq(rnd, 500)) + ">empty\n>b\n" + lines(rand_seq(rnd, 500)),
        "edge_dupname.fa": ">a\n" + lines(rand_seq(rnd, 300)) + ">a\n" + lines(rand_seq(rnd, 300)),
        "edge_crlf.fa": (">c1\n" + lines(rand_seq(rnd, 400)) + ">c2\n" + lines(rand_seq(rnd, 400))).replace("\n", "\r\n"),
        "edge_noheader.fa": lines(rand_seq(rnd, 300)),
        "edge_empty.fa": "",
        "edge_many.fa": "".join(f">ctg{i}\n" + lines(rand_seq(rnd, rnd.randint(30, 400))) for i in range(3000)),
    }
    for name, text in files.items():
        with open(f"{d}/{name}", "w", newline="") as f:
            f.write(text)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "ref":
        reference(int(a[1]))
    elif a[0] == "edgeref":
        edgeref(a[1])
    elif a[0] == "reads":
        reads(a[1], a[2], int(a[3]), int(a[4]), a[5])
    elif a[0] == "bad":
        bad(a[1])
    else:
        sys.exit(__doc__)
