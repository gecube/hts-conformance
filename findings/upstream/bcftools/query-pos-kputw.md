Title: query: %POS, %END and their 0-based forms wrap for positions past 2^31

Found in the same experiment as samtools/htslib#2234 (porting samtools and bcftools to Rust and Go and comparing the ports with the 1.25 tools command by command); most of the work was done by Claude Opus 5.5 on my Mac, and I directed it and checked the results myself.

**Summary:** `convert.c` prints positions with `kputw`, which takes an `int`: `process_pos`, `process_pos0`, `process_end` and `process_end0` pass `line->pos+1` (an `hts_pos_t`) and so wrap above 2^31-1. htslib's own `vcf_format` prints the same record correctly.

```
$ bcftools view -H test/longrefs/index.vcf | head -1 | cut -f1,2
1	10009999919
$ bcftools query -f '%CHROM\t%POS\n' test/longrefs/index.vcf | head -1
1	1420065327
```

(`test/longrefs/index.vcf` is htslib's test file; 10009999919 - 2^33 = 1420065327.)

A possible fix: `kputll` in those four handlers (and wherever else convert.c prints a position).

Checked with bcftools 1.25 and develop a7a5daf7 (`process_pos` there still uses `kputw`; the source was checked, develop was not built); macOS 27.0.1 arm64. Not filed.
