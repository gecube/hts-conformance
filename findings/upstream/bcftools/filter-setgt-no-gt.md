Title: filter -S: a record without FORMAT/GT gets the previous record's genotypes, or bcftools aborts

Found in the same experiment as samtools/htslib#2234 (porting samtools and bcftools to Rust and Go and comparing the ports with the 1.25 tools command by command); most of the work was done by Claude Opus 5.5 on my Mac, and I directed it and checked the results myself.

**Summary:** `set_genotypes` in vcffilter.c calls `bcf_get_format_int32(..., "GT", ...)` and uses the result without checking it. For a record that has no GT, `ngts` is negative; `bcf_update_genotypes` then writes `args->tmpi`, the buffer left by an earlier record, as this record's GT. When no earlier record filled it, `tmpi` is NULL and htslib's `assert(values != NULL)` in `bcf_update_format` aborts.

```
$ cat nogt.vcf
##fileformat=VCFv4.2
##contig=<ID=1>
##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">
##FORMAT=<ID=DP,Number=1,Type=Integer,Description="Depth">
#CHROM	POS	ID	REF	ALT	QUAL	FILTER	INFO	FORMAT	A	B
1	10	.	G	T	.	.	.	DP	3	40
$ bcftools filter -S . -e 'FMT/DP<10' nogt.vcf
Assertion failed: (values != NULL), function bcf_update_format, file vcf.c, line 5888.
```

With a record before it whose genotypes were set, the GT-less record comes out with a GT column built from that buffer (here: a haploid missing GT for both samples, which the input never had):

```
$ cat nogt2.vcf   # the same header; a record with GT whose sample A fails, then the record above
1	5	.	G	T	.	.	.	GT:DP	0/1:3	1/1:40
1	10	.	G	T	.	.	.	DP	3	40
$ bcftools filter -S . -e 'FMT/DP<10' nogt2.vcf | grep -v '^#' | cut -f2,9-
5	GT:DP	./.:3	1/1:40
10	GT:DP	.:3	.:40
```

A possible fix: return from `set_genotypes` when `ngts <= 0` (the record has no genotypes to set).

Both inputs checked with bcftools 1.25 on macOS 27.0.1 arm64; develop was not built. Not filed.
