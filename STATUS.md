# Status (15 December 2026, slices 1 to 6)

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

67 cases over 830 VCF/BCF inputs (every upstream htslib/bcftools test VCF/BCF the oracle reads, plus synthetic files from
`corpus/synth_vcf.py`; indexed copies; concat pairs; damaged files), 34,371 comparisons. The oracle against itself:
34,371/34,371. Since 859bc05: the output type follows the file's extension as set_wmode has it (`bv_ext_*`: .bcf, .vcf,
.vcf.gz/.bgz win over -O; a level is an error only for uncompressed BCF), and a #CHROM line ending in FORMAT with no
sample is refused (`vcfbad/format_no_samples.vcf`); rs passes both, go has not been run against them yet. GenACGT's own bcftools calls (PipelineExport, ClinVar, Haplogroups, PharmCAT, PersonSplit, ExportSheet)
come first; `mpileup`/`call` are slice 5. `convert --gvcf2vcf` has its `g2v_*` cases, and `consensus` its `cons_*` cases
(GenACGT's mitochondrion call `consensus -f ref.fa [-m thin.bed] -o chrM.fa chrM.vcf.gz` and every option, on
`corpus/gen.sh consensus`'s chrM: 67 cases comparing stdout, stderr, the exit status and the files written; the oracle
against itself 67/67, rs 67/67).

| Port | Slice 4 | Not matching |
|---|---|---|
| go | 33,929/33,935 (the 6 others known: `spec/known.tsv`, rows 20–21), before 859bc05 | — |
| rs | 34,365/34,371 (the same 6 known) | — |

Full run of slices 1–4 for both ports in one run (13 December, macOS): rs and go each 104,729/104,744, the 15 others
known (9 in slice 3, 6 in slice 4); slice 1 19,577, slice 2 25,453, slice 3 25,770/25,779, slice 4 33,929/33,935.

rs: `src/vcf/` follows the same design (records as BCF-typed blocks, ports of `vcf_parse`/`vcf_format`, the CSI/TBI
builder with `hts_adjust_csi_settings`, BGZF read in the module so virtual offsets match `bgzf_tell`, filter.c and the
synced reader's regions/targets), one binary under two names chosen by argv[0], and an hFILE-like output buffer so
that `error()` exits lose the same buffered output htslib loses. noodles-vcf/bcf are not used: htslib's exact typing,
dummy header lines and error codes are not theirs, and noodles' BCF indexer cannot hold long contigs
(`findings/noodles-bcf-index-long-contig.md`, filed as noodles#538).

go: `cmd/bcftools` over `internal/vcf`, a port of htslib's vcf.c (header dictionaries and IDX, VCF parse into BCF-typed
shared/indiv blocks, vcf_format, BCF read/write, get_rlen, tbx_parse1, CSI/TBI building), the synced reader's region and
target handling and its exit codes, a subset of filter.c expressions (columns, INFO/FORMAT tags, TYPE, GT classes,
`&`/`&&`, computed AC/AN/AF), convert.c's lazy tag checks, allele trimming (`-a`) with AC/AN recalculation,
htslib's local-allele branch of `bcf_remove_allele_set` (LAA, Number=LA/LR/LG) and its count checks, and `filter -S`.
`query` parses only the columns its format and filter need (`max_unpack`), so a gVCF block before a region overlaps it
only when END or an INFO tag is printed or tested; every text VCF opened by name gets the contigs its index names
(`vcf_hdr_read`); `sort` aborts like bcftools 1.25 on a position past 2^31 (row 22, bcftools#2043, fixed in develop). Found on the way and filed: bcftools#2629 (query wraps positions past 2^31, `kputw`) and bcftools#2630 (`filter -S` on a
record without GT writes the previous record's buffer or aborts).

## Slice 5: bcftools mpileup and call

19 cases with GenACGT's own arguments (PipelineExport's gVCF and chip steps, ClinVar, AlphaMissense, PersonSplit's Y,
Haplogroups' mitochondrion): mpileup alone (`-I`, `-q/-Q/-d`, `-B`, `-R` with `-G`, `-r`, `-a AD` and
`FORMAT/AD,FORMAT/DP`, `-B -C 50 -d 10000`) and the pipelines into call (`--gvcf 1,4,10` with a ploidy file and `-S`
for a male and a female, `-v`, the panel's `-R ... | call | query`, `-mv -V indels` with `--ploidy GRCh38` or a ploidy
file, `-m -v --ploidy 2`). Inputs (`mp`, 16): bcftools' own mpileup test BAMs with their references, and
`corpus/synth_mp.py`'s sample, male and female, on a small genome (and both again with the reference bgzipped,
`synth.fa.gz` with its `.fai` and `.gzi`) with planted SNVs, MNPs and left-aligned indels,
haploid X outside a PAR and Y, chrM at 600x, low- and no-coverage stretches, two read groups, overlapping mates,
adapter read-through, duplicates, secondary/supplementary/QC-failed records. GenACGT's helper files are written per run
by the harness (`{gx_rg}`, `{gx_samples_m|f}`, `{gx_sm_m}`, `{gx_ploidy}`, `{gx_sites}`). The nine pipelines again as
`fuse_*`: the oracle runs the pipe, a port its one-process `bcftools mpileup-call <mpileup args> -- <call args>`
(`fuse_args`), and the exit codes are compared as one process gives them (`fuse_code`). 820 comparisons; the oracle
against itself 820/820.

| Port | Slice 5 | Not matching |
|---|---|---|
| rs | 820/820, and 820/820 with `SAMTOOLS_RS_ACCEL=all` (NEON BAQ, the gVCF fast path in `mpileup-call`) | — |
| go | not ported | — |

rs: `src/vcf/` `mpileup.rs` (options, samples, regions, the BAM index iterator, records), `plp.rs` (htslib's pileup
engine with the overlapping-mate quality tweak and the depth cut), `baq.rs` (probaln_glocal, sam_prob_realn,
sam_cap_mapq and the partial-BAQ rules), `b2b.rs`/`b2b_indel.rs` (errmod, the SNP and classic indel models, the
Mann-Whitney bias scores, VDB, SGB, find_STR), and `call.rs`/`mcall.rs`/`gvcf.rs`/`ploidy.rs` (the multiallelic caller,
gVCF blocks, ploidy files and presets, `-C alleles -T`). Floating point is the oracle's bit for bit: C's float and double
types kept, every fused multiply-add taken from the disassembled oracle objects (clang fuses `a*b+c` within one
expression only; Rust never fuses on its own), libm's `log`/`exp`, and `__exp10` where clang turned `pow(10, x)` into it
(one ulp apart from `pow` at PL 4). Checked beyond the cases: mcall's internal likelihoods and QUAL bits on 6.8M records
against the oracle's own `mcall.o`, BAQ (q and state) on 200,000 reads against libhts. The fused sites are Apple
arm64's; elsewhere the port multiplies and adds separately, as gcc's x86-64 oracle in CI does (unverified there until
CI runs it). Reproduced on the way: indel lines carry the BQBZ/MQSBZ of the last SNP site with an alternate allele
(bcf_call_combine only computes them for SNPs), and SEQ-less reads take their qualities from mplp_func's `_Q`
placeholder tag.

On x86-64 (the Linux CI) bcftools 1.25 itself computes BAQ differently from arm64. When the overlapping-mate tweak
leaves 15 or more quality-0 bases in a homopolymer, a row of probaln_glocal's forward matrix is exactly 0 and Pr1 is
NaN. `(int)(Pr1 + .499)` of NaN is INT_MIN on x86-64 (cvttsd2si) and sam_prob_realn takes it for a failure, so that
read keeps its qualities; on arm64 (fcvtzs) it is 0 and BAQ is applied from NaN, setting the read's qualities to 0.
htslib develop is the same; htslib PR #2222 makes it INT_MIN on both. The port follows the CPU it is built for
(samtools-rs 0ca47a7). The proof and the repro: `findings/upstream/htslib/baq-nan-arm64/`.

## Slice 6: CRAM input

GenACGT reads a lab's CRAM: `collate | fastq` to align it again, and `view`, `index`, `idxstats`, `flagstat`,
`quickcheck`, `mpileup`/`call` on it directly. 29 cases: those, and `sort`, `fixmate` and `markdup` on CRAM. Inputs:
htslib's own CRAM test SAMs (`test/X#Y.sam` with `X.fa`) written by the oracle as CRAM 2.1, 3.0, 3.1 and 3.1 archive
(ce#1000 also fast and small), 3.0 with several slices and containers, with `embed_ref=1` and with `no_ref=1`;
htslib's multi-ref data (1,000 @SQ) with each `multi_seq_per_slice`; slice 3's BAMs as CRAM 3.1 without a reference
and slice 5's with theirs, indexed. The harness points REF_PATH and REF_CACHE at an empty directory, so neither side
can fetch a reference from EBI's server. 5,534 comparisons; the oracle against itself 5,534/5,534.

CRAMs whose file definition or header container is damaged (`cramhdr_*`, 29 cases on 26 derived inputs, 754
comparisons; the oracle against itself 754/754) are held to samtools' output with errno EINVAL as htslib#2240
proposes (KNOWN_DISCREPANCIES.md row 23). rs: 754/754 on 16 Dec 2026.

| Port | Slice 6 | Not matching |
|---|---|---|
| rs | 5,534/5,534 | — |
| go | not ported | — |

rs: `src/cram/`, htslib's cram_io.c, cram_decode.c, cram_codecs.c and cram_index.c ported (the required fields and
their data-series dependencies, MD/NM regeneration, generated read names, multi-ref and embedded-reference slices,
the slice MD5 check, the .crai byte-identical to `samtools index`, region queries), and htscodecs' decoders, scalar
(rANS 4x8 and Nx16 with its transforms, the adaptive arithmetic coder, fqzcomp, tok3). No new crates: noodles-cram keeps
fqzcomp and the name tokenizer crate-private, and its record decoding has noodles#529. bzip2 blocks go through the
platform's libbz2, as the oracle's do; LZMA blocks are refused (the oracle is built without lzma). The reference is
looked up in htslib's order (`-T`/`reference=`, the @SQ M5 in REF_CACHE and local REF_PATH directories, the @SQ UR
file), never over the network, and REF_CACHE is never written. reheader refuses CRAM input, and merge did up to samtools-rs 0.2.4
(`cram_merge_*`, 22 cases). Speed on
`mp_synth_M.v31.cram` (207k reads), port against samtools: `view -c` 16 against 18 ms, `view -u` 145 against 112 ms
(htslib decodes rANS 32x16 with NEON), `bcftools mpileup -f` 1.28 against 1.32 s.

CRAM output (`cramout_*`, 30 cases): GenACGT's `view -@ T -O cram,version=3.1 -T REF --output-fmt-option embed_ref=1`,
from a file and from `reheader` on stdin, with `--write-index`; CRAM 3.0 and the default version, `-C`, a `.cram` name,
standard output, `-t`, `embed_ref=0`, `no_ref`, slices and containers, `multi_seq_per_slice`, `level`, `fast`/`normal`,
`use_tok`, `use_rans`; a missing reference (the open fails); and `import -O cram` from pairs (GenACGT's unmapped CRAM).
On mp (slice 5's BAMs and references; mpileup.1-4 fail on their @SQ M5, stderr compared) and fqpair. `files_bytes`
without threads and at `-@ 1` (htslib's output is the same at 0 and 1); at `-@ 4` htslib's compression trials race
over the metrics the containers share, its bytes change from run to run, and the CRAM is compared decoded, its .crai
as the oracle's index of the port's file (`dir_diff`). `markdup` writing CRAM (`cramout_markdup*`: `-O cram`, a
`.cram` name, `--write-index` with NAME.crai or an ##idx## name, CRAM 3.0; on the md BAMs without a reference, and
GenACGT's `collate | fixmate | sort | markdup` into CRAM 3.1 with `embed_ref=1` on the synthetic samples with theirs).
`also_*`: samtools-rs's `markdup --rs-also-output FILE [--rs-also-output-fmt FMT]` (rs- options samtools refuses)
writing a second output in the same run, held to two oracle runs, the command as it is and the command with `-O FMT`
into FILE (`also_args`), every file of both byte for byte: CRAM by name and with options, BAM with its own index at
`-@ 2`, and GenACGT's last step with the BAM's index and a CRAM 3.1 archive with `embed_ref=1`. `sort` likewise
(`cramout_sort*`: `-O cram`, a `.cram` name, `--write-index`, through temporary files with `-m 1M`, and GenACGT's pipe;
`also_sort_*`: CRAM by name, BAM with its index at `-@ 2` through temporary files, GenACGT's last step when no
duplicates are marked; on the name-grouped pairs and the synthetic samples). 852 comparisons; the oracle against
itself 852/852, rs 852/852 (its bytes are the unthreaded ones at any `-@`).

`samtools cat` of CRAM (`cramcat_*`, 41 cases; 21 December 2026): GenACGT joins a build's CRAM written in pieces side
by side (`cat -o OUT PIECE...`). samtools' cram_cat copies each input's containers through htslib, writing container
headers and blocks again from their fields (block CRC32s computed again, not checked; a multi-reference container's
start and span 0; the record counters as each piece has them), drops the EOF containers and writes one at the end; the
header is the first input's (or -h's) with the others' @RG lines, and an input whose only @RG is not the output's
first has RG renumbered in every compression header (cram_transcode_rg, which decodes the header and encodes it again:
RR=0 and RN=0 are not kept, so a `no_ref` piece's RR=0 is dropped). On every corpus CRAM (2.1, 3.0, 3.1, archive,
several slices, embedded or no reference, multi-reference; crammp and crampe) twice, alone with stderr (the warnings
about @SQ lines without M5), from stdin and a pipe, to stdout, with `-h`; cut at a container boundary (htslib's warning
at the close) and inside one; and on `corpus/gen.sh catcram`'s pieces (`{data}/catcram`, not in the manifest): synth_M
by contigs as CRAM 3.1 and 3.0, `-b`, `--no-PG`, `-h`, `level=9`, a `version=` the inputs' version replaces,
`--write-index` and `-f` (no effect), pieces with other @RG lines (renumbered: one RG each, both orders, with a
two-RG piece, reads without RG, `no_ref`); errors: versions that differ, BAM and CRAM mixed, a missing input (first or
not), an output that cannot be opened, a malformed `version=`, same-size @RG lists in another order (also against
`-h`), an RG that is no constant ("Cannot change RG number"). `files_bytes` for the outputs, `files_err` for stderr.
`-r`, `-p`, `-q` came later (catreg, below). Slice 2 gained
`cat_e_missing*` (a missing BAM input, with htslib's line and the errno text), `cat_ignored_opts` (the options bam_cat
takes and ignores) and two usage cases (`--threads`, a bad `--output-fmt-option`). 1,507 comparisons in slice 6 and 816 in slice 2; the oracle against itself 2,328/2,328 on
them and the cat cases before; rs (branch cat-cram) 2,328/2,328, slices 2 and 6 in full 32,089/32,089 and
11,698/11,698; samtools-rs main passes 1 of the 1,507 (a BAM first input) and none of the 816.

An index older than its file (`stale_*`, 33 cases, and `bindex_*_names`, 5; 22 December 2026): htslib's hts_idx_load3
warns "[W::hts_idx_load3] The index file is older than the data file: INDEX" when the index's st_mtime, in whole
seconds, is before the file's, for an index it was given or found (sam_index_load*, tbx_index_load2,
bcf_index_load2), not for vcf_hdr_read's silent lookup and never for a CRAM's .crai. The corpus met it by accident: its
consensus part cloned mt.vcf.gz.csi for mt_noeof.vcf.gz (a clone keeps the time), so when a second passed between
the two, `cons_err_noeof` got the warning from the oracle; the CI corpus cache of d10bbe6 kept that, and main's macOS
shard 1/4 failed. The clone is now touched. `corpus/gen.sh staleidx` builds `{data}/staleidx` (not in the manifest):
synth/small.bam with an old .bai, with one named FILE-minus-extension.bai, with an old .csi beside a fresh .bai and
the other way round (htslib looks for FILE.csi first); a BGZF SAM, mp/synth_M.bam and a CRAM 3.0 with old indexes;
the consensus VCF with an old .csi, an old .tbi, an old .csi beside a fresh .tbi and the other way round, and the BCF
with an old .csi; every old index dated 1 January 2000. The cases: view with regions, `-M`, `-M -L`, `-L` alone and no
region (no index, no warning), `--verbosity 2`; idxstats, `-X`, and a SAM.gz (the slow method, no index); coverage,
samtools mpileup (`-r`, `-X`) and bcftools mpileup on BAM; bcftools view and query with `-r` (and view without, whose
header lookup is silent), index `-n` and `-s`, consensus on VCF and BCF. `bindex_*_names`: `index -n`/`-a` on a BCF
read no header ("Warning: cannot determine contig names given the .csi index alone", contigs "n/a" with length "."),
`-a` on a VCF names contigs from the index but gives no length; `-s` reads the header. The oracle against itself
38/38; samtools-rs 0.2.0 passes 11 of the 38 (those without the warning, and `index -s`).

samtools cat `-r`, `-p`, `-q`, `-f` of CRAM (`catreg_*`, 77 cases; 22 December 2026; GenACGT cuts chrY and chrM from a
build's CRAM on T2T): the input's .crai gives the region's first and last container (cram_index_extents), the
containers between are copied, and one only partly inside a `chr:beg-end` region is decoded and the region's records
encoded again through the output (cram_filter_container, then cram_flush: a container of their own), or copied whole
with `-f`; a multi-reference container holding only the region's reference, the whole reference asked for, is copied
whole. `corpus/gen.sh catreg` builds `{data}/catreg` (not in the manifest), sorted and indexed CRAM in small
containers: synth_M as 3.1 and 3.0 (containers of 1,000), with 2,500 unmapped reads at the end, every container
multi-reference (multi_seq_per_slice=1, the last ones unmapped only), 1,600 reads over 40 small contigs in containers
of 200 (htslib turns multi-reference on by itself), chrX with one @RG under two names, a copy without an index. The
cases: whole contigs and ranges (one base, open end, from a position, thousands separators, past a contig's end, the
last bases, a range that ends where a container starts), "*", ".", two inputs, the multi-reference files, `#:A-B`
(one, backwards, open, blanks, too many, malformed), `-p N/M` with and without `-r` (without it htslib takes the first
container as the whole range: `1/M` copies the file, `2/M` writes nothing and stops with success) and its malformed and
zero forms, `-p` with @RG renumbering; `-q` alone and with regions; errors: an unknown contig, "*" without unmapped
reads, a region with @RG renumbering, no index, a missing input (stdin, which has no index, only by hand: a `once`
case's stdin is /dev/null); output options (`level=9`, a `version=`), `-h`,
`-o -`, and a BAM input (bam_cat ignores the options). `files_bytes` for the CRAM byte for byte (`files_err` decodes
CRAM), with `_err` twins for stderr. The oracle against itself 77/77; samtools-rs 0.2.1 passes 1 of the 77 (the BAM
input), its branch cat-cram-region 77/77 and slice 6 in full 11,776/11,776.

## Slice 7: minibwa

GenACGT indexes a reference once with `minibwa index REF REF` (`-l`, bwtgen's builder in blocks, below 64 GB) and aligns
with `minibwa map -t N -Y [-K 50m] -R RG [-H kit card] REF R1 R2`, or pairs from one stream on stdin. The oracle is
minibwa at r429 (master 18bd00a, no tag yet), built as GenACGT builds it (`make omp=0`, bwtgen and mimalloc in). 17
cases: `index` with the default builder, with `-l`, and with `-l -b 200k` (several blocks); `map` with no options and
with GenACGT's (`-t 4`, `-Y`, `-R`, `-H` file and string, `-K 50m` and `-K 2m`), paired files, single-end and long
reads, interleaved stdin, malformed read files; the usage texts (`minibwa`, `--help`, `map` without operands,
`map --help`, `map -h`), stdout, stderr and exit status compared, `map`'s with the port's speed and memory options
after r429's lines (KNOWN_DISCREPANCIES.md row 25). Version output is left out, as samtools' is: a port names
itself there (GenACGT reads `minibwa version`), and keeps r429's VN in the SAM @PG line. Inputs (`corpus/gen.sh slice7`, mb/): `synth_mb.py`'s
2.4 Mb genome (Alu- and L1-like families at 2-20% divergence, an alpha-satellite-like array, STRs, AT- and GC-rich
stretches, a segmental duplication, an X-transposed block on Y, N gaps, IUPAC codes, soft-masked repeats, contigs
shorter than a read), read from a diploid male sample with SNVs, indels and 48 SVs (deletions, inversions, insertions,
tandem duplications, translocations): 150, 100 and 250 bp pairs with binned qualities, adapter read-through, N bases,
duplicates and unmappable contamination, trimmed pairs, FASTA pairs, single-end, interleaved (same names and /1 /2),
accurate long reads; minibwa's own chrM test data; references an indexer can trip on (one base, all N, IUPAC only,
lowercase, an empty contig, duplicate names, CRLF, no header, empty, 3,000 contigs). Six `fuse_mb_*` cases hold the
port's own BAM output (`map --rs-fixmate --rs-output-fmt bam,level=N`, rs- options r429 refuses) to the chain it stands
for, `minibwa map | samtools fixmate -m -u - - | samtools view -O bam,level=N -`, which the oracle runs
(`fuse_mb_args`): paired at `-t 1` and `-t 4` (the port's two ways of making the records), with `-K 50m` and `-H`,
single-end, interleaved stdin, fixmate's uncompressed BAM on stdout, and view without fixmate; compared decoded, the
@PG lines aside (`out_bam_nopg`). 106 comparisons; the oracle against itself 106/106. The index is the BWT and sampled suffix array of the sequence, so the default builder, `-l` and `-l -b`
write the same bytes; and minibwa built for x86-64 (SSE4.2, run under Rosetta 2) writes the same index and the same SAM
as arm64 (NEON) on these inputs.

| Port | Slice 7 | Not matching |
|---|---|---|
| rs | 106/106 | — |
| go | not ported | — |

rs: `src/minibwa/`, a third binary, its modules one for one with minibwa's C files (NOTES.md in samtools-rs). ksw2 is
written once against a 128-bit vector type, NEON on arm64 and SSE4.1 on x86-64 (detected at run time) with a scalar
fallback, each block computed as the C computes it, the C's prefetches kept; the multiply-adds Apple clang fused in the
C are fused on arm64 and none on x86-64, as there. The default index builder is libsais ported (Apache-2.0); `-l` is a
blockwise BWT merge of its own (bwtgen is GPL), writing the same bytes as the C's `-l`, faster and in less memory.
Checked beyond the cases, byte for byte against the C: `index` on 216 small synthetic FASTAs and on 60, 120 and 200 Mb
genomes; `map` with 1M pairs on the 200 Mb genome and 300k pairs on the 120 Mb one (GenACGT's arguments, `-K 50m`,
`-K 2m`, single-end, `-t 1/2/8`), and new read sets of every kind on the corpus genome. Speed, alternating runs, medians
(wall / CPU / peak RSS), on an Apple M4 Pro:

```
                                          minibwa r429             port
index, 200 Mb genome                      11.9s / 11.5s / 2.3G     11.2s / 11.0s / 2.3G
index -l, 200 Mb genome                   116s / 116s / 560M       100s / 103s / 518M
map -t 8 -Y -R, 1M pairs on 200 Mb        4.39s / 30.6s / 1.67G    4.22s / 29.7s / 1.52G
map -t 1 -Y -R, the same                  29.9s / 29.8s / 1.09G    29.4s / 29.3s / 1.07G
map -t 8 -Y -R, 300k pairs on 120 Mb      8.16s / 59.5s / 2.83G    7.89s / 59.2s / 2.30G
map -t 1 -Y -R, the same                  57.9s / 57.7s / 2.59G    57.3s / 57.2s / 2.23G
```

The port refuses `map --meth`, `-f` (PAF), `--chain-only`, `index --meth` and the subcommands other than `index`, `map`
and `version`. Reproduced as the C has them (found on the way): `index -l` on a genome under 8 bases or of 9 fails
(exit 1 or SIGSEGV) after writing the .l2b; three reads in a row with one name abort (map-main.c:144); an unreadable read
file exits 0 with the SAM header written; of several `-H`, only the last counts; `--kalloc` without a value crashes.

## Inputs without their EOF block (15 December 2026)

htslib warns "EOF marker is absent" from three places, and samtools 1.25 prints each in its own circumstances:
`[W::bam_hdr_read] ... probably truncated` when a BAM that can seek (stdin redirected from a file too) lacks the
28-byte EOF block, once per header read, whatever the command (quickcheck sets hts_verbose 0 and prints none);
`[W::bgzf_read_block] ... may be truncated` when that check could not look (a pipe) and the data ends after a block
that was not empty, so not after `view -H` (the same for BGZF text, a BGZF FASTA being indexed, and bcftools commands
that do not open through the synced reader, which checks first with its own warning); `[W::hts_close] ... probably
truncated` when the reading of a CRAM stopped at the end of the file without the EOF container, from a pipe too and
after a region query that read to the end, but with `-@` only when not even the first container could be read
(htslib#2251; rs warns as without threads, KNOWN_DISCREPANCIES.md row 29). The corpus has `noeof/` (synth/small.bam,
a header-only BAM, small.bam ending in an empty block that is
not the EOF block, mp/synth_M.bam; each indexed as cut) and `cram/noeof/` (ce#1000 cut at a container boundary,
without its EOF container in CRAM 3.0 and 2.1, and with its header only), from `corpus/gen.sh eof`. 126 cases compare
stderr (`files_err`, which now also compares stdout and stderr when both sides fail alike, quickcheck's report), and
`<|{in}` feeds an input through a pipe: 64 in slice 1 (`eof_*`: view, view -c, `-@ 4`, stdin, pipe, pipe with
threads, `view -H` from a pipe, regions, flagstat, index, idxstats, quickcheck), 1 in slice 5 (mpileup), 61 in slice 6
(`cram_eof_*`: the same and collate | fastq, threads, mpileup). The oracle against itself: 126/126.

| Port | Slice 1 | Slice 5 | Slice 6 | Before |
|---|---|---|---|---|
| rs | 64/64 | 1/1 | 61/61 | 27/126: no warning at all |
| go | 64/64 | not ported | not ported | 54/64: no warning from a pipe, and one in quickcheck |

## SAM text input (15 December 2026)

samtools reads SAM wherever it reads BAM: plain, gzip or BGZF, from a file, stdin or a pipe. `corpus/gen.sh sam` writes
sam/ from existing BAMs with the oracle: every sorted/ BAM and synth/small.bam as plain SAM (394 with
synth/unsorted.bam) and as BGZF SAM (393, 392 indexed: `samtools index` on BGZF SAM writes a .bai whose offsets point
into the compressed text), the mp/ BAMs as indexed BGZF SAM with their reference (17), and malformed SAM (5: records
without a header where @SQ is needed, a bad POS in the 4th record, plain and BGZF, a one-letter header key, an unknown
header type). 41 cases, 14,976 runs: slice 1 22 cases / 10,903 runs (view, regions, `-@`, stdin, pipe; index, idxstats,
flagstat, quickcheck; the malformed set with stderr compared), slice 2 16 / 3,965 (sort, merge, and sort's SAM output
`-O sam`, `-O sam.gz`, `-o x.sam[.gz]`, and its "[bam_sort_core] merging from N files and M in-memory blocks..." line,
from BAM input too), slice 5 3 / 108 (mpileup, with regions). The oracle against itself: 14,976/14,976.

htslib details the cases hold to: the header is read by peeking at the next line, so the first record is parsed like
the others ("Parse error at line N"), but in a file with no header it was read already and fails with no warning; any
`-@` on a SAM input switches to multithreaded parsing in 240,000-byte chunks, where a bad line loses its whole chunk
without a warning and view then reports `error closing "...": -5`. `samtools index -@` on BGZF SAM writes offsets that
change from run to run (the threaded reader runs ahead of bgzf_tell), so no case indexes SAM with threads. merge on a
malformed SAM exits without closing its output (what reaches the file depends on htslib's buffers), so no case has it.

| Port | Slice 1 | Slice 2 | Slice 5 | All slices |
|---|---|---|---|---|
| rs | 10,903/10,903 | 3,965/3,965 | 108/108 | 126,696/126,711 (15 known) |
| go | 21/10,903 | 10/3,965 | not ported | slices 1–4: 105,032/120,112; besides the 228 known, every SAM case and the sort messages |

## Next

The Go port's SAM input (slices 1 and 2) and the sort messages.

The Go port's slices 5 to 7.
