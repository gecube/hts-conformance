#!/usr/bin/env python3
"""Inputs for `bcftools consensus` (corpus/gen.sh consensus), into DIR. GenACGT's mitochondrion step
(Haplogroups.findMT): `samtools faidx REF chrM > ref.fa`, a sites-only majority-allele VCF of mpileup's alleles (no two
records overlap), `bcftools consensus -f ref.fa [-m thin.bed] -o chrM.fa chrM.vcf.gz`.

  mt.fa          chrM, 16,569 random bases at 60 a line as samtools faidx writes them, with a soft-masked (lowercase)
                 stretch and a run of N
  mt.vcf         GenACGT's kind of VCF on it: sites only, SNPs, mpileup-style insertions and deletions (the base before
                 the event in REF and ALT), an MNP; a SNP at the first base, SNPs and a deletion on line ends, a
                 deletion running to the last base, a SNP in the lowercase stretch; no two records overlap
  mt_gt.vcf      the same sites with one sample's FORMAT/GT (1, 1/1, 0, 0/1, ./., 1|0, haploid, two ALTs): bcftools
                 1.25 applies IUPAC codes from GT when the VCF has samples and -s is not given
  edge.vcf       what consensus.c resolves (sites only): a SNP inside a deletion and one just after it, an insertion
                 after a deletion that took its base, C>T then C>CAA at one position, two insertions at one position,
                 a REF whose first base differs from its ALT's, a deletion across a line end, two ALTs, `*`, a lowercase
                 REF, <DEL> with END, <*> and <NON_REF> blocks, ALT "." blocks, a record past the sequence's end
  edge_gt.vcf    edge.vcf's records with GT, missing ones included (for -M, -a, -H)
  badref.vcf     a REF that does not match mt.fa after a deletion in the same line (the error prints the buffer)
  inv.vcf        a symbolic ALT consensus does not take (<INV>)
  iupac_type.vcf a SNP, and at its position two ALTs a GT 1/2 rewrites to IUPAC codes (with and without TYPE in -e)
  ins.vcf, ins_block.vcf  an <INS> on the last base of a deletion, after a SNP or a <*> block (the variant length
                 htslib leaves in its record object decides between "overlaps" and refusing the symbolic ALT)
  two.fa         chr1 (130 bases, lines of 70), chrM as in mt.fa, and "extra desc" (no record): every sequence is
                 written, the ones without records as they are, re-wrapped at 60
  two.vcf        records on chr1 and chrM, and on chrY, which two.fa does not have
  thin.bed       GenACGT's mask: BED intervals of thin coverage (one at the start, ones over a SNP and an indel, one to
                 the end), a comment line
  thin.tab       the same kind as CHROM BEG END, 1-based (regidx's tab parser), for a second mask (one over the
                 lowercase stretch, one a single position)
  samples.txt    the sample's name (-S)

usage: synth_consensus.py DIR
"""
import os
import random
import sys

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
rnd = random.Random(16569)

N = 16569
seq = [rnd.choice("ACGT") for _ in range(N)]
for i in range(3100, 3160):  # soft-masked
    seq[i] = seq[i].lower()
for i in range(8200, 8206):
    seq[i] = "N"
S = "".join(seq)


def fasta(name_line, s, width):
    return ">" + name_line + "\n" + "".join(s[i:i + width] + "\n" for i in range(0, len(s), width))


with open(os.path.join(out, "mt.fa"), "w") as f:
    f.write(fasta("chrM", S, 60))


def base(p):
    return S[p - 1]


def other(b):
    return rnd.choice([x for x in "ACGT" if x != b.upper()])


def ins(p, n):
    b = base(p).upper()
    return (p, b, b + "".join(rnd.choice("ACGT") for _ in range(n)))


def dele(p, n):
    r = S[p - 1:p + n].upper()
    return (p, r, r[0])


HDR = ["##fileformat=VCFv4.2", f"##contig=<ID=chrM,length={N}>"]
COLS = "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO"

# mt.vcf: GenACGT's majority-allele records, sorted, none overlapping the one before (`position > reached`)
fixed = [
    (1, base(1).upper(), other(base(1))),
    (60, base(60).upper(), other(base(60))),
    (61, base(61).upper(), other(base(61))),
    ins(120, 3),
    dele(179, 4),  # 179..183, across the line end at 180
    (3120, base(3120).upper(), other(base(3120))),  # in the lowercase stretch
    (8190, base(8190).upper(), other(base(8190))),
    ins(8210, 1),
    (16500, S[16499:16501].upper(), other(S[16499]) + other(S[16500])),  # an MNP
    dele(16560, 9),  # to the last base
]
recs = {p: (p, r, a) for p, r, a in fixed}
reached = 0
for p in sorted(rnd.sample(range(200, 16400), 140)):
    if p in recs or any(abs(p - q) < 12 for q in recs):
        continue
    k = rnd.random()
    if "N" in S[p - 1:p + 8]:
        continue
    if k < 0.75:
        recs[p] = (p, base(p).upper(), other(base(p)))
    elif k < 0.87:
        recs[p] = ins(p, rnd.randint(1, 6))
    else:
        recs[p] = dele(p, rnd.randint(1, 8))
sites = []
for p in sorted(recs):
    _, r, a = recs[p]
    if p <= reached:
        continue
    sites.append((p, r, a))
    reached = p + len(r) - 1
with open(os.path.join(out, "mt.vcf"), "w") as f:
    f.write("\n".join(HDR + [COLS]) + "\n")
    for p, r, a in sites:
        f.write(f"chrM\t{p}\t.\t{r}\t{a}\t.\tPASS\t.\n")

# mt_gt.vcf: the same sites with a sample's GT
GTS = ["1", "1", "1", "1/1", "1/1", "0", "0/1", "./.", "1|0", "0|1", ".", "1/0"]
GTH = ['##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">']
with open(os.path.join(out, "mt_gt.vcf"), "w") as f:
    f.write("\n".join(HDR + GTH + [COLS + "\tFORMAT\tS"]) + "\n")
    for i, (p, r, a) in enumerate(sites):
        gt = GTS[i % len(GTS)]
        alt = a
        if i % 17 == 5 and len(r) == 1 and len(a) == 1:  # two ALTs, a genotype of both
            alt = a + "," + other(r + a)
            gt = "1/2"
        f.write(f"chrM\t{p}\t.\t{r}\t{alt}\t.\tPASS\t.\tGT\t{gt}\n")

# edge.vcf: overlaps and the other cases consensus.c resolves, on chrM's first few hundred bases
E = []
E.append((10, S[9:13].upper(), S[9].upper(), "1"))  # deletion 10..13
E.append((11, base(11).upper(), other(base(11)), "1"))  # inside it: skipped
E.append((13, base(13).upper(), other(base(13)), "1"))  # its last base: skipped
E.append((14, base(14).upper(), other(base(14)), "1"))  # just after: applied
E.append((20, S[19:22].upper(), S[19].upper(), "1"))  # deletion 20..22
E.append((22, base(22).upper(), base(22).upper() + "GG", "1"))  # an insertion on its last base (bcftools#600)
E.append((30, base(30).upper(), other(base(30)), "1"))  # C>T
E.append((30, base(30).upper(), base(30).upper() + "AA", "1"))  # then C>CAA: TAA
E.append((40, base(40).upper(), base(40).upper() + "T", "1"))  # an insertion
E.append((40, base(40).upper(), base(40).upper() + "CC", "1"))  # and another one at the same position: skipped
E.append((50, S[49:51].upper(), other(base(50)) + other(base(51)), "0/1"))  # MNP, het
E.append((62, S[61:64].upper(), other(base(62)) + "A", "1"))  # complex: the first base differs
E.append((70, S[69:72].upper(), other(base(70)), "1"))  # a deletion whose first base differs
E.append((118, S[117:123].upper(), S[117].upper(), "1/1"))  # across the line end at 120
E.append((150, base(150).upper(), other(base(150)) + "," + other(base(150)), "1/2"))  # two ALTs
E.append((160, base(160).upper(), "*," + other(base(160)), "2"))  # `*`
E.append((170, base(170).lower(), other(base(170)).lower(), "1"))  # a lowercase REF
E.append((200, base(200).upper(), "<DEL>", "1", "END=206"))
E.append((210, base(210).upper(), "<*>", "1", "END=220"))
E.append((225, base(225).upper(), "<NON_REF>", "./.", "END=229"))
E.append((230, base(230).upper(), ".", "./.", "END=240"))
E.append((245, base(245).upper(), other(base(245)), "./."))
E.append((250, base(250).upper(), other(base(250)), "1/."))
E.append((255, S[254:258].upper(), S[254].upper(), "0|1"))
E.append((260, base(260).upper(), other(base(260)) + "TT", "1|0"))
E.append((270, base(270).upper(), other(base(270)), "1"))
EH = HDR + ['##INFO=<ID=END,Number=1,Type=Integer,Description="End position">',
            '##ALT=<ID=DEL,Description="Deletion">'] + GTH
for name, with_gt in (("edge.vcf", False), ("edge_gt.vcf", True)):
    with open(os.path.join(out, name), "w") as f:
        f.write("\n".join(EH + [COLS + ("\tFORMAT\tS" if with_gt else "")]) + "\n")
        for e in E:
            p, r, a, gt = e[:4]
            info = e[4] if len(e) > 4 else "."
            f.write(f"chrM\t{p}\t.\t{r}\t{a}\t.\tPASS\t{info}" + (f"\tGT\t{gt}" if with_gt else "") + "\n")

# badref.vcf: a deletion, then a SNP in the same line whose REF is not the reference's
with open(os.path.join(out, "badref.vcf"), "w") as f:
    f.write("\n".join(HDR + [COLS]) + "\n")
    p, r, a = dele(300, 3)
    f.write(f"chrM\t{p}\t.\t{r}\t{a}\t.\tPASS\t.\n")
    f.write(f"chrM\t320\t.\t{other(base(320))}\tA\t.\tPASS\t.\n")

with open(os.path.join(out, "inv.vcf"), "w") as f:
    f.write("\n".join(HDR + ['##ALT=<ID=INV,Description="Inversion">', COLS]) + "\n")
    f.write(f"chrM\t100\t.\t{base(100).upper()}\t{other(base(100))}\t.\tPASS\t.\n")
    f.write(f"chrM\t400\t.\t{base(400).upper()}\t<INV>\t.\tPASS\t.\n")

# iupac_type.vcf: a SNP, then at its position REF XY with ALTs XGY and XGZ, GT 1/2 (IUPAC: XGY|Z). htslib keeps a
# record's variant types once worked out: with a TYPE expression they are the ALTs' as read (an insertion, applied
# after the SNP), without one they are worked out on the rewritten ALT (not an insertion: an overlap, skipped).
q = next(p for p in range(500, 600) if S[p - 1].isupper() and S[p] not in "Gg" and S[p].isupper())
r2 = S[q - 1:q + 1]
z = next(c for c in "ACT" if c != r2[1])
with open(os.path.join(out, "iupac_type.vcf"), "w") as f:
    f.write("\n".join(HDR + GTH + [COLS + "\tFORMAT\tS"]) + "\n")
    f.write(f"chrM\t{q}\t.\t{r2[0]}\t{other(r2[0])}\t.\tPASS\t.\tGT\t1\n")
    f.write(f"chrM\t{q}\t.\t{r2}\t{r2[0]}G{r2[1]},{r2[0]}G{z}\t.\tPASS\t.\tGT\t1/2\n")

# ins.vcf, ins_block.vcf: two records, a deletion, and an <INS> on its last base, all in the FASTA's first line (so
# that no record is put back and the synced reader's three record objects take them in turn). Whether consensus skips
# the <INS> as an overlap or goes on to refuse the symbolic ALT depends on the length htslib left in that object from
# its record before: a SNP's 1 (refused) or a <*> block's 0 (skipped).
for name, first in (("ins.vcf", f"{base(3).upper()}\t{other(base(3))}\t.\tPASS\t."),
                    ("ins_block.vcf", f"{base(3).upper()}\t<*>\t.\tPASS\tEND=4")):
    with open(os.path.join(out, name), "w") as f:
        f.write("\n".join(EH[:3] + [COLS]) + "\n")
        f.write(f"chrM\t3\t.\t{first}\n")
        f.write(f"chrM\t6\t.\t{base(6).upper()}\t{other(base(6))}\t.\tPASS\t.\n")
        f.write(f"chrM\t9\t.\t{S[8:10].upper()}\t{base(9).upper()}\t.\tPASS\t.\n")
        f.write(f"chrM\t10\t.\t{base(10).upper()}\t<INS>\t.\tPASS\t.\n")

# two.fa / two.vcf
C1 = "".join(rnd.choice("acgt") for _ in range(130))
EX = "".join(rnd.choice("ACGT") for _ in range(95))
with open(os.path.join(out, "two.fa"), "w") as f:
    f.write(fasta("chr1", C1, 70) + fasta("chrM", S, 60) + fasta("extra desc", EX, 70))
with open(os.path.join(out, "two.vcf"), "w") as f:
    f.write("\n".join(["##fileformat=VCFv4.2", "##contig=<ID=chr1,length=130>", f"##contig=<ID=chrM,length={N}>",
                       "##contig=<ID=chrY,length=1000>", COLS]) + "\n")
    f.write(f"chr1\t5\t.\t{C1[4].upper()}\t{other(C1[4])}\t.\tPASS\t.\n")
    f.write(f"chr1\t70\t.\t{C1[69:73].upper()}\t{C1[69].upper()}\t.\tPASS\t.\n")
    f.write(f"chr1\t130\t.\t{C1[129].upper()}\t{C1[129].upper()}ACGT\t.\tPASS\t.\n")
    for p, r, a in sites[:12]:
        f.write(f"chrM\t{p}\t.\t{r}\t{a}\t.\tPASS\t.\n")
    f.write("chrY\t10\t.\tA\tC\t.\tPASS\t.\n")

with open(os.path.join(out, "thin.bed"), "w") as f:
    f.write("# thin coverage\n")
    snp = next(p for p, r, a in sites if 1000 < p and len(r) == len(a) == 1)
    indel = next(p for p, r, a in sites if 2000 < p and len(r) != len(a))
    for b, e in ((0, 8), (snp - 3, snp + 2), (indel - 1, indel + 4), (9000, 9050), (9050, 9070), (16540, N)):
        f.write(f"chrM\t{b}\t{e}\n")
with open(os.path.join(out, "thin.tab"), "w") as f:
    f.write("chrM\t50\t70\nchrM\t3090\t3130\nchrM\t4000\nchrM\t12000\t12030\n")
with open(os.path.join(out, "samples.txt"), "w") as f:
    f.write("S\n")
