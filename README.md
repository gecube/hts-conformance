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
| `harness/bench.py` | Times the oracle and the ports on the 1M-read BAM: wall time, CPU and peak RSS. |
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
python3 -I harness/bench.py
```

The ports are looked up in sibling checkouts, `../samtools-rs/target/release/samtools` and
`../samtools-go/bin/samtools`. `SAMTOOLS_RS` and `SAMTOOLS_GO` override those paths. Failures go to
`harness/out/failures/<impl>/<case>/`, one file per input with the command, the exit codes and a diff.

The expected output is samtools' output on the platform the harness runs on, with the oracle built there. macOS is the
reference platform. samtools prints float tags with libc's `%g`, and macOS libc differs from glibc on exact ties
(`KNOWN_DISCREPANCIES.md`, row 13); both ports follow the libc of the platform they run on.

`oracle/build.sh` and `corpus/gen.sh` run on macOS and on Linux (zsh, a C compiler, zlib and bzip2 headers).

## CI

`.github/workflows/conformance.yml` runs the oracle against itself and then both ports' main against the oracle, on
macOS (arm64) and on Linux (x86-64), each against an oracle built there. Pushes skip the 1M-read BAM and its lanes;
the weekly run and a manual run (`full`) include them. The oracle and the corpus are cached, keyed on the scripts that
make them.

The ports use the same steps through `.github/actions/oracle`, on the hts-conformance commit their `CONFORMANCE` file
pins.

## Status

Slices 1 and 2 pass in full in both ports: 43,736 comparisons over 972 corpus files (BAM and FASTA), on macOS and on
Linux (CI, 12 December 2026).

- Slice 1: `view`, `index`, `idxstats`, `flagstat`, `quickcheck`.
- Slice 2: `sort`, `merge`, `cat`, `reheader`, `faidx`, and `view -N`/`-e`/`@PG`.

Next comes slice 3 (`collate`, `fixmate`, `markdup`, `fastq`, `import`). After it: VCF/BCF and bcftools, `mpileup`/`call`,
CRAM, and minibwa. Details are in `STATUS.md`.

Found along the way and filed upstream:

- htslib: #2234–#2236.
- samtools: #2447–#2448.
- bíogo/hts: #171–#180.
- noodles: #528–#537.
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
