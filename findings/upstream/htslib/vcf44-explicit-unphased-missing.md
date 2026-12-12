Title: VCF 4.4: an explicitly unphased missing haploid genotype /. is written as .

Found in the same experiment as #2234 (porting samtools to Rust and Go and comparing the ports with samtools 1.25 command by command); as there, most of the work was done by Claude Opus 5.5 on my Mac, and I directed it and checked the results myself.

**Summary:** in a VCFv4.4 file, `bcftools view` writes the genotype `/.` as `.`. VCF 4.4 §1.6.2 says the first phasing indicator "may be omitted and is implicitly defined as / if any phasing indicators are / and | otherwise" ([VCFv4.4.tex#L515](https://github.com/samtools/hts-specs/blob/510c107ba89aa13113818c9e4fa3071283cb7f7b/VCFv4.4.tex#L515)), so a haploid `.` without an indicator reads as phased: the explicit "unphased" is lost. `/1` keeps its `/`, so only the missing allele is affected.

```
$ printf '##fileformat=VCFv4.4\n##contig=<ID=1,length=1000>\n##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tA\tB\tC\tD\tE\n1\t10\t.\tG\tT\t.\t.\t.\tGT\t/.\t|.\t/1\t|1\t.\n' > gt44.vcf
$ bcftools view --no-version -H gt44.vcf | cut -f10-
.	|.	/1	1	.
```

The input was `/.  |.  /1  |1  .`. `|1` becoming `1` keeps its meaning (implicit `|`); `/.` becoming `.` does not. The same through BCF (`bcftools view -Ob | bcftools view`), and with htslib develop at c01ee6b (`test/test_view gt44.vcf`). bcftools and htslib 1.25 from the release tarballs, macOS 27.0.1 arm64. In practice an explicit `/.` on a haploid call is rare; I'm reporting it because it changes what the record says. Related: #1861, which added VCF 4.4 prefix phasing.
