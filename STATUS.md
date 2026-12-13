# Status (13 December 2026, slices 1 to 4)

## Slice 1: view, index, idxstats, flagstat, quickcheck

Harness, 24 cases x 788 corpus files (19,016 comparisons; the oracle checked against itself first: 19,016/19,016):

| Port | Result | Code | Library use |
|---|---|---|---|
| rs (noodles 0.121: bgzf 0.54 with libdeflate, bam 0.100, sam 0.95, csi 0.64) | 19,016/19,016 | 3,927 lines | BGZF and BAI reading from noodles; records, SAM formatting, regions, iterator, BAI building (khash order) ported from htslib |
| go (biogo/hts v1.4.5) | 19,016/19,016 | 4,640 lines | BGZF from biogo; records, SAM formatting, C `%g`, header, regions, iterator, BAI building (khash port) ported from htslib |

BAI output is byte-identical to htslib's in both ports. Known divergence: go exits 1 on a BGZF block with a wrong ISIZE,
where samtools exits 0 (biogo checks ISIZE, htslib only the CRC; findings/biogo-bgzf-isize-mismatch.md).
Neither port adds a `@PG` line in every path yet, reads SAM/CRAM input, or writes CSI.

Two pieces are not pure Rust in rs: deflate goes through libdeflate (C, via noodles-bgzf's feature; the pure-Rust
zlib-rs backend was 1.2-1.8x slower), and `%g` goes through libc `snprintf`, because macOS libc's `%g` keeps a trailing
zero on exact ties (`printf("%g", 5312405.0)` gives `5.31240e+06`; C requires `5.3124e+06`). go reimplements that
macOS behaviour, so its output matches samtools on macOS, not on Linux.

## Speed (harness/bench.py, synth_big: 187 MB, 1M reads; wall median of 3 / CPU user+sys / peak RSS)

```
command               -@            c wall/cpu/rss           rs wall/cpu/rss           go wall/cpu/rss
view -h (SAM out)      1        0.53s/ 0.52s/   2M   0.55s/ 0.53s/   3M (1.04x)   0.35s/ 2.30s/  16M (0.66x)
view -h (SAM out)      4        0.14s/ 0.61s/  14M   0.10s/ 0.71s/  10M (0.71x)   0.35s/ 2.28s/  16M (2.50x)
view -b (BAM out)      1        3.00s/ 2.94s/   4M   3.15s/ 3.08s/   4M (1.05x)   0.90s/ 5.70s/  27M (0.30x)
view -b (BAM out)      4        0.75s/ 3.04s/  13M   0.66s/ 3.17s/   8M (0.88x)   0.76s/ 5.35s/  28M (1.01x)
view -c                1        0.38s/ 0.37s/   2M   0.39s/ 0.38s/   2M (1.03x)   0.35s/ 2.20s/  14M (0.92x)
view -c                4        0.09s/ 0.43s/   5M   0.09s/ 0.44s/   3M (1.00x)   0.36s/ 2.21s/  15M (4.00x)
view region            1        0.11s/ 0.10s/   3M   0.11s/ 0.11s/   4M (1.00x)   0.07s/ 0.46s/  16M (0.64x)
view region            4        0.04s/ 0.12s/  13M   0.02s/ 0.13s/   9M (0.50x)   0.07s/ 0.46s/  16M (1.75x)
index                  1        0.39s/ 0.38s/   3M   0.39s/ 0.38s/   3M (1.00x)   0.36s/ 2.24s/  15M (0.92x)
index                  4        0.09s/ 0.44s/   6M   0.11s/ 0.46s/   4M (1.22x)   0.34s/ 2.16s/  15M (3.78x)
flagstat               1        0.39s/ 0.38s/   2M   0.40s/ 0.38s/   2M (1.03x)   0.37s/ 2.29s/  14M (0.95x)
flagstat               4        0.09s/ 0.43s/   5M   0.09s/ 0.42s/   3M (1.00x)   0.37s/ 2.22s/  14M (4.11x)
```

rs is at C's speed. go decompresses on about 8 goroutines whatever `-@` says, and Go's inflate costs about 5-6x C's
CPU, so with the same `-@ 4` it is 2.5-4x slower in wall time.

## Library findings

findings/GAPS.md (noodles and biogo/hts over htslib's, samtools' and bcftools' test files) and one file per finding.
Checked by the lead on its minimal input, with programs of its own: biogo-index-tile-boundary-panic (bam.Index.Add
panics on ordinary sorted BAMs; no upstream issue), biogo-fai-blank-line, biogo-hex-tag, noodles-cram-no-reference-panic.

## Slice 2: sort, merge, cat, reheader, faidx, view -N / -e / @PG

24,720 comparisons (the oracle against itself: all pass, with merge seeded by `-s` and cat with `--no-PG`), plus three
memory-bounded sort cases (port peak RSS <= 2x samtools' + 64 MiB with `-m 50M`).

| Port | Slice 2 | Slice 1 | Code | Dependencies |
|---|---|---|---|---|
| rs | 24,720/24,720 | 19,016/19,016 | 8,135 lines | noodles-bgzf (libdeflate), noodles-bam/sam/csi/core; libc for `%g`, `strtod`, `regcomp` |
| go | 24,720/24,720 | 19,016/19,016 | 10,681 lines | klauspost/compress only (biogo/hts dropped: its BGZF was the bottleneck, everything else differed from htslib) |

Both ports sort within `-m` and spill to `-T` temp files as bam_sort.c does, reproduce `hts_srand48`/`hts_lrand48` for
merge's ID suffixes, port hts_expr.c for `-e`. For `=~`, rs calls libc `regcomp`; go has its own engine that
reproduces macOS `regcomp` (checked on 560k random pattern/subject pairs).

### Speed after slice 2 (harness/bench.py, same machine, idle)

```
command               -@            c wall/cpu/rss           rs wall/cpu/rss           go wall/cpu/rss
view -h (SAM out)      1        0.54s/ 0.52s/   2M   0.57s/ 0.55s/   4M (1.06x)   1.33s/ 1.35s/  13M (2.46x)
view -h (SAM out)      4        0.14s/ 0.61s/  14M   0.10s/ 0.71s/  10M (0.71x)   0.36s/ 1.80s/  16M (2.57x)
view -b (BAM out)      1        3.03s/ 2.92s/   4M   2.75s/ 2.65s/   4M (0.91x)   3.89s/ 3.85s/  15M (1.28x)
view -b (BAM out)      4        0.82s/ 3.05s/  14M   0.61s/ 2.83s/   8M (0.74x)   0.74s/ 4.37s/  28M (0.90x)
view -c                1        0.39s/ 0.38s/   2M   0.39s/ 0.38s/   2M (1.00x)   1.13s/ 1.14s/  11M (2.90x)
view -c                4        0.09s/ 0.42s/   5M   0.09s/ 0.43s/   3M (1.00x)   0.33s/ 1.44s/  14M (3.67x)
index                  4        0.09s/ 0.43s/   5M   0.09s/ 0.43s/   4M (1.00x)   0.33s/ 1.45s/  15M (3.67x)
flagstat               4        0.09s/ 0.43s/   4M   0.09s/ 0.43s/   3M (1.00x)   0.35s/ 1.48s/  15M (3.89x)
```

go now honours `-@` (before, it ran about 8 goroutines whatever `-@` said, which made it look faster at `-@ 1`).
Reading is 2.5-3.9x samtools: pure-Go inflate against libdeflate. sort and merge (by hand, synth_big, `-m 50M`):
rs within noise of samtools; go 1.04-1.3x wall, about 1.4x CPU.

## Slice 3: collate, fixmate, markdup, fastq/fasta, import

The contract follows GenACGT's calls (collate | fixmate | sort | markdup, fastq with gzip output and threads, import of
paired FASTQ) and samtools' own tests for these commands. New corpus: paired-end BAMs with real and optical duplicates
(`pe`, `md`, and the 1M-read `pebig`/`mdbig`), samtools' markdup and fastq test inputs, FASTQ/paired FASTQ for import
(CASAVA, UMI, barcodes, SAM tags in comments), SAM text input. The oracle checked against itself first:
24,967/24,967.

Full run of all slices on 13 December (both ports in one run, the 1M-read inputs included):

| Port | Slice 3 | Slice 2 | Slice 1 | Code |
|---|---|---|---|---|
| rs | 24,958/24,967 (9 known) | 25,453/25,453 | 19,577/19,577 | 14,403 lines |
| go | 24,958/24,967 (9 known) | 25,453/25,453 | 19,577/19,577 | 22,336 lines |

Slices 1 and 2 have more comparisons than before because their cases also run on the new paired-end and markdup
BAMs (561 more in slice 1). The 9 known
cases are `fastq_index_files` on inputs whose BC tag is the record's last: samtools 1.25 reads the second index from
heap bytes past the record (samtools#2447, `KNOWN_DISCREPANCIES.md` row 16, `spec/known.tsv`). In that run go also
failed 94 gzip-output cases: a harness bug (the first port's comparison left decompressed copies in the oracle's
directory), fixed in `harness/diff.py`; those cases pass for both ports.

Both ports now detect their input as htslib does: BAM, SAM text (plain, gzip, BGZF), FASTQ/FASTA. They port collate's
ks_introsort and hash_X31_Wang with its temporary files, fixmate's sanitizer and mate tagging, markdup's read window,
pair and single hashes, optical chains and supplementary pass, htslib's FASTQ writer and reader. markdup sorts optical
chains with the platform's `qsort`; go reproduces macOS libc's order (`KNOWN_DISCREPANCIES.md` row 18).

Speed for slice 3 is not measured yet; the benchmarks move to `PERFORMANCE.md` with per-command budgets.

Filed from slice 3: samtools#2447 (fastq `--index-format` reads past the BC tag), samtools#2448 (fixmate's trim makes
a CIGAR longer than SEQ, and the BAM cannot be read back), noodles#537 (a FASTQ record with a short quality line reads
without an error).

## Found outside the libraries

- samtools 1.25 `flagstat -@ N` hangs on a BAM cut inside its header block
  (findings/samtools-flagstat-threads-truncated-header-hang.md; reproduced by the lead).
- macOS libc `%g` keeps a trailing zero on exact ties (`5312405.0` -> `5.31240e+06`), so samtools on macOS and Linux
  print such float tags differently.


## Slice 4: bcftools view, query, index, sort, concat, filter

61 cases over 829 VCF/BCF inputs (every upstream htslib/bcftools test VCF/BCF the oracle reads, plus synthetic files from
`corpus/synth_vcf.py`; indexed copies; concat pairs; damaged files), 33,935 comparisons. The oracle against itself:
33,935/33,935. GenACGT's own bcftools calls (PipelineExport, ClinVar, Haplogroups, PharmCAT, PersonSplit, ExportSheet)
come first; `mpileup`/`call` are slice 5; `convert --gvcf2vcf` and `consensus` are not in yet.

| Port | Slice 4 | Not matching |
|---|---|---|
| go | 33,929/33,935 (the 6 others known: `spec/known.tsv`, rows 20–21) | — |
| rs | 33,929/33,935 (the same 6 known) | — |

Full run of slices 1–4 for both ports in one run (13 December, macOS): rs and go each 104,729/104,744, the 15 others
known (9 in slice 3, 6 in slice 4); slice 1 19,577, slice 2 25,453, slice 3 25,770/25,779, slice 4 33,929/33,935.

rs: `src/vcf/` follows the same design (records as BCF-typed blocks, ports of `vcf_parse`/`vcf_format`, the CSI/TBI
builder with `hts_adjust_csi_settings`, BGZF read in the module so virtual offsets match `bgzf_tell`, filter.c and the
synced reader's regions/targets), one binary under two names chosen by argv[0], and an hFILE-like output buffer so
that `error()` exits lose the same buffered output htslib loses. noodles-vcf/bcf are not used: htslib's exact typing,
dummy header lines and error codes are not theirs, and noodles' BCF indexer cannot hold long contigs
(`findings/noodles-bcf-index-long-contig.md`, draft `findings/upstream/noodles/11-*`).

go: `cmd/bcftools` over `internal/vcf`, a port of htslib's vcf.c (header dictionaries and IDX, VCF parse into BCF-typed
shared/indiv blocks, vcf_format, BCF read/write, get_rlen, tbx_parse1, CSI/TBI building), the synced reader's region and
target handling and its exit codes, a subset of filter.c expressions (columns, INFO/FORMAT tags, TYPE, GT classes,
`&`/`&&`, computed AC/AN/AF), convert.c's lazy tag checks, allele trimming (`-a`) with AC/AN recalculation,
htslib's local-allele branch of `bcf_remove_allele_set` (LAA, Number=LA/LR/LG) and its count checks, and `filter -S`.
`query` parses only the columns its format and filter need (`max_unpack`), so a gVCF block before a region overlaps it
only when END or an INFO tag is printed or tested; every text VCF opened by name gets the contigs its index names
(`vcf_hdr_read`); `sort` aborts like bcftools 1.25 on a position past 2^31 (row 22, bcftools#2043, fixed in develop). Found on the way, drafts only: bcftools query wraps positions past 2^31 (`kputw`), and `filter -S` on a
record without GT writes the previous record's buffer or aborts (`findings/upstream/bcftools/`).

## Next

Slice 5: `mpileup`/`call` (bit-exact floating point: FMA and `log` must match clang's on each platform). Then CRAM
and minibwa.
