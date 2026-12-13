"""Synthetic VCFs for the performance set: a single-sample whole-genome gVCF in the form bcftools 1.25 writes with
GenACGT's arguments (mpileup -a FORMAT/AD,FORMAT/DP | call -m --gvcf 1,4,10), cut into one file per contig as
GenACGT's chunked calling leaves it, and what GenACGT derives from it.

Usage:
  python3 -I corpus/synth_perf_vcf.py gvcf REF.fa CONTIG [seed] > part.vcf      one contig of the gVCF
  python3 -I corpus/synth_perf_vcf.py shuffle IN.vcf.gz [seed] > unsorted.vcf    records in shuffled 1,000-line runs
  python3 -I corpus/synth_perf_vcf.py sites IN.vcf.gz N [seed] > sites.tsv       CHROM<TAB>POS, for view -T (ClinVar-like)
  python3 -I corpus/synth_perf_vcf.py spans REF.fa N [seed] > spans.tsv          CHROM<TAB>BEG<TAB>END, for view -R

The records copy what the oracle writes for that command (checked on the perf BAM against a reference with planted
SNVs): reference blocks with ALT ".", END and MIN_DP and GT:DP (MIN_DP alone for one base); variant records with
bcftools call's INFO (DP, VDB, SGB, RPBZ/MQBZ/BQBZ/SCBZ when both alleles are seen, MQSBZ when both strands are,
MQ0F, AC, AN, DP4, MQ; INDEL, IDV, IMF for indels) and GT:PL:DP:AD. At ~30x: blocks of 40 bp on average, a variant
per ~100 bp (85% SNVs, 15% indels, 2% of SNVs tri-allelic), 60% of them heterozygous. REF comes from the reference.
"""
import gzip
import random
import sys

sys.path.insert(0, __import__("os").path.dirname(__file__))
from synth_perf import CONTIGS, read_ref  # noqa: E402

HEADER = """##fileformat=VCFv4.2
##FILTER=<ID=PASS,Description="All filters passed">
##bcftoolsVersion=1.25+htslib-1.25
##reference=file://ref.fa
{contigs}##ALT=<ID=*,Description="Represents allele(s) other than observed.">
##INFO=<ID=INDEL,Number=0,Type=Flag,Description="Indicates that the variant is an INDEL.">
##INFO=<ID=IDV,Number=1,Type=Integer,Description="Maximum number of raw reads supporting an indel">
##INFO=<ID=IMF,Number=1,Type=Float,Description="Maximum fraction of raw reads supporting an indel">
##INFO=<ID=DP,Number=1,Type=Integer,Description="Raw read depth">
##INFO=<ID=VDB,Number=1,Type=Float,Description="Variant Distance Bias for filtering splice-site artefacts in RNA-seq data (bigger is better)",Version="3">
##INFO=<ID=RPBZ,Number=1,Type=Float,Description="Mann-Whitney U-z test of Read Position Bias (closer to 0 is better)">
##INFO=<ID=MQBZ,Number=1,Type=Float,Description="Mann-Whitney U-z test of Mapping Quality Bias (closer to 0 is better)">
##INFO=<ID=BQBZ,Number=1,Type=Float,Description="Mann-Whitney U-z test of Base Quality Bias (closer to 0 is better)">
##INFO=<ID=MQSBZ,Number=1,Type=Float,Description="Mann-Whitney U-z test of Mapping Quality vs Strand Bias (closer to 0 is better)">
##INFO=<ID=SCBZ,Number=1,Type=Float,Description="Mann-Whitney U-z test of Soft-Clip Length Bias (closer to 0 is better)">
##INFO=<ID=SGB,Number=1,Type=Float,Description="Segregation based metric, http://samtools.github.io/bcftools/rd-SegBias.pdf">
##INFO=<ID=MQ0F,Number=1,Type=Float,Description="Fraction of MQ0 reads (smaller is better)">
##FORMAT=<ID=PL,Number=G,Type=Integer,Description="List of Phred-scaled genotype likelihoods">
##FORMAT=<ID=DP,Number=1,Type=Integer,Description="Number of high-quality bases">
##FORMAT=<ID=AD,Number=R,Type=Integer,Description="Allelic depths (high-quality bases)">
##INFO=<ID=END,Number=1,Type=Integer,Description="End position of the variant described in this record">
##INFO=<ID=MIN_DP,Number=1,Type=Integer,Description="Minimum per-sample depth in this gVCF block">
##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">
##INFO=<ID=AC,Number=A,Type=Integer,Description="Allele count in genotypes for each ALT allele, in the same order as listed">
##INFO=<ID=AN,Number=1,Type=Integer,Description="Total number of alleles in called genotypes">
##INFO=<ID=DP4,Number=4,Type=Integer,Description="Number of high-quality ref-forward , ref-reverse, alt-forward and alt-reverse bases">
##INFO=<ID=MQ,Number=1,Type=Float,Description="Average mapping quality">
##bcftools_callCommand=call -m --gvcf 1,4,10 -Oz -o part.vcf.gz
#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tSAMPLE
"""


def header():
    return HEADER.format(contigs="".join(f"##contig=<ID={c},length={n}>\n" for c, n in CONTIGS))


def g(x):
    return f"{x:g}"


def z(rng):
    return g(round(rng.gauss(0, 1.2), 6))


def split(rng, n):
    a = rng.randint(0, n)
    return a, n - a


def gvcf(ref, contig, seed):
    rng = random.Random(f"{seed}:{contig}")
    seq = read_ref(ref)[contig]
    out = sys.stdout
    out.write(header())  # every part has the full header: concat --naive needs them identical
    n = len(seq)
    pos = 1
    buf = []
    while pos <= n:
        if rng.random() < 0.29:  # a variant record (blocks average 40 bp: a variant per ~100 bp)
            base = seq[pos - 1]
            dp = max(2, int(rng.gauss(30, 7)))
            het = rng.random() < 0.6
            r = rng.random()
            if r < 0.85 or pos + 8 > n:
                ref_a, alts, indel = base, [rng.choice([b for b in "ACGT" if b != base])], False
                if het and rng.random() < 0.02:
                    alts.append(rng.choice([b for b in "ACGT" if b not in (base, alts[0])]))
            elif r < 0.93:  # a deletion
                ref_a, alts, indel = seq[pos - 1:pos + rng.randint(1, 6)], [base], True
            else:  # an insertion
                ref_a, alts, indel = base, [base + "".join(rng.choice("ACGT") for _ in range(rng.randint(1, 6)))], True
            if len(alts) == 2:  # 1/2
                a1 = rng.randint(dp // 3, dp - dp // 3)
                ad, gt, ac, want = [0, a1, dp - a1], "1/2", [1, 1], (1, 2)
            elif het:
                a1 = rng.randint(dp // 3, dp - dp // 3)
                ad, gt, ac, want = [dp - a1, a1], "0/1", [1], (0, 1)
            else:
                ad, gt, ac, want = [0, dp], "1/1", [2], (1, 1)
            pls = []  # Number=G in VCF order: genotype (j, i) for i >= j
            for i in range(len(alts) + 1):
                for j in range(i + 1):
                    pls.append(0 if (j, i) == want else min(255, rng.randint(3 * dp // 2, 9 * dp)))
            rf, rr = split(rng, ad[0])
            af, ar = split(rng, dp - ad[0])
            qual = min(225.417, max(3.0, rng.gauss(150, 70) + rng.random()))
            info = ["INDEL", f"IDV={dp - ad[0]}", f"IMF={g(round((dp - ad[0]) / dp, 6))}"] if indel else []
            info.append(f"DP={dp}")
            info.append(f"VDB={g(round(rng.random(), 6))}")
            info.append(f"SGB={g(round(-0.3 - rng.random() * 0.4, 6))}")
            if ad[0] and dp - ad[0]:
                info += [f"RPBZ={z(rng)}", f"MQBZ={z(rng)}"]
            if (rf + af) and (rr + ar):
                info.append(f"MQSBZ={z(rng)}")
            if ad[0] and dp - ad[0]:
                info += [f"BQBZ={z(rng)}", f"SCBZ={z(rng)}"]
            info += ["MQ0F=0", "AC=" + ",".join(map(str, ac)), "AN=2", f"DP4={rf},{rr},{af},{ar}", "MQ=60"]
            buf.append(f"{contig}\t{pos}\t.\t{ref_a}\t{','.join(alts)}\t{qual:g}\t.\t{';'.join(info)}\t"
                       f"GT:PL:DP:AD\t{gt}:{','.join(map(str, pls))}:{dp}:{','.join(map(str, ad))}\n")
            pos += len(ref_a)
        else:  # a reference block; at ~30x nearly all in the >=10 band, a few short low-depth ones
            length = min(n - pos + 1, max(1, int(rng.expovariate(1 / 40))))
            mindp = rng.choice((1, 2, 3, 4, 5, 6, 8, 9)) if rng.random() < 0.05 else max(10, int(rng.gauss(26, 6)))
            info = f"MIN_DP={mindp}" if length == 1 else f"END={pos + length - 1};MIN_DP={mindp}"
            buf.append(f"{contig}\t{pos}\t.\t{seq[pos - 1]}\t.\t.\t.\t{info}\tGT:DP\t0/0:{mindp}\n")
            pos += length
        if len(buf) >= 10000:
            out.write("".join(buf))
            buf.clear()
    out.write("".join(buf))


def records(path):
    with gzip.open(path, "rt") as f:
        for line in f:
            if not line.startswith("#"):
                yield line


def shuffle(path, seed):
    rng = random.Random(seed)
    with gzip.open(path, "rt") as f:
        lines = f.readlines()
    head = [ln for ln in lines if ln.startswith("#")]
    body = [ln for ln in lines if not ln.startswith("#")]
    runs = [body[i:i + 1000] for i in range(0, len(body), 1000)]
    rng.shuffle(runs)
    sys.stdout.write("".join(head))
    for r in runs:
        sys.stdout.write("".join(r))


def sites(path, n, seed):
    """Every k-th variant (k from the record count and N/2) and as many positions with no record, sorted."""
    rng = random.Random(seed)
    recs = [ln.split("\t", 2)[:2] for ln in records(path)]
    k = max(1, len(recs) // max(1, n // 2))
    picked = {(c, int(p)) for c, p in recs[::k]}
    sizes = dict(CONTIGS)
    names = [c for c, _ in CONTIGS]
    while len(picked) < n:
        c = rng.choices(names, [sizes[x] for x in names])[0]
        picked.add((c, rng.randrange(1, sizes[c] + 1)))
    order = {c: i for i, c in enumerate(names)}
    for c, p in sorted(picked, key=lambda x: (order[x[0]], x[1])):
        sys.stdout.write(f"{c}\t{p}\n")


def spans(ref, n, seed):
    rng = random.Random(seed)
    names = [c for c, _ in CONTIGS]
    sizes = dict(CONTIGS)
    picked = []
    for c in rng.choices(names, [sizes[x] for x in names], k=n):
        beg = rng.randrange(1, sizes[c] - 2000)
        picked.append((c, beg, beg + rng.randrange(200, 2000)))
    order = {c: i for i, c in enumerate(names)}
    for c, b, e in sorted(picked, key=lambda x: (order[x[0]], x[1])):
        sys.stdout.write(f"{c}\t{b}\t{e}\n")


def main():
    mode = sys.argv[1]
    if mode == "gvcf":
        gvcf(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 5)
    elif mode == "shuffle":
        shuffle(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 6)
    elif mode == "sites":
        sites(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 7)
    elif mode == "spans":
        spans(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 8)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
