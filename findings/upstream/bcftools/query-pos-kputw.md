Title: query: %POS, %END and their 0-based forms wrap for positions past 2^31

Found in the same experiment as samtools/htslib#2234 (porting samtools and bcftools to Rust and Go and comparing the ports with the 1.25 tools command by command); as there, most of the work was done by Claude Opus 5.5 on my Mac, and I directed it and checked the results myself.

**Summary:** `convert.c` prints positions with `kputw`, which takes an `int`: `process_pos`, `process_pos0`, `process_end` and `process_end0` pass `hts_pos_t` values such as `line->pos+1` and so wrap above 2^31-1. htslib's own `vcf_format` prints the same record correctly.

```
$ bcftools view -H test/longrefs/index.vcf | head -1 | cut -f1,2
1	10009999919
[W::vcf_parse_info] Extreme INFO/END value encountered and set to missing at 1:10010000110
$ bcftools query -f '%CHROM\t%POS\n' test/longrefs/index.vcf | head -1
1	1420065327
```

(`test/longrefs/index.vcf` is htslib's test file; 10009999919 - 2^33 = 1420065327.)

A possible fix: `kputll` in those four handlers and in the `CHROM:POS` fallback of `process_chrom_pos_id`:

```diff
-static void process_pos(convert_t *convert, bcf1_t *line, fmt_t *fmt, int isample, kstring_t *str) { kputw(line->pos+1, str); }
-static void process_pos0(convert_t *convert, bcf1_t *line, fmt_t *fmt, int isample, kstring_t *str) { kputw(line->pos, str); }
-static void process_end(convert_t *convert, bcf1_t *line, fmt_t *fmt, int isample, kstring_t *str) { kputw(line->pos+line->rlen, str); }
-static void process_end0(convert_t *convert, bcf1_t *line, fmt_t *fmt, int isample, kstring_t *str) { kputw(line->pos+line->rlen-1, str); }
+static void process_pos(convert_t *convert, bcf1_t *line, fmt_t *fmt, int isample, kstring_t *str) { kputll(line->pos+1, str); }
+static void process_pos0(convert_t *convert, bcf1_t *line, fmt_t *fmt, int isample, kstring_t *str) { kputll(line->pos, str); }
+static void process_end(convert_t *convert, bcf1_t *line, fmt_t *fmt, int isample, kstring_t *str) { kputll(line->pos+line->rlen, str); }
+static void process_end0(convert_t *convert, bcf1_t *line, fmt_t *fmt, int isample, kstring_t *str) { kputll(line->pos+line->rlen-1, str); }
```

With it, develop prints `1	10009999919	10009999918	10009999919	10009999918` for `%CHROM\t%POS\t%POS0\t%END\t%END0` on the first record, and bcftools' `test_vcf_query`, `test_vcf_filter` and `test_vcf_convert` pass (610/610).

Checked with bcftools 1.25 and with develop a7a5daf (htslib develop c01ee6b), both built here: the same wrapped output. No existing issue or PR found (searched for query, POS, 64-bit, kputw; #2043 and #1202 are about `sort`, #1961 about INFO values). macOS 27.0.1 arm64.
