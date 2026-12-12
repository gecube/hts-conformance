Title: bgzf: Reader.Header keeps the previous block's header after Seek when concurrency > 1

Part of #UMBRELLA (porting samtools to Go on top of bíogo/hts; reference: samtools/htslib 1.25).

### What are you trying to do?

Read BGZF files with `bgzf.NewReader(r, rd)` and use the embedded `Header` (including `Header.Extra`, which holds BSIZE) after `Seek`.

### What did you do?

A BAM with three BGZF blocks: at offset 0 (BSIZE 91), at 92 (BSIZE 75), and the EOF block. Opened with `bgzf.NewReader(f, rd)`, read 4 bytes, slept 2 ms so the read-ahead fills, called `Seek(bgzf.Offset{File: 92})`, and printed `Header.Extra`.

### What did you expect to happen?

`Header.Extra` of the block at 92: `42 43 02 00 4b 00` (BSIZE 75).

### What actually happened?

```
rd=1 Header.Extra after Seek to 92: 42 43 02 00 4b 00
rd=4 Header.Extra after Seek to 92: 42 43 02 00 5b 00
```

With `rd=4` the header still describes the block at 0, in each of our runs. The data read after the seek is correct; only `Header` is stale. See `Reader.Seek` ([bgzf/reader.go#L447](https://github.com/biogo/hts/blob/fca131c8aa8cf0f3dcc3fc86ece7543373a5d7b9/bgzf/reader.go#L447)). Code that uses `Header` to learn the size of the current block after a seek gets the wrong value only when it asks for concurrency.

### What version of Go and bíogo/hts are you using?

```
go version go1.27.5 darwin/arm64
github.com/biogo/hts v1.4.5
```

### Does this issue reproduce with the current master?

Yes: master is fca131c (v1.4.5).
