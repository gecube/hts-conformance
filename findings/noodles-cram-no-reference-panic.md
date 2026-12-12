# noodles-cram: panics when a slice's reference is not in the repository, even when the slice does not need one

- Crate: noodles-cram 0.104.0 (`cram::io::Reader::records`), with noodles-fasta 0.70.0 `fasta::Repository`.
- Verdict: **bug**, two of them in the same code:
  1. a reference-less CRAM (compression header `RR` = false, CRAM §8.4: "reference required ... true if reference
     sequence is required to restore the data completely") with a multi-reference slice cannot be read without a
     repository: noodles looks the reference up anyway and panics. htslib reads it with no reference at all;
  2. when a reference really is needed and the repository lacks it, the reader panics (`expect`) instead of
     returning an `io::Error`. htslib reports "Unable to fetch reference" and fails.
- Found by: probes/run.py, `samtools-1.25/test/dat/test_input_1_a.cram` (case 1); the CRAMs whose reference the test
  suite does not ship, e.g. `bcftools-1.25/test/mpileup/mpileup.1.cram` without `-T` (case 2).
- Upstream: none found (`search/issues?q=repo:zaeleus/noodles+cram+panic`, `+reference+repository`,
  `+missing+reference+cram`, `+multi+reference+slice`). #445 (closed) was a different panic on the reference path.

## Minimal input

`data/cram-multiref.sam`: two references, three reads alternating between them, so htslib puts them in one
multi-reference slice. `data/cram-multiref.fa` is its reference.

```
@SQ	SN:a	LN:20
@SQ	SN:b	LN:20
r1	0	a	1	0	4M	*	0	0	ACGT	IIII
r2	0	b	1	0	4M	*	0	0	ACGT	IIII
r3	0	a	2	0	4M	*	0	0	CGTA	IIII
```

- `data/cram-noref-multiref.cram`: `samtools view --no-PG -O cram,no_ref=1` of it (bases stored, no reference).
- `data/cram-ref-multiref.cram`: `samtools view --no-PG -T cram-multiref.fa -O cram`, then the `UR` fields removed with
  `samtools reheader` so that htslib cannot find the FASTA by itself.

## What happens

```
$ samtools view data/cram-noref-multiref.cram                     # REF_PATH pointing at an empty directory
r1	0	a	1	0	4M	*	0	0	ACGT	IIII
r2	0	b	1	0	4M	*	0	0	ACGT	IIII
r3	0	a	2	0	4M	*	0	0	CGTA	IIII
$ probe cram data/cram-noref-multiref.cram                         # empty fasta::Repository
thread 'main' panicked at noodles-cram-0.104.0/src/io/reader/container/slice.rs:568:10:
invalid reference sequence name

$ samtools view data/cram-ref-multiref.cram
[E::cram_next_slice] Failure to decode slice
samtools view: error reading file "data/cram-ref-multiref.cram": No such file or directory
$ probe cram data/cram-ref-multiref.cram
thread 'main' panicked at noodles-cram-0.104.0/src/io/reader/container/slice.rs:513:14:
invalid slice reference sequence name
```

With `-T data/cram-multiref.fa` (htslib) or the FASTA in the repository (noodles) both read both files. A
single-reference `no_ref=1` slice reads fine in noodles without a repository (it checks `RR` there).

## Why

`io/reader/container/slice.rs`: for a single-reference slice the reference is fetched only if
`external_reference_sequence_is_required`; for a multi-reference slice `get_record_reference_sequence_index` fetches
one per record unconditionally. Both lookups end in `.expect("invalid ... reference sequence name")` on a `None` from
the repository.

## Who writes such data

`no_ref=1` CRAMs: `samtools view -O cram,no_ref=1`, used for unaligned-to-a-public-reference data (de novo assemblies,
transcriptome or metagenome alignments). htslib switches a container to multi-reference slices when references have
few reads each (many small contigs) or when the input is not coordinate-sorted. Case 2 is any CRAM opened without its
reference: a library should return an error.

## Workaround in a port

Catch the panic (`std::panic::catch_unwind`) around record iteration and report "unable to fetch reference", or check
before reading that the repository has every @SQ the file uses. For case 1 there is no workaround without a
reference: give the reader a repository whose adapter returns any sequence (the bases are stored, so it is not used).

## Checked by the lead (12 Dec 2026)

noodles-cram 0.104 panics as described. On master (ad0c2e85, after d38c3864 "cram/io: Return error on missing reference sequence") the panic is gone, but the bug is not: with an empty repository, a `no_ref=1` CRAM whose slice holds reads of two references (own file, samtools 1.25) gives r1, r2, then "missing reference sequence"; htslib reads all three without a reference. A single-reference `no_ref=1` CRAM reads fine on master.
