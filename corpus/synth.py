"""Synthetic SAM for the port harness: deterministic (seed), every aux type, odd flags and CIGARs, '*' SEQ/QUAL.

Usage: python3 -I corpus/synth.py N [seed] > out.sam
"""
import random
import sys

n = int(sys.argv[1])
rng = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 42)
out = sys.stdout

contigs = [("chr1", 248956422), ("chr2", 242193529), ("chrX", 156040895), ("chrM", 16569),
           ("chrUn_KI270302v1", 2274), ("HLA-A*01:01:01:01", 3503), ("chrY", 57227415)]
# Reads go into a few windows per contig so the BAM stays small but spans many bins.
windows = []
for name, length in contigs:
    for _ in range(3 if length > 100000 else 1):
        start = rng.randrange(1, max(2, length - 200000))
        windows.append((name, start, min(length, start + 200000)))

out.write("@HD\tVN:1.6\tSO:unsorted\n")
for name, length in contigs:
    out.write(f"@SQ\tSN:{name}\tLN:{length}\n")
out.write("@RG\tID:rg1\tSM:S1\tLB:lib1\tPL:ILLUMINA\n@RG\tID:rg2\tSM:S1\tLB:lib2\tPL:ILLUMINA\n")
out.write("@CO\tsynthetic corpus for hts-conformance\n")

BASES = "ACGT"


def cigar_for(length):
    """A CIGAR whose query length is `length`, from a few shapes."""
    shape = rng.random()
    if shape < 0.70:
        return [(length, "M")]
    if shape < 0.80:
        s = rng.randrange(1, min(30, length - 10))
        return [(s, "S"), (length - s, "M")]
    if shape < 0.88:
        i = rng.randrange(1, 5)
        a = rng.randrange(10, length - i - 10)
        return [(a, "M"), (i, "I"), (length - a - i, "M")]
    if shape < 0.94:
        a = rng.randrange(10, length - 10)
        return [(a, "M"), (rng.randrange(1, 8), "D"), (length - a, "M")]
    if shape < 0.97:
        a = rng.randrange(10, length - 10)
        return [(5, "H"), (a, "="), (1, "X"), (length - a - 1, "="), (7, "H")]
    a = rng.randrange(10, length - 10)
    return [(a, "M"), (rng.randrange(100, 5000), "N"), (length - a, "M")]


def ref_span(cigar):
    return sum(n for n, op in cigar if op in "MDN=X")


def aux(flag, rg):
    tags = [f"RG:Z:{rg}", f"NM:i:{rng.randrange(0, 6)}", f"AS:i:{rng.randrange(-20, 151)}"]
    r = rng.random()
    if r < 0.30:
        tags.append(f"XS:i:{rng.randrange(-300, 70000)}")
    if r < 0.10:
        tags.append(f"XI:i:{rng.choice([-2147483648, 2147483647, 4294967295, -129, 128, 255, 256, -32769, 65535, 65536])}")
    if r < 0.15:
        tags.append(f"XF:f:{rng.choice([0.0, -0.0, 3.14159, 1e-7, 123456.789, 1.5e30, -2.5])}")
    if r < 0.05:
        tags.append("ZA:A:" + rng.choice("xyZ!"))
    if r < 0.05:
        tags.append("ZH:H:" + "".join(rng.choice("0123456789ABCDEF") for _ in range(2 * rng.randrange(1, 9))))
    if r < 0.08:
        sub = rng.choice("cCsSiIf")
        if sub == "f":
            vals = [repr(rng.choice([0.5, -1.25, 3.3333333, 1e-10, 65504.0])) for _ in range(rng.randrange(0, 6))]
        else:
            lo, hi = {"c": (-128, 127), "C": (0, 255), "s": (-32768, 32767), "S": (0, 65535),
                      "i": (-2147483648, 2147483647), "I": (0, 4294967295)}[sub]
            vals = [str(rng.choice([lo, hi, rng.randrange(lo, hi + 1)])) for _ in range(rng.randrange(0, 6))]
        tags.append(f"ZB:B:{sub}" + "".join("," + v for v in vals))
    if r < 0.12:
        tags.append(f"MD:Z:{rng.randrange(1, 100)}A{rng.randrange(0, 50)}")
    if r < 0.03:
        tags.append("ZZ:Z:" + "".join(rng.choice("abc defé") for _ in range(rng.randrange(0, 12))).strip().replace(" ", "_"))
    if flag & 0x800:
        tags.append(f"SA:Z:chr2,{rng.randrange(1, 1000000)},+,50M100S,{rng.randrange(0, 60)},0;")
    return tags


for i in range(n):
    name = f"r{i}" if rng.random() > 0.01 else f"long_{i}_" + "x" * rng.randrange(50, 200)
    length = rng.choice([150, 150, 150, 100, 36, 251]) if rng.random() > 0.05 else rng.randrange(30, 300)
    flag = 0x1 | rng.choice([0x40, 0x80])
    unmapped = rng.random() < 0.05
    mate_unmapped = rng.random() < 0.05
    if unmapped:
        flag |= 0x4
    if mate_unmapped:
        flag |= 0x8
    if rng.random() < 0.5:
        flag |= 0x10
    if rng.random() < 0.5:
        flag |= 0x20
    if rng.random() < 0.02:
        flag |= 0x100
    elif rng.random() < 0.01:
        flag |= 0x800
    if rng.random() < 0.03:
        flag |= 0x400
    if rng.random() < 0.01:
        flag |= 0x200
    if not unmapped and not mate_unmapped and rng.random() < 0.9:
        flag |= 0x2
    if rng.random() < 0.002:
        flag = rng.choice([0, 4, 0x10])  # single-end
    contig, beg, end = rng.choice(windows)
    pos = rng.randrange(beg, end)
    if unmapped and rng.random() < 0.3:
        rname, pos, cig, mapq = "*", 0, "*", 0
    else:
        rname = contig
        cigar = cigar_for(length) if not unmapped else []
        cig = "".join(f"{n}{op}" for n, op in cigar) if cigar else "*"
        mapq = 0 if unmapped else rng.choice([0, 1, 3, 20, 37, 60, 60, 60, 255])
        if cigar:
            pos = min(pos, dict(contigs)[contig] - ref_span(cigar))
            pos = max(1, pos)
    if flag & 0x1 and rng.random() < 0.97:
        if rname != "*" and rng.random() < 0.95:
            rnext, pnext = "=", max(1, pos + rng.randrange(-600, 600))
        else:
            c2, b2, e2 = rng.choice(windows)
            rnext, pnext = c2, rng.randrange(b2, e2)
        tlen = (pnext - pos + length) * rng.choice([1, -1]) if rnext == "=" else 0
    else:
        rnext, pnext, tlen = "*", 0, 0
    if flag & 0x100 and rng.random() < 0.5:
        seq, qual = "*", "*"
    else:
        seq = "".join(rng.choice(BASES) if rng.random() > 0.002 else "N" for _ in range(length))
        qual = "*" if rng.random() < 0.01 else "".join(chr(33 + rng.randrange(2, 42)) for _ in range(length))
    out.write("\t".join([name, str(flag), rname, str(pos), str(mapq), cig, rnext, str(pnext), str(tlen), seq, qual]
                        + aux(flag, rng.choice(["rg1", "rg2"]))) + "\n")
