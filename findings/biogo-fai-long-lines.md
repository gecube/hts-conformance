# biogo: `fai.NewIndex` fails on a FASTA line of 64 KiB or more

- Library: github.com/biogo/hts v1.4.5 (`fai.NewIndex` reads lines with a `bufio.Scanner` at its default 64 KiB token
  limit; master is the same commit).
- Verdict: **gap** (no FASTA spec limits line length; htslib indexes any width). Known upstream:
  biogo/hts#169 ("fai: attempting to create an index from a file with ultra long lines fails"), closed in 2024 by the
  reporter after the maintainer declined to change the default; no fix released.

## Minimal input

Generated (65,543 bytes, so not stored in data/):

```
python3 -c "open('long.fa','w').write('>long\n' + 'A'*65536 + '\n')"
```

```
$ samtools faidx --fai-idx x.fai long.fa; cat x.fai
long	65536	6	65536	65537
$ probe (fai.NewIndex)
error: bufio.Scanner: token too long
```

With 65,535 bases biogo indexes the file and agrees with htslib (`long 65535 6 65535 65536`). The corpus's
synthetic `unwrapped.fa` (one 100,000-base line) fails the same way.

## How real data gets there

Unwrapped FASTA is common: assemblers and many pipelines (e.g. `seqkit seq -w 0`, long-read assemblies such as
flye/hifiasm contigs written one sequence per line) write each sequence on one line, often megabases long.

## Workaround in the Go port

The port indexes with its own port of `fai_build_core` over a `bufio.Reader`, byte by byte
([samtools-go/internal/faidx/index.go](https://github.com/gecube/samtools-go/blob/main/internal/faidx/index.go)). Marked `// findings/biogo-fai-long-lines.md`.
