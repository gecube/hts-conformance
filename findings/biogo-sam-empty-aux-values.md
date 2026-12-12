# biogo: SAM `Z` and `H` values that are empty are rejected, an empty `B` array panics

- Library: github.com/biogo/hts v1.4.5 (`sam.ParseAux` via `Record.UnmarshalSAM`, sam/auxtags.go; master is the same
  commit).
- Verdict: **bug**. SAM §1.5 allows all three: Z `[ !-~]*`, H `([0-9A-F][0-9A-F])*`,
  B `[cCsSiIf](,[-+]?[0-9]*\.?[0-9]+([eE][-+]?[0-9]+)?)*` (zero repetitions each). htslib and noodles read them. The
  same values read from BAM go through (with one exception, see biogo-hex-tag.md: an empty `H` from BAM prints `00`).
- Found by: probes/run.py, `htslib-1.25/test/auxf#values.sam` (`Zn:Z:`, `Hn:H:`), `samtools-1.25/test/import/4.expected.sam`
  (`AA:Z:`) and the six `samtools-1.25/test/fixmate/mod_*.sam` (`ML:B:C`, panic).
- Upstream: none found (`search/issues?q=repo:biogo/hts+empty+tag`, `+empty+array`, `+panic`).

## Minimal input

`data/sam-empty-aux.sam` (and `data/sam-empty-aux.bam`, `samtools view -b --no-PG`):

```
@SQ	SN:x	LN:10
r1	4	*	0	0	*	*	0	0	A	I	Zn:Z:
r2	4	*	0	0	*	*	0	0	A	I	Hn:H:
r3	4	*	0	0	*	*	0	0	A	I	Bc:B:C
```

## What happens (one record at a time)

```
record   htslib      noodles     biogo (sam.Reader)
Zn:Z:    Zn:Z:       Zn:Z:       error: sam: invalid aux tag field: "Zn:Z:"
Hn:H:    Hn:H:       Hn:H:       error: sam: invalid aux tag field: "Hn:H:"
Bc:B:C   Bc:B:C      Bc:B:C      panic: runtime error: index out of range [1] with length 1

$ probe bam data/sam-empty-aux.bam | grep -v '^@' | cut -f12     # bam.Reader
Zn:Z:
Hn:H:00
Bc:B:C
```

The B panic is in the `case 'B':` branch of `ParseAux`, which reads `txt[1]` (the comma after the subtype) without
checking the length.

## Who writes such data

Empty strings: `samtools import` (its own expected output has `AA:Z:`), aligners and pipelines that write a tag with
no content rather than omitting it. Empty B arrays: `MM:Z:C+m?;` with `ML:B:C` for reads without modified-base calls,
and samtools when it trims base modifications from hard-clipped records (`fixmate -M` test files). A biogo-based tool
stops at the first such record (or crashes).

## Workaround in a port

Pre-process SAM aux fields before `UnmarshalSAM` (drop or rewrite empty values and restore them on output), or read
through BAM, which biogo handles for Z and B.
