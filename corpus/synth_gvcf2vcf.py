#!/usr/bin/env python3
"""Inputs for `bcftools convert --gvcf2vcf` (corpus/gen.sh g2v), into DIR:

  spans_M.tsv, spans_F.tsv  GenACGT's chip positions as it writes them for `view -R`/`view -T` (CHROM POS POS, one
                            line a position, sorted), drawn on the contigs of mp/synth.fa (FAI given)
  edge.fa                   a small reference: c1 (100 bases, lowercase stretches, lines of 30), c2 (50 bases)
  edge.vcf                  hand-made gVCF records on it: blocks with ALT "." / <*> / <X> / <NON_REF> (also after a
                            real ALT), blocks that overlap the next record (the malformed-gVCF warning, end cut or
                            kept), END before POS, END=. , END past the contig's end, a two-base REF, variants,
                            FILTER values for -i/-e
  edge_noctg.vcf            a block on a contig that edge.fa does not have (faidx_fetch_seq fails)
  edge_endstr.vcf           INFO/END declared as a String: no record is a block
  edge_regions.tsv          regions on edge.fa that start and end inside blocks (CHROM BEG END)
  spans_edge.tsv            GenACGT's spans on edge.fa (CHROM POS POS)

usage: synth_gvcf2vcf.py DIR SYNTH_FA_FAI
"""
import os
import random
import sys

out, fai = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)

# GenACGT's spans: about 1 position in 400 of each contig, and a few at the very start and end.
contigs = [(l.split("\t")[0], int(l.split("\t")[1])) for l in open(fai) if l.strip()]
for tag, seed in (("M", 11), ("F", 12)):
    rnd = random.Random(seed)
    with open(os.path.join(out, f"spans_{tag}.tsv"), "w") as f:
        for name, ln in contigs:
            ps = {1, 2, ln} | {rnd.randint(1, ln) for _ in range(ln // 400)}
            for p in sorted(ps):
                f.write(f"{name}\t{p}\t{p}\n")

rnd = random.Random(5)
seqs = {}
for name, ln in (("c1", 100), ("c2", 50)):
    s = [rnd.choice("ACGT") for _ in range(ln)]
    if name == "c1":
        for i in list(range(10, 20)) + list(range(70, 75)):
            s[i] = s[i].lower()
        s[40] = "N"
    seqs[name] = "".join(s)
with open(os.path.join(out, "edge.fa"), "w") as f:
    for name, s in seqs.items():
        f.write(f">{name} test\n")
        for i in range(0, len(s), 30):
            f.write(s[i:i + 30] + "\n")

HEAD = """##fileformat=VCFv4.2
##FILTER=<ID=PASS,Description="All filters passed">
##FILTER=<ID=LowQual,Description="Low quality">
##contig=<ID=c1,length=100>
##contig=<ID=c2,length=50>
{extra}##INFO=<ID=END,Number=1,Type={endtype},Description="End position">
##INFO=<ID=MIN_DP,Number=1,Type=Integer,Description="Minimum depth">
##INFO=<ID=DP,Number=1,Type=Integer,Description="Depth">
##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">
##FORMAT=<ID=DP,Number=1,Type=Integer,Description="Depth">
#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1
"""


def rec(chrom, pos, ref, alt, info, gt="0/0", dp=5, flt=".", qual=".", rid="."):
    return f"{chrom}\t{pos}\t{rid}\t{ref}\t{alt}\t{qual}\t{flt}\t{info}\tGT:DP\t{gt}:{dp}\n"


def b(chrom, pos):  # the reference base at 1-based pos (upper case, as a VCF REF would be)
    return seqs[chrom][pos - 1].upper()


lines = [
    rec("c1", 1, b("c1", 1), ".", "END=5;MIN_DP=3", flt="PASS"),
    rec("c1", 6, b("c1", 6), "T" if b("c1", 6) != "T" else "A", "DP=9", gt="0/1", qual="30", rid="rs6"),
    rec("c1", 7, b("c1", 7), "<*>", "END=14;MIN_DP=2", dp=2),            # into the lowercase stretch
    rec("c1", 15, b("c1", 15), "<X>", "END=22;MIN_DP=7", flt="LowQual"),
    rec("c1", 23, b("c1", 23), "<NON_REF>", "END=30;MIN_DP=4"),
    rec("c1", 31, b("c1", 31), "G,<NON_REF>" if b("c1", 31) != "G" else "C,<NON_REF>", "END=33;DP=12", gt="0/1"),
    rec("c1", 34, b("c1", 34), ".", "END=45;MIN_DP=1", dp=1),            # crosses the N at 41; overlaps the next
    rec("c1", 40, b("c1", 40), "A" if b("c1", 40) != "A" else "C", "DP=3", gt="1/1", qual="12"),
    rec("c1", 41, b("c1", 41), ".", "END=40;MIN_DP=1"),                   # END before POS: nothing written
    rec("c1", 42, b("c1", 42), ".", "END=.;MIN_DP=2"),                    # END missing: nothing written
    rec("c1", 43, b("c1", 43), "<*>", "MIN_DP=2"),                         # no END: as it is
    rec("c1", 44, b("c1", 44) + "A", ".", "END=46;MIN_DP=2"),             # two-base REF: only its first base set
    rec("c1", 47, "N", ".", "END=60;MIN_DP=6", flt="PASS"),               # REF N replaced from the reference
    rec("c1", 61, b("c1", 61), "<*>", "END=80;MIN_DP=8", flt="LowQual"),  # through the second lowercase stretch
    rec("c1", 81, b("c1", 81), "<*>", "END=90;MIN_DP=3"),                 # overlaps the next, at the same POS: kept
    rec("c1", 81, b("c1", 81), "C" if b("c1", 81) != "C" else "G", "DP=4", gt="0/1", qual="20"),
    rec("c1", 95, b("c1", 95), ".", "END=110;MIN_DP=2"),                  # past the contig's end (100)
    rec("c2", 1, b("c2", 1), ".", "END=20;MIN_DP=9", flt="PASS"),
    rec("c2", 21, b("c2", 21), "<*>", "END=21;MIN_DP=1"),                 # a one-base block
    rec("c2", 22, b("c2", 22), "T,<*>" if b("c2", 22) != "T" else "A,<*>", "DP=6", gt="0/1", qual="40"),
    rec("c2", 23, b("c2", 23), ".", "END=50;MIN_DP=5"),
]
with open(os.path.join(out, "edge.vcf"), "w") as f:
    f.write(HEAD.format(extra="", endtype="Integer"))
    f.writelines(lines)
with open(os.path.join(out, "edge_noctg.vcf"), "w") as f:
    f.write(HEAD.format(extra="##contig=<ID=c3,length=30>\n", endtype="Integer"))
    f.writelines(lines[17:19])
    f.write(rec("c3", 1, "A", ".", "MIN_DP=2"))
    f.write(rec("c3", 2, "A", ".", "END=9;MIN_DP=2"))
with open(os.path.join(out, "edge_regions.tsv"), "w") as f:
    f.write("c1\t10\t12\nc1\t36\t36\nc1\t85\t99\nc2\t30\t30\n")
with open(os.path.join(out, "spans_edge.tsv"), "w") as f:
    for c, p in (("c1", 3), ("c1", 12), ("c1", 36), ("c1", 40), ("c1", 44), ("c1", 81), ("c1", 99), ("c2", 21), ("c2", 50)):
        f.write(f"{c}\t{p}\t{p}\n")
with open(os.path.join(out, "edge_endstr.vcf"), "w") as f:
    f.write(HEAD.format(extra="", endtype="String"))
    f.writelines(lines[:5])
