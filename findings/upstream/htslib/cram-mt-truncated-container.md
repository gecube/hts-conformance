Found in the same experiment as #2234 (porting samtools to Rust and Go and comparing the ports with samtools 1.25 command by command); as there, most of the work was done by Claude Opus 5.5 on my Mac, and I directed it and checked the results myself.

**Summary:** a CRAM file cut inside a container header fails to read without threads ("error reading file", exit 1), but with any `-@` it reads as if the file ended there: the records before the cut, no message, exit 0. A download or copy cut short, or a file whose writer was killed, then passes as a complete, smaller file. htslib 1.25 and develop at 0ce6f9f both do.

**Reproduce** with htslib's test data:

```
samtools view -T test/ce.fa -O cram,seqs_per_slice=100 -o ce.cram 'test/ce#1000.sam'
samtools index ce.cram
off=$(gzip -dc ce.cram.crai | awk '{print $4}' | uniq | sed -n 3p)   # the third container
head -c $((off + 6)) ce.cram > cut.cram
samtools view -c -T test/ce.fa cut.cram;      echo "exit $?"
samtools view -c -@ 2 -T test/ce.fa cut.cram; echo "exit $?"
```

```
samtools view: error reading file "cut.cram"
exit 1
200
exit 0
```

`-@ 1` and `-@ 4` give the same 200 and exit 0, and so do `view -b -@ 4` and `sort -@ 4` on such a file. A cut inside a slice is reported as an error with threads too. The same line also hides the warning for a file cut exactly at a container boundary: without threads `samtools view` reads the 200 records and prints "[W::hts_close] EOF marker is absent. The input is probably truncated", with threads it prints nothing (`head -c $off ce.cram`, 1.25).

**Why:** in the threaded branch of `cram_next_slice`, any `cram_read_container` failure sets `fd->ooc = 1` ([cram_decode.c#L3390](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/cram/cram_decode.c#L3390)), and once the queued slices have been returned, `fd->eof = 1` ([#L3560](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/cram/cram_decode.c#L3560)). `cram_read_container` leaves `fd->eof` at 0 when the file ends inside a container header, and sets 1 at the end of the file or 2 at an end without an EOF block ([cram_io.c#L3619-L3636](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/cram/cram_io.c#L3619-L3636)). Without threads the 0 makes `sam_read1` return -2 instead of -1 ([sam.c#L4185](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/sam.c#L4185)) and the 2 gives the warning in `hts_close` ([hts.c#L1761](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/hts.c#L1761)). With threads both are overwritten with 1.

**A possible fix:** keep what `cram_read_container` said, and set `fd->eof = 1` only where the reading stopped at the end of a range.

```diff
diff --git a/cram/cram_decode.c b/cram/cram_decode.c
index 989b2c4..814fe76 100644
--- a/cram/cram_decode.c
+++ b/cram/cram_decode.c
@@ -3387,7 +3387,8 @@ cram_slice *cram_next_slice(cram_fd *fd, cram_container **cp) {
                 for(;;) {
                     if (!(c_next = cram_read_container(fd))) {
                         if (fd->pool) {
-                            fd->ooc = 1;
+                            // 2: out of containers; fd->eof says why.
+                            fd->ooc = 2;
                             break;
                         }
 
@@ -3557,7 +3558,11 @@ cram_slice *cram_next_slice(cram_fd *fd, cram_container **cp) {
         cram_decode_job *j;
 
         if (fd->ooc && hts_tpool_process_empty(fd->rqueue)) {
-            fd->eof = 1;
+            // At the end of the range (ooc 1) this is EOF; otherwise keep
+            // what cram_read_container set: 0 a read error, 1 the end of
+            // the file, 2 the end of the file without an EOF block.
+            if (fd->ooc == 1)
+                fd->eof = 1;
             return NULL;
         }
 
```

With it, on develop, every case above gives at `-@ 1`, `2` and `4` what it gives without threads: the cut inside a container header fails with "error reading file" and exit 1, the cut at a container boundary reads its 200 records with the warning, the intact file reads its 1000 records, and region queries return the same records as 1.25. `make check` passes with it (test/test.pl 368 of 368, the other suites all pass).

**Environment:** macOS 27.0.1 on a Mac16,7 (Apple M4 Pro), Apple clang 21.0.0. samtools and htslib 1.25 built from the release tarballs with libdeflate 1.27; htslib and samtools develop (0ce6f9f, 9683f68) built with plain `make`.
