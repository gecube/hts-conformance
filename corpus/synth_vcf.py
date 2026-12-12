"""Synthetic VCFs for slice 4 (bcftools): every value type and Number, missing values, multi-allelic and symbolic
alleles, gVCF blocks, haploid/phased genotypes, VCF 4.4 prefix phasing, many contigs, an unsorted file.

Usage: python3 -I synth_vcf.py OUTDIR [N_BIG]
"""
import os
import random
import sys

out = sys.argv[1]
n_big = int(sys.argv[2]) if len(sys.argv) > 2 else 50000
os.makedirs(out, exist_ok=True)

FLOATS = ["0", "1", "0.5", "1e-05", "1.5e-07", "123456.7", "3.14159", "-2.5", "100", "1e+20", "0.000123456", "99.99",
          "5312405", "2.5", "0.1", "1.0", "7.000001", "65504", ".", "nan", "-0", "1.23456789"]
BASES = "ACGT"


def header(version, samples, contigs, extra=()):
    h = [f"##fileformat=VCFv{version}", "##source=hts-conformance synth_vcf.py"]
    h += [f"##contig=<ID={c},length={ln}>" if ln else f"##contig=<ID={c}>" for c, ln in contigs]
    h += [
        '##FILTER=<ID=q10,Description="Quality below 10">',
        '##FILTER=<ID=s50,Description="Less than 50% of samples have data">',
        '##INFO=<ID=DP,Number=1,Type=Integer,Description="Total depth">',
        '##INFO=<ID=AF,Number=A,Type=Float,Description="Allele frequency">',
        '##INFO=<ID=AC,Number=A,Type=Integer,Description="Allele count">',
        '##INFO=<ID=AN,Number=1,Type=Integer,Description="Allele number">',
        '##INFO=<ID=MQ,Number=1,Type=Float,Description="Mapping quality">',
        '##INFO=<ID=DB,Number=0,Type=Flag,Description="dbSNP membership">',
        '##INFO=<ID=ANN,Number=.,Type=String,Description="Annotation, with = and spaces">',
        '##INFO=<ID=CSQ,Number=1,Type=String,Description="Consequence">',
        '##INFO=<ID=R2,Number=R,Type=Integer,Description="Per-allele counts">',
        '##INFO=<ID=G3,Number=G,Type=Float,Description="Per-genotype values">',
        '##INFO=<ID=P2,Number=2,Type=Integer,Description="A pair">',
        '##INFO=<ID=BIG,Number=1,Type=Integer,Description="Wide integers">',
        '##INFO=<ID=CH,Number=1,Type=Character,Description="One character">',
        '##INFO=<ID=END,Number=1,Type=Integer,Description="End position">',
        '##INFO=<ID=SVLEN,Number=A,Type=Integer,Description="SV length">',
        '##INFO=<ID=SVTYPE,Number=1,Type=String,Description="SV type">',
        '##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">',
        '##FORMAT=<ID=DP,Number=1,Type=Integer,Description="Depth">',
        '##FORMAT=<ID=GQ,Number=1,Type=Integer,Description="Genotype quality">',
        '##FORMAT=<ID=AD,Number=R,Type=Integer,Description="Allelic depths">',
        '##FORMAT=<ID=PL,Number=G,Type=Integer,Description="Phred likelihoods">',
        '##FORMAT=<ID=GL,Number=G,Type=Float,Description="Log likelihoods">',
        '##FORMAT=<ID=FT,Number=1,Type=String,Description="Sample filter">',
        '##FORMAT=<ID=VAF,Number=A,Type=Float,Description="Variant allele fraction">',
        '##FORMAT=<ID=PS,Number=1,Type=Integer,Description="Phase set">',
        '##ALT=<ID=DEL,Description="Deletion">',
        '##ALT=<ID=*,Description="Any other allele">',
    ]
    h += list(extra)
    cols = "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO"
    if samples:
        cols += "\tFORMAT\t" + "\t".join(samples)
    return "\n".join(h + [cols]) + "\n"


def rand_float(r):
    return r.choice(FLOATS) if r.random() < 0.6 else f"{r.uniform(-1000, 1000):.{r.randint(0, 6)}f}"


def ngt(n_alt, ploidy):
    return (n_alt + 1) * (n_alt + 2) // 2 if ploidy == 2 else n_alt + 1


def genotype(r, n_alt, ploidy, v44):
    if ploidy == 1:
        return r.choice([".", str(r.randint(0, n_alt))] + (["/0", "|1", "/."] if v44 else []))
    a, b = r.choice([".", str(r.randint(0, n_alt))]), r.choice([".", str(r.randint(0, n_alt))])
    sep = r.choice("/|")
    g = f"{a}{sep}{b}"
    if v44 and r.random() < 0.3:
        g = r.choice("/|") + g
    if r.random() < 0.05:
        g = f"{a}/{b}|{r.randint(0, n_alt)}"
    return g


def record(r, chrom, pos, samples, v44=False, gvcf=False):
    ref = "".join(r.choice(BASES) for _ in range(r.choice([1, 1, 1, 2, 5])))
    kind = r.random()
    if gvcf and kind < 0.5:
        alts = ["<*>"]
        end = pos + r.randint(0, 300)
        info = [f"END={end}"]
        ref = ref[0]
    elif kind < 0.05:
        alts = ["<DEL>"]
        ln = r.randint(50, 5000)
        info = [f"END={pos + ln}", f"SVLEN={-ln}", "SVTYPE=DEL"]
        ref = ref[0]
    else:
        n_alt = r.choice([1, 1, 1, 2, 3])
        alts = []
        for _ in range(n_alt):
            a = "".join(r.choice(BASES) for _ in range(r.choice([1, 1, 2, 3])))
            if a != ref and a not in alts:
                alts.append(a)
        if not alts:
            alts = ["N"]
        if r.random() < 0.05:
            alts.append("*")
        if gvcf:
            alts.append("<NON_REF>")
        info = []
        if r.random() < 0.8:
            info.append(f"DP={r.randint(0, 5000)}")
        if r.random() < 0.6:
            info.append("AF=" + ",".join(rand_float(r) for _ in alts))
        if r.random() < 0.5:
            info.append("AC=" + ",".join(str(r.randint(0, 20)) if r.random() > 0.1 else "." for _ in alts))
        if r.random() < 0.3:
            info.append("R2=" + ",".join(str(r.randint(-5, 300)) for _ in range(len(alts) + 1)))
        if r.random() < 0.2:
            info.append("G3=" + ",".join(rand_float(r) for _ in range(ngt(len(alts), 2))))
    if r.random() < 0.4:
        info.append(f"MQ={rand_float(r)}")
    if r.random() < 0.3:
        info.append("DB")
    if r.random() < 0.2:
        info.append("ANN=" + ",".join(r.choice(["A|missense", "x y", "a=b", "T|syn|GENE1"]) for _ in range(r.randint(1, 3))))
    if r.random() < 0.1:
        info.append("P2=" + ",".join(str(r.randint(-200, 200)) for _ in range(2)))
    if r.random() < 0.1:
        info.append(f"BIG={r.choice([127, 128, -120, -121, 32767, 32768, -32760, -32761, 2147483647, -2147483640, 40000, 5000000])}")
    if r.random() < 0.05:
        info.append(f"CH={r.choice('ABxyz')}")
    r.shuffle(info)
    qual = r.choice([".", "0", "30", "12.5", "999", "45.67", "1e-3", "3.0", "200.25"])
    flt = r.choice([".", "PASS", "PASS", "q10", "q10;s50"])
    ident = r.choice([".", ".", f"rs{r.randint(1, 10**8)}", f"rs{r.randint(1, 999)};rs{r.randint(1000, 9999)}"])
    cols = [chrom, str(pos), ident, ref, ",".join(alts), qual, flt, ";".join(info) if info else "."]
    if samples:
        n_alt = len(alts)
        fmt = ["GT"] + [k for k in ("DP", "GQ", "AD", "PL", "GL", "FT", "VAF", "PS") if r.random() < 0.5]
        if r.random() < 0.03:
            fmt = fmt[1:] or ["DP"]
        cols.append(":".join(fmt))
        for s in samples:
            ploidy = 1 if (chrom in ("chrY", "chrM") or r.random() < 0.05) else 2
            vals = []
            for k in fmt:
                if k == "GT":
                    vals.append(genotype(r, n_alt, ploidy, v44))
                elif k in ("DP", "GQ", "PS"):
                    vals.append(r.choice([".", str(r.randint(0, 99)), str(r.randint(0, 40000))]))
                elif k == "AD":
                    vals.append(",".join(str(r.randint(0, 60)) for _ in range(n_alt + 1)) if r.random() > 0.1 else ".")
                elif k == "PL":
                    vals.append(",".join(str(r.randint(0, 300)) for _ in range(ngt(n_alt, ploidy))) if r.random() > 0.1 else ".")
                elif k == "GL":
                    vals.append(",".join(rand_float(r) for _ in range(ngt(n_alt, ploidy))))
                elif k == "FT":
                    vals.append(r.choice(["PASS", "lowDP", ".", "lowGQ;lowDP"]))
                elif k == "VAF":
                    vals.append(",".join(rand_float(r) for _ in range(n_alt)))
            # Trailing fields may be dropped.
            while len(vals) > 1 and r.random() < 0.05:
                vals.pop()
            cols.append(":".join(vals))
    return "\t".join(cols)


def write(name, version, samples, contigs, n, seed, v44=False, gvcf=False, shuffle=False, extra=()):
    r = random.Random(seed)
    lines = []
    per = max(1, n // len(contigs))
    for c, ln in contigs:
        pos = r.randint(1, 50)
        for _ in range(per):
            lines.append(record(r, c, pos, samples, v44, gvcf))
            pos += r.choice([0, 1, 1, 2, 7, 30, 200, 1500])
    if shuffle:
        r.shuffle(lines)
    with open(os.path.join(out, name), "w") as f:
        f.write(header(version, samples, contigs, extra))
        f.write("\n".join(lines) + "\n")


chr3 = [("chr1", 248956422), ("chr2", 242193529), ("chrX", 156040895), ("chrY", 57227415), ("chrM", 16569)]
write("ms.vcf", "4.2", ["S1", "S2", "S3", "S4"], chr3, 3000, 1)
write("gvcf.vcf", "4.2", ["HG002"], chr3[:2] + chr3[-1:], 2000, 2, gvcf=True)
write("v44.vcf", "4.4", ["A", "B", "C"], chr3, 1500, 3, v44=True)
write("v43.vcf", "4.3", ["A", "B"], chr3[:2], 800, 4)
write("v41.vcf", "4.1", ["A"], chr3[:1], 500, 5)
write("sites.vcf", "4.2", [], chr3, 1500, 6)
write("contigs.vcf", "4.2", ["X1", "X2"], [(f"ctg{i}", 1000 + i) for i in range(1, 201)] + [("HLA-A*01:01:01:01", 3503)],
      1200, 7)
write("unsorted.vcf", "4.2", ["S1", "S2"], chr3, 2000, 8, shuffle=True)
write("nolen.vcf", "4.2", ["S1"], [("1", None), ("2", None), ("MT", None)], 900, 9)
write("big.vcf", "4.2", [f"N{i}" for i in range(1, 9)], chr3, n_big, 10)
