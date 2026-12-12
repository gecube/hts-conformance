# noodles-fastq: multi-line (wrapped) FASTQ records are rejected

- Crate: noodles-fastq 0.24.0 (`fastq::io::Reader::records`, `fastq::fs::index`).
- Verdict: **gap**. FASTQ has no formal spec; the original Sanger description (Cock et al., NAR 2010, "The Sanger
  FASTQ file format") allows sequence and quality to wrap over several lines, though most tools write four-line
  records. htslib reads wrapped records both through its FASTQ reader (`samtools import`, `samtools view`) and through
  `samtools fqidx`.
- Found by: probes/run.py, `htslib-1.25/test/fastq/multiline.fq` and `htslib-1.25/test/faidx/fastqs.fq`.
- Upstream: none found (`search/issues?q=repo:zaeleus/noodles+fastq+multiline`, `+fastq+multi-line`,
  `+fastq+wrapped`).

## Minimal input

`data/fastq-multiline.fq`:

```
@r1
ACGTACGTAC
GTACG
+
IIIIIIIIII
IIIII
@r2
TTTT
+
@@@@
```

## What happens

```
$ samtools view --no-PG data/fastq-multiline.fq | cut -f1,10,11
r1	ACGTACGTACGTACG	IIIIIIIIIIIIIII
r2	TTTT	@@@@
$ samtools fqidx --fai-idx x.fqi data/fastq-multiline.fq; cat x.fqi
r1	15	4	10	11	23
r2	4	44	4	5	51

$ probe fastq data/fastq-multiline.fq       # fastq::io::Reader::records
error: read: invalid description prefix
$ probe fqi data/fastq-multiline.fq         # fastq::fs::index
error: invalid name prefix
```

noodles takes the second sequence line as the `+` line.

## Who writes such data

Few current tools: Illumina, ONT and PacBio write four-line records. Wrapped FASTQ turns up in older or converted
data; htslib carries it in its test suite because samtools must read it. A port of `samtools import`/`fqidx` over
noodles rejects these files where samtools reads them.

## Workaround in a port

A small own FASTQ reader for the wrapped case (read sequence lines until `+`, then quality lines until the quality
length reaches the sequence length, as htslib's `fastq_parse1` does).
