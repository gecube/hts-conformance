# biogo: `fai.NewIndex` indexes a FASTA record with no sequence lines; htslib leaves it out

- Library: github.com/biogo/hts v1.4.5 (`fai.NewIndex`, fai/fai.go; master is the same commit).
- Verdict: **difference, no spec** (the .fai format is defined by htslib's faidx(5), which says nothing about
  empty records). htslib's `fai_build_core` only inserts a record once a sequence line has been read (`read_done`),
  so a name line followed directly by another name line is dropped; `samtools faidx` then reports the name as
  missing. biogo writes it with length 0, line width 0 and line length 0.
- Upstream issue: none found (`search/issues?q=repo:biogo/hts+fai+empty`: #167/#168 are about empty *names*).

## Minimal input

`data/fasta-empty-record.fa`:

```
>full
ACGT
>empty
>after
ACGT
```

```
$ samtools faidx --fai-idx x.fai data/fasta-empty-record.fa; cat x.fai
full	4	6	4	5
after	4	25	4	5
$ probe (fai.NewIndex + fai.WriteTo)
full	4	6	4	5
empty	0	18	0	0
after	4	25	4	5
$ samtools faidx data/fasta-empty-record.fa empty     # exit 1
>empty
[faidx] Failed to fetch sequence in empty            (stderr)
```

The corpus's synthetic `empty_record.fa` differs the same way.

## How real data gets there

Assemblers and filters that write a header for a contig whose bases were all removed (e.g. masking/trimming
pipelines), and concatenations of per-contig files where one is empty.

## Workaround in the Go port

The port builds the index with its own port of `fai_build_core` ([samtools-go/internal/faidx/index.go](https://github.com/gecube/samtools-go/blob/main/internal/faidx/index.go)), not `fai.NewIndex`.
Marked `// findings/biogo-fai-empty-record.md`.
