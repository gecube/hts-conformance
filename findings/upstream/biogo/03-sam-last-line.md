Title: sam: Reader drops a last record that has no trailing newline, and panics on an empty line

Part of #UMBRELLA (porting samtools to Go on top of bíogo/hts; reference: samtools/htslib 1.25).

### What are you trying to do?

Read SAM files with `sam.NewReader` and `Reader.Read`.

### What did you do?

Two files (`printf` writes them exactly; the first ends after `X`, with no newline):

```
printf '@SQ\tSN:t\tLN:10\nr1\t0\tt\t1\t60\t1M\t*\t0\t0\tT\tX\nr2\t0\tt\t2\t60\t1M\t*\t0\t0\tT\tX' > nonl.sam
printf '@SQ\tSN:t\tLN:10\nr1\t0\tt\t1\t60\t1M\t*\t0\t0\tT\tX\n\nr2\t0\tt\t2\t60\t1M\t*\t0\t0\tT\tX\n' > blank.sam
```

read with a loop over `Read` until `io.EOF`, counting records and recovering a panic.

### What did you expect to happen?

`nonl.sam`: two records, as `samtools view` gives. `blank.sam`: an error; htslib stops with "Parse error at line 3".

### What actually happened?

```
nonl.sam:  records=1 err=<nil>
blank.sam: records=1 err=panic: runtime error: index out of range [-1]
```

The first is silent: `Read` returns `io.EOF` after one record. A SAM file without a final newline is what a writer leaves when it is cut off or when a script joins lines itself. The code is `Reader.Read` ([sam/sam.go#L75](https://github.com/biogo/hts/blob/fca131c8aa8cf0f3dcc3fc86ece7543373a5d7b9/sam/sam.go#L75)). A possible direction, untested: treat a final line returned together with `io.EOF` as a record, and return an error for an empty line.

### What version of Go and bíogo/hts are you using?

```
go version go1.27.5 darwin/arm64
github.com/biogo/hts v1.4.5
```

### Does this issue reproduce with the current master?

Yes: master is fca131c (v1.4.5).
