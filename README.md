# hts-conformance

A differential harness that holds re-implementations of samtools to samtools' own behaviour, command by command, and
the record of what it turned up in the libraries they are built on (noodles, bíogo/hts) and in htslib and samtools.

It was built for two experimental ports of samtools 1.25:

- [samtools-rs](https://github.com/gecube/samtools-rs): Rust, over noodles.
- [samtools-go](https://github.com/gecube/samtools-go): Go. It started on bíogo/hts and now uses only
  klauspost/compress.

Any other samtools-compatible binary can be tested the same way with `--impl NAME=PATH`.

| Path | What |
|---|---|
| `spec/commands.tsv` | The contract: each command the harness runs, on which inputs, and how the output is compared (stdout bytes, decoded BAM, index bytes, files written, peak memory). The flags come from the calls GenACGT makes. |
| `oracle/build.sh` | Builds the reference: htslib, samtools and bcftools 1.25 with libdeflate 1.27, SHA-256 checked, into `oracle/prefix`. |
| `corpus/gen.sh` | Builds the corpus in `corpus/data` (about 400 MB). It contains htslib's and samtools' own test files as BAM, both as given and sorted and indexed, synthetic BAMs (`synth.py`, up to 1M reads) and damaged files. |
| `harness/diff.py` | Runs each case on the oracle and on the implementations and compares them. |
| `spec/perf.tsv` | The performance contract: the benchmarks (slices 1-3, at `-@` 1, 4 and 8), their inputs, and each port's budget as a ratio to samtools (see Performance below). |
| `corpus/gen.sh --perf` | Builds the performance set in `corpus/perf` (3.7 GB, about 2 minutes): 5M aligner-like read pairs (`synth_perf.py`) as written, sorted, markdup-ready, split by lane and as FASTQ, and a 150 Mb reference with 200,000 regions. |
| `harness/bench.py` | Runs `spec/perf.tsv` on the oracle and the ports, interleaved, and checks the budgets: wall time, CPU and peak RSS. It refuses to run on a busy machine. |
| `PERFORMANCE.md` | The latest benchmark tables. |
| `probes/` | Small readers over noodles and bíogo/hts that map what each library reads correctly against htslib (`findings/GAPS.md`). |
| `findings/` | One file per divergence of noodles or bíogo/hts from htslib: minimal input, expected, actual, verdict. |
| `findings/upstream/` | The issues as filed upstream, with reproducers and patches. `FILED.md` in each folder maps each draft to its issue. |
| `KNOWN_DISCREPANCIES.md` | The divergences not filed upstream (allowed by the spec, already known, or caused by the platform), how the ports handle each, and the list of what was filed. |
| `STATUS.md` | Results per slice and speed. |

## Running

```sh
oracle/build.sh && corpus/gen.sh
python3 -I harness/diff.py --impl self=oracle/prefix/bin/samtools   # the oracle against itself first
python3 -I harness/diff.py --impl rs,go                             # all cases, both ports
python3 -I harness/diff.py --impl go --case view_h --file synth      # a subset
python3 -I harness/diff.py --impl mine=/path/to/samtools --slice 1   # any other implementation
corpus/gen.sh --perf && python3 -I harness/bench.py --write-md   # performance, on an idle machine
```

The ports are looked up in sibling checkouts, `../samtools-rs/target/release/samtools` and
`../samtools-go/bin/samtools`. `SAMTOOLS_RS` and `SAMTOOLS_GO` override those paths. Failures go to
`harness/out/failures/<impl>/<case>/`, one file per input with the command, the exit codes and a diff.

The expected output is samtools' output on the platform the harness runs on, with the oracle built there. macOS is the
reference platform. samtools prints float tags with libc's `%g`, and macOS libc differs from glibc on exact ties
(`KNOWN_DISCREPANCIES.md`, row 13); both ports follow the libc of the platform they run on.

`oracle/build.sh` and `corpus/gen.sh` run on macOS and on Linux (zsh, a C compiler, zlib and bzip2 headers).

## Performance

A port has to be as usable as samtools, so speed and memory are part of the contract, not an afterthought.
`spec/perf.tsv` lists the benchmarks and `harness/bench.py` runs them. Each one runs on samtools and on the ports in the
same run, on the same machine, interleaved, and the ports are judged by ratios to samtools: wall time, CPU time (user +
sys) and peak RSS, medians of five runs. Ratios cancel most of the machine's speed, so the budgets hold on any machine;
the absolute numbers are in `PERFORMANCE.md`.

| Port | Wall | CPU | Peak RSS | Why |
|---|---|---|---|---|
| rs | 1.10x | 1.10x | 2x + 64 MiB | It decompresses and compresses with libdeflate, as htslib does, and formats numbers through libc: it should run at C's speed, and 10% covers noise and small differences of structure. |
| go | 1.50x | 2.00x | 2x + 64 MiB | Pure Go (no cgo): its inflate, deflate and CRC are portable code against libdeflate's tuned C, with bounds checks and a garbage collector. Threads can win back wall time but not CPU, hence the looser CPU budget. |

Peak RSS gets the same allowance as the memory-bounded sort cases of the conformance spec: twice samtools' plus 64 MiB
for a runtime and its collector. Wall time and CPU are not judged when samtools takes less than 0.25 s: process start-up
and timer resolution decide such ratios.

A row over budget is not hidden. With a baseline recorded (`spec/perf-baseline-<set>-<platform>.json`, written by
`--update-baseline`), a row over budget but within 10% of its baseline is a known gap (`gap`), and one that got worse is
a regression (`regress`); both are listed in `PERFORMANCE.md` until fixed. Without a baseline every miss is `over`.
`bench.py` exits non-zero on `over`, `regress` and on an exit status that differs from samtools'.

The authoritative numbers come from the performance set (`corpus/gen.sh --perf`: 10M reads, long enough that `-@ 8`
runs take seconds) on an idle machine. `bench.py` refuses to start while the load average is above 2 or a heavy process
runs (the harness, compilers, another samtools), waits before each row until that is so again, and marks rows that such
a process overlapped. With `HTS_BENCH_LOCK` set it holds that file while it measures, so that other work on the machine
can wait for it.

## CI

`.github/workflows/conformance.yml` runs the oracle against itself and then both ports' main against the oracle, on
macOS (arm64) and on Linux (x86-64), each against an oracle built there. Every run takes every input, the 1M-read BAM
and its lanes included, split between parallel jobs with `diff.py --shard I/N` (four on macOS, two on Linux); a weekly
run catches changes in the runners. The oracle and the corpus are cached, keyed on the scripts that make them.

`diff.py` reports progress on stderr: on a terminal one line redrawn in place, in a CI log a plain line every 30 s, and
each unexpected failure as it happens. The table goes to stdout at the end.

The ports use the same steps through `.github/actions/oracle`, on the hts-conformance commit their `CONFORMANCE` file
pins.

`.github/workflows/perf.yml` runs `harness/bench.py --set ci` nightly and on demand on macOS arm64: the normal corpus's
1M-read inputs, against the oracle built in the same job. Runners are shared virtual machines, so the budgets and
baselines are widened by `--slack 1.5` and the job fails only on large misses; the table goes to the run's summary.

## Status

Slices 1 to 7 pass in the Rust port: 126,711 comparisons on macOS (15 December 2026), 15 of them known differences where
samtools or bcftools themselves misbehave (`spec/known.tsv`); the Go port passes slices 1 to 4. CI runs every slice on
macOS and Linux. Inputs without their EOF block (BAM, and CRAM cut at a container boundary) have cases of their own that
compare stderr, so htslib's "EOF marker is absent" warnings are held to as well. SAM text input (plain, BGZF with a .bai,
malformed) has its own cases in slices 1, 2 and 5 (the Go port does not read SAM yet).

- Slice 1: `view`, `index`, `idxstats`, `flagstat`, `quickcheck`.
- Slice 2: `sort`, `merge`, `cat`, `reheader`, `faidx`, and `view -N`/`-e`/`@PG`.
- Slice 3: `collate`, `fixmate`, `markdup`, `fastq`/`fasta`, `import`.
- Slice 4: bcftools `view`, `query`, `index`, `sort`, `concat`, `filter` (a `bcftools` binary next to `samtools`),
  and in the Rust port `convert --gvcf2vcf` and `consensus` (GenACGT's mitochondrion sequence, every option).
- Slice 5: bcftools `mpileup` and `call`, and samtools `mpileup` (the text pileup), with GenACGT's arguments (Rust
  port).
- Slice 6: CRAM input (Rust port). htslib's own CRAM test files written as CRAM 2.1, 3.0 and 3.1
  (profiles, several slices and containers, embed_ref, no_ref, multi-ref), slice 3's and slice 5's BAMs as CRAM; `view`,
  `index`, `idxstats`, `flagstat`, `quickcheck`, `collate | fastq` as GenACGT unpacks a lab's CRAM, `sort`, `merge`,
  `fixmate`, `markdup`, `mpileup`/`call`, and samtools `mpileup`.
- Slice 7: minibwa r429 (Rust port) (the commit GenACGT ships), `index` (with and without `-l`) and
  `map` with GenACGT's arguments, on a synthetic genome made to be hard to map to (repeat families, satellite, STRs,
  segmental and X-transposed duplications, N gaps, IUPAC codes) and minibwa's own test data.
- Slice 8: `coverage` (Rust port) with GenACGT's arguments (`-r CONTIG` per chromosome, `--reference` for CRAM, and
  `view -u | coverage -` for the other contigs), its options (-q, -Q, -l, -d, --min-depth, --ff/--rf, -H, -o, -b),
  the histogram (-m, -A, -D, -w) and the error paths, on BAM, SAM and CRAM.

Next: the Go port's slices 5 to 8. Details are in `STATUS.md`; speed against samtools, with
per-command budgets, in `PERFORMANCE.md`.

Found along the way and filed upstream:

- htslib: #2234–#2236, #2238.
- samtools: #2447–#2448.
- bcftools: #2629–#2630.
- bíogo/hts: #171–#180.
- noodles: #528–#538.
- GenACGT: issues #2–#6, PRs #1, #7, #8.
- Apple: one Feedback Assistant report on `%g`.

The list with links is at the end of `KNOWN_DISCREPANCIES.md`.

## How this was made

This is an experiment, and I'm not claiming anything with it. It is not for clinical or diagnostic use. Most of the
work (the ports, this harness and the analysis) was done by Claude Opus 5.5 on my Mac; I directed it and checked the
results myself.

## License

MIT (`LICENSE`). Patches to other projects in `findings/upstream/` keep those projects' licenses; `LICENSE` lists
them.
