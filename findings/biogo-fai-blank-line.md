# biogo: `fai.NewIndex` does not count blank lines, so every later record's offset is short and its sequence wrong

- Library: github.com/biogo/hts v1.4.5 (`fai.NewIndex`, fai/fai.go:55-58; master is the same commit).
- Verdict: **bug**. htslib (`fai_build_core`) accepts blank lines between records and indexes them; noodles too.
  biogo indexes without error, but each blank line (or whitespace-only line) before a record shifts that record's
  `Start` back by the line's length, so `fai.File.Seq` returns the newline and loses the last base.
- Found by: probes/run.py, `bcftools-1.25/test/consensus.overlaps.2.fa` and `bcftools-1.25/test/norm.breakend.1.fa`
  (both `fasta` and `fai` kinds).
- Upstream: biogo/hts#167 (closed 2024-03-28, fixed in v1.4.5) was empty contig names, a different case; nothing on
  blank lines (`search/issues?q=repo:biogo/hts+fai+blank`).

## Minimal input

`data/fasta-blank-line.fa`:

```
>1
CGGGACAC

>2
CGGGACAC
```

## What happens

```
$ samtools faidx --fai-idx x.fai data/fasta-blank-line.fa; cat x.fai
1	8	3	8	9
2	8	16	8	9
$ probe-go fai data/fasta-blank-line.fa        # fai.NewIndex
1	8	3	8	9
2	8	15	8	9
$ probe-go fasta data/fasta-blank-line.fa      # fai.NewFile(f, idx).Seq("2")
>1
CGGGACAC
>2

CGGGACA
```

(`>2` is followed by the sequence `\nCGGGACA`.) noodles' `fasta::fs::index` gives offset 16.

## Why

```go
for sc.Scan() {
    b := bytes.TrimSpace(sc.Bytes())
    if len(b) == 0 {
        continue                      // skips the `offset += len(sc.Bytes())` at the end of the loop
    }
    ...
    offset += int64(len(sc.Bytes()))
}
```

## Who writes such data

FASTA concatenated from files that end with a blank line (`cat a.fa b.fa`), hand-edited references, and some
download services that separate records with blank lines. The wrong sequence is returned silently.

## Workaround in a port

Build the .fai with the port's own indexer (or htslib's rules) and give biogo the `fai.Index`, or strip blank lines
before indexing.
