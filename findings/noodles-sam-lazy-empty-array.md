# noodles-sam: the lazy `sam::Record` fails on an empty B array that is not the last field

- Crate: noodles-sam 0.95.0 (`sam::Record::data()`; `record/data/field/value/array.rs`, `parse_array`).
- Verdict: **bug**. SAM §1.5: B is `[cCsSiIf](,[-+]?[0-9]*\.?[0-9]+([eE][-+]?[0-9]+)?)*`, zero elements allowed. The
  `RecordBuf` parser (`record_bufs`) and the BAM reader handle it; only the lazy SAM record does not.
- Found by: probes/run.py with `PROBE_LAZY=1`, the six `samtools-1.25/test/fixmate/mod_*.sam` files (base
  modification tests: `MM:Z:C+m;C+h;` with `ML:B:C` on hard-clipped records).
- Upstream: none found (`search/issues?q=repo:zaeleus/noodles+empty+array`, `+array+delimiter`, `+lazy+array`).

## Minimal input

`data/sam-empty-b-array.sam` (and `data/sam-empty-b-array.bam`, `samtools view -b --no-PG`):

```
@SQ	SN:x	LN:10
r1	4	*	0	0	*	*	0	0	ACGT	IIII	MM:Z:C+m?;	ML:B:C	MN:i:4
```

## What happens

```
$ samtools view data/sam-empty-b-array.sam | cut -f12-
MM:Z:C+m?;	ML:B:C	MN:i:4
$ probe sam data/sam-empty-b-array.sam | tail -1 | cut -f12-                  # record_bufs: fine
MM:Z:C+m?;	ML:B:C	MN:i:4
$ PROBE_LAZY=1 probe bam data/sam-empty-b-array.bam | tail -1 | cut -f12-     # lazy bam::Record: fine
MM:Z:C+m?;	ML:B:C	MN:i:4
$ PROBE_LAZY=1 probe sam data/sam-empty-b-array.sam                           # lazy sam::Record
r1	4	*	0	0	*	*	0	0	ACGT	IIII	MM:Z:C+m?;error: write: invalid delimiter
```

The error comes out of the writer because the lazy record parses its data fields when the writer iterates them; any
caller iterating `record.data()` hits it at `ML`. With `ML:B:C` as the last field it reads.

## Why

`parse_array` reads the subtype, then `maybe_consume_delimiter`: if the next byte is not `,` it errors. For an empty
array at the end of the line the input is empty and it passes; before another field the next byte is the TAB.

## Who writes such data

Base-modification tags with no called sites: `MM:Z:C+m?;` with an empty `ML:B:C`, as basecallers can emit for reads
without a modified-base call, and as samtools writes when it trims modifications from hard-clipped secondary or
supplementary records (`fixmate -M`, the test files above). Other tags often follow ML.

## Workaround in a port

Parse SAM through `record_bufs` (or `read_record_buf`), not the lazy `sam::Record`, or move to RecordBuf for a record
whose data iteration fails.
