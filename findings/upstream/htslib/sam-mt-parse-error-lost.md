Found in the same experiment as #2234 (porting samtools to Rust and Go and comparing the ports with samtools 1.25 command by command); as there, most of the work was done by Claude Opus 5.5 on my Mac, and I directed it and checked the results myself.

**Summary:** with threads, a SAM line that does not parse still fails the read, as it should. But the message no longer says which line, and whether it ends in "Input/output error" changes from run to run on the same file. Without threads:

```
$ samtools view -c bad.sam
[W::sam_read1_sam] Parse error at line 150003
samtools view: error reading file "bad.sam"
```

With `-@ 1`, the same file 20 times:

```
$ for i in $(seq 20); do samtools view -@ 1 -c bad.sam; done 2>&1 | sort | uniq -c
  20 samtools view: error closing "bad.sam": -5
  14 samtools view: error reading file "bad.sam"
   6 samtools view: error reading file "bad.sam": Input/output error
```

With `-@ 2`, 4 and 8 it ended in "Input/output error" in 40 runs of 40 each. We noticed it on a smaller case, a SAM whose second line is empty, read with `view -@ 4`: macOS gave the message without the suffix in 300 runs of 300, and a Linux CI runner (GitHub's ubuntu-latest) gave it with the suffix once. samtools and htslib 1.25 on macOS (arm64); develop (0ce6f9f) has the same code.

**Reproduce:**

```
awk 'BEGIN { printf "@SQ\tSN:c1\tLN:100000\n"
  for (i = 0; i < 200000; i++) {
    printf "r%d\t0\tc1\t%d\t60\t10M\t*\t0\t0\tACGTACGTAC\tIIIIIIIIII\n", i, i % 99000 + 1
    if (i == 150000) print ""
  } }' > bad.sam
samtools view -c bad.sam
for i in $(seq 20); do samtools view -@ 1 -c bad.sam; done 2>&1 | sort | uniq -c
```

**Why:** the serial reader logs the line ([sam.c#L4290](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/sam.c#L4290)). The parse worker only latches the error, `sam_state_err(fd, errno ? errno : EIO)` ([sam.c#L3320-L3321](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/sam.c#L3320-L3321)). The threaded `sam_read1` then takes one of two branches:
- If the worker has already latched it, `sam_read1` sees `fd->errcode` before waiting for the next batch and sets `errno` from it ([sam.c#L4238-L4242](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/sam.c#L4238-L4242)). That check reads `fd->errcode` without `command_m`.
- If not, `sam_read1` waits, gets the empty result and returns -2 without setting `errno` ([sam.c#L4257-L4261](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/sam.c#L4257-L4261)).

samtools' `print_error_errno` adds `strerror(errno)` only when `errno` is set, so the suffix depends on which branch ran.

Setting `errno = fd->errcode` on the second path as well would make the message the same every run. By then the worker has latched the error, since it does that before it returns the empty result. Naming the line from the worker may be harder, as the batches may not carry line numbers; the text of the line, or "parse error" at all, would already help.
