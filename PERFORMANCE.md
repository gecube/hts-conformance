# Performance

The ports against samtools 1.25 by `spec/perf.tsv`: ratios to samtools in the same run (wall time, CPU, peak RSS). The
budgets and how the numbers are taken are in README.md (Performance). The tables between the `bench:` markers are
written by `python3 -I harness/bench.py --write-md`.

## Status (13 Dec 2026)

**The authoritative run is pending.** It needs the performance set on an idle machine, and this machine is busy with
slice 4 (VCF/BCF and bcftools); it will be run, and the baseline recorded, when slice 4 is finished. Until then the
numbers below come from runs on a loaded machine (load average 3 to 12): samtools and the port ran back to back under
the same load, so the ratios are indicative, the absolute times are not.

## Changes made for the budgets

### samtools-go

| What | Before | After | Change |
|---|---|---|---|
| BGZF inflate, aligner-like data (perf set) | 590-610 MB/s | 1,480 MB/s | Own raw-DEFLATE decoder for whole BGZF blocks (`internal/hts/inflate.go`), after libdeflate's design: 64-bit bit buffer refilled 8 bytes at a time, one table lookup per symbol with base, extra bits and length in the entry, entries that hold two literals, tables grown by doubling, word-wise match copies. libdeflate does about 2,300 MB/s on the same blocks. |
| BGZF inflate, synth/big.bam (random bases and qualities) | 265 MB/s | 720 MB/s | The same; libdeflate about 880 MB/s with I/O. |
| `view -c`, perf set, one thread (CPU) | 3.2x samtools | 1.7x | The decoder. |
| BAM output (default level) | klauspost level 7 | level 6 | Level 7 (lazy matching) costs 3x level 6 for 0.1% smaller output. Level 6 is about 2x faster than htslib's libdeflate level 7 and writes files about 2% larger (39.5% vs 38.8% of the uncompressed BAM). |
| `sort`, 960k reads (CPU / peak RSS) | 1.55x / 844 MB | 0.66x / 834 MB (samtools 459 MB) | Stable LSD radix sort for coordinate order, as samtools' ks_radixsort (was a rotate-based stable merge sort), the level above, and the collector at 20% instead of 100% so the heap stays near the block. At `-@ 4`: 759 MB against 467 MB. |
| `import`, 480k pairs (CPU) | 1.70x | 0.58x | Compression level. |
| `view -e`, 1M reads (CPU) | 2.58x | 1.45x | The expression evaluator's per-frame values are reused instead of allocated for every record, and `strtod` no longer lower-cases the rest of the expression on every number. |
| `cat` peak RSS (1M-read lanes) | 190 MB | 15 MB (on the perf set's 690 MB of lanes) | Raw blocks are copied a megabyte at a time, holding back the last 28 bytes, as bam_cat does; the whole file was read into memory. `reheader` uses the same copy. |

### samtools-rs

| What | Before | After | Change |
|---|---|---|---|
| `cat` peak RSS (1M-read lanes) | 261 MB | 3.6 MB (perf set) | As in go. |
| `faidx -r FILE -o OUT` | not supported | supported | `-o` with regions writes the regions to the file, as samtools does (BGZF output still is not supported). |
| `faidx` peak RSS, 20,000 regions of a 150 Mb FASTA | 155 MB | 4.5 MB (samtools 2.5 MB) | An uncompressed FASTA is read region by region (pread) instead of whole; output is written region by region. |

Everything else in rs measured within its budget in the indicative run below: it is at C's speed, and faster than
samtools where noodles' code does less work (`sort`, `fixmate`, `markdup`, `import`: 0.7-0.85x).

## First run over all rows

The first run over every row (normal corpus, `--set ci --force --reps 1 --threads 1,4`, busy machine, the go decoder
already in) found these over budget: go `view -h` (1.50x wall at one thread), `view -e` (2.1x wall, 2.6x CPU), `sort`
(1.6x, and 1,024 MB against 444 MB at `-@ 4`), `merge -@ 4` (2.1x wall), `import` (1.7x), `cat` peak RSS in both
ports, and rs `faidx -o` with regions (unsupported, exit 1). All of them are addressed above; re-timed the same way,
go `merge` is now 1.2x at one thread and 1.15x wall at `-@ 4`, go `view -h` on the perf set 1.4x CPU.

<!-- bench:ci:begin -->
(pending: the authoritative run)
<!-- bench:ci:end -->

<!-- bench:perf:begin -->
(pending: the authoritative run)
<!-- bench:perf:end -->
