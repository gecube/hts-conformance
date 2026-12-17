Found in the same experiment as #2234 (porting samtools to Rust and Go and comparing the ports with samtools 1.25 command by command); as there, most of the work was done by Claude Opus 5.5 on my Mac, and I directed it and checked the results myself.

**Summary:** when samtools prints an error while threaded SAM output to stdout is still being written, records come out twice and lines are cut. A truncated BAM read by `samtools view -@ 1 cut.bam | ...` gave garbled output in 8 runs of 16. In those runs 1,105 to 4,532 records came out twice, and 1 to 4 lines were cut, before "error reading file". The exit status is 1, but the program on the other end of the pipe has already read them. Seen with samtools and htslib 1.25 on macOS (arm64); develop of both has the same code.

One of the cut lines (r145677 stops after `c1`, a stray `I` follows, and the output starts again at r143250):

```
r145676	0	c1	46677	60	10M	*	0	0	ACGTACGTAC	IIIIIIIIII
r145677	0	c1I
r143250	0	c1	44251	60	10M	*	0	0	ACGTACGTAC	IIIIIIIIII
```

**Reproduce:**

```
awk 'BEGIN { printf "@SQ\tSN:c1\tLN:100000\n"
  for (i = 0; i < 200000; i++)
    printf "r%d\t0\tc1\t%d\t60\t10M\t*\t0\t0\tACGTACGTAC\tIIIIIIIIII\n", i, i % 99000 + 1 }' > good.sam
samtools view -b --no-PG -o good.bam good.sam
n=$(wc -c < good.bam); head -c $((n * 3 / 4)) good.bam > cut.bam
for i in $(seq 16); do
  samtools view -@ 1 --no-PG cut.bam 2>/dev/null | cat > out.sam
  echo "$(wc -l < out.sam) lines, $(cut -f1 out.sam | sort | uniq -d | wc -l) names twice, $(awk -F'\t' 'NF != 11' out.sam | wc -l) cut lines"
done
```

The same happens with a SAM input that has a line that does not parse (#2241's file). With `-o out.sam` instead of stdout, the cut BAM gave clean output in 8 runs of 8, and so did good.bam through the same pipe.

**Why:** before it prints an error, samtools flushes the file it writes to stdout. `vprint_error_core` calls `hts_flush(samtools_stdout)` ([samtools sam_utils.c#L49](https://github.com/samtools/samtools/blob/327f0957d44bedf8ae41e219743ed4006dea06d9/sam_utils.c#L49)). For uncompressed SAM, `hts_flush` is `hflush(fp->fp.hfile)` ([hts.c#L1838](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/hts.c#L1838)), whatever `fp->state` is. With threads, `sam_dispatcher_write` may be writing to the same hFILE at that moment ([sam.c#L3661](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/sam.c#L3661)), and nothing serialises the two. The pipe makes the writer block, so the window is wide.

To check this, I built 1.25 with that one `hts_flush` call removed from samtools. The loop above, and the same loop on the SAM with a bad line, gave clean output in 32 runs of 32; stock 1.25 garbled 18 of the same 32.

**A possible fix:** the flush in samtools looks right, since it keeps stdout ahead of the message on stderr. The problem seems to be that `hts_flush` cannot be called safely on a SAM file with a threaded writer. It could hand the pending records to the writer and wait until the dispatcher has written them, as `sam_state_destroy` does before it closes, and only then flush. Or samtools could skip the flush for a threaded output. Your call; I haven't written either.
