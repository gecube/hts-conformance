# biogo: `sam.Reader` drops a last record that has no trailing newline, and panics on an empty line

- Library: github.com/biogo/hts v1.4.5 (`sam.Reader.Read`, sam/sam.go:75-80; master is the same commit).
- Verdict: **bug**. Losing the final record is silent data loss: `Read` returns `io.EOF` with no error. The panic on
  an empty line is a crash where htslib reports a parse error (both reject the file; a library should not panic).
- Found by: probes/run.py, `samtools-1.25/test/mpileup/mp_2018.sam` and `samtools-1.25/test/reset/seq.sam` (4 and 5
  records; biogo returns 3 and 4).
- Upstream: none found (`search/issues?q=repo:biogo/hts+newline`, `+trailing+newline`, `+last+record`, `+EOF+sam`).

## Minimal input

`data/sam-no-final-newline.sam`: two records, the file ends after `X` of the second without `\n`.
`data/sam-blank-line.sam`: an empty line between two records.

## What happens

```
$ samtools view data/sam-no-final-newline.sam | cut -f1
r1
r2
$ probe sam data/sam-no-final-newline.sam | grep -v '^@' | cut -f1      # exit status 0
r1

$ samtools view data/sam-blank-line.sam
[W::sam_read1_sam] Parse error at line 3
r1	0	t	1	60	1M	*	0	0	T	X
samtools view: error reading file "data/sam-blank-line.sam"
$ probe sam data/sam-blank-line.sam
error: panic: runtime error: index out of range [-1]
```

noodles reads both records of the first file and rejects the second ("invalid name").

## Why

```go
b, err := r.r.ReadBytes('\n')
if err != nil {
    return nil, err          // the bytes of an unterminated last line come back with io.EOF and are dropped
}
b = b[:len(b)-1]
if b[len(b)-1] == '\r' {     // an empty line leaves len(b) == 0: index -1
```

## Who writes such data

Any SAM produced by a script or editor that does not end the file with a newline (`printf` without `\n`, editors
that strip it, string joins), and SAM cut by `head -c`. htslib reads it; a biogo-based tool silently has one record
fewer.

## Workaround in a port

Wrap the input in a reader that appends `\n` when the stream does not end with one, and reject empty lines before
handing them to biogo (or recover the panic).
