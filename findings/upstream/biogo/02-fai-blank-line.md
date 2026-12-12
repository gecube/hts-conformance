Title: fai: NewIndex does not count blank lines, so later records get wrong offsets and Seq returns the wrong sequence

Part of #UMBRELLA (porting samtools to Go on top of bíogo/hts; reference: samtools/htslib 1.25).

### What are you trying to do?

Index FASTA files with `fai.NewIndex` and read sequences with `fai.NewFile(f, idx).Seq`.

### What did you do?

```
>1
CGGGACAC

>2
CGGGACAC
```

indexed with `fai.NewIndex`, then `Seq("2")` read in full.

### What did you expect to happen?

`samtools faidx` gives this `.fai` and sequence `CGGGACAC` for `2`:

```
1	8	3	8	9
2	8	16	8	9
```

### What actually happened?

```
1	8	3	8	9
2	8	15	8	9
```

and `Seq("2")` returns `\nCGGGACA`, with no error. Each blank or whitespace-only line before a record moves its offset back by the line's length. In `NewIndex` ([fai/fai.go#L57](https://github.com/biogo/hts/blob/fca131c8aa8cf0f3dcc3fc86ece7543373a5d7b9/fai/fai.go#L57)) the `continue` for an empty line skips the `offset += len(sc.Bytes())` at the end of the loop. FASTA files with blank lines between records come, for example, from joining files (`cat a.fa b.fa` where `a.fa` ends with an empty line); the wrong sequence comes back silently. A possible direction, untested: add the line's length to the offset before the `continue`.

### What version of Go and bíogo/hts are you using?

```
go version go1.27.5 darwin/arm64
github.com/biogo/hts v1.4.5
```

### Does this issue reproduce with the current master?

Yes: master is fca131c (v1.4.5).
