Found in the same experiment as #2234 (porting samtools to Rust and Go and comparing the ports with samtools 1.25 command by command); as there, most of the work was done by Claude Opus 5.5 on my Mac, and I directed it and checked the results myself.

**Summary:** writing CRAM with threads from a BAM whose reference (`-T`) lacks one of its contigs sometimes fails with `[E::cram_put_bam_seq] Reference id 3 is outside the header range` and exit 1. In the other runs, and in every run without threads, the CRAM is written, with `embed_ref=2` for the missing contig. The main thread reads `fd->refs->nref` while an encoder thread reloads the reference's .fai into the same `refs_t`. With the script below, 1 or 2 runs of 20 failed at `-@ 4` in each try; on a larger file it was 11 of 20, and a Linux CI runner failed at `-@ 1`. Seen with samtools and htslib 1.25 on macOS (arm64); develop (0ce6f9f) has the same code.

**Reproduce:** five contigs of random bases, `part.fa` without chrX, reads every 4 bp, and `@SQ` lines with `M5` (from `samtools dict`, without `UR`). REF_PATH and REF_CACHE point at an empty folder, so the M5 lookup finds nothing and does not go to the network.

```
awk 'BEGIN { srand(1); split("chr1 300000 chr2 120000 chrX 80000 chrY 40000 chrM 16569", c, " ")
  for (k = 1; k <= 9; k += 2) { printf ">%s\n", c[k]; s = ""
    for (i = 0; i < c[k+1]; i++) { s = s substr("ACGT", int(rand() * 4) + 1, 1); if (length(s) == 60) { print s; s = "" } }
    if (s != "") print s } }' > ref.fa
awk '/^>/ { keep = ($1 != ">chrX") } keep' ref.fa > part.fa
{ samtools dict ref.fa | grep '^@SQ' | cut -f1-4
  awk '/^>/ { if (name != "") seqs[name] = s; name = substr($1, 2); order[++n] = name; s = ""; next } { s = s $0 }
    END { seqs[name] = s
      for (k = 1; k <= n; k++) { c = order[k]; L = length(seqs[c])
        for (p = 1; p + 100 <= L; p += 4) printf "r%s_%d\t0\t%s\t%d\t60\t100M\t*\t0\t0\t%s\t*\n", c, p, c, p, substr(seqs[c], p, 100) } }' ref.fa
} | samtools view -b -o in.bam -

mkdir -p noref
export REF_PATH="$PWD/noref/%s" REF_CACHE="$PWD/noref/%s"
for t in 0 4; do
  for i in $(seq 20); do
    samtools view -@ $t -O cram,version=3.1 -T part.fa --output-fmt-option embed_ref=1 -o x.cram in.bam 2> err.txt
    echo "-@ $t: exit $? $(grep 'cram_put_bam_seq' err.txt)"
  done
done | sort | uniq -c
```

One try:

```
  20 -@ 0: exit 0
  18 -@ 4: exit 0
   2 -@ 4: exit 1 [E::cram_put_bam_seq] Reference id 3 is outside the header range
```

**Why:**
1. For chrX, the encoder thread's `cram_get_ref` calls `cram_populate_ref`, which finds nothing by M5. It then falls back to the `@SQ` `UR` tag. htslib has set that tag to `part.fa` itself, the `-T` file that lacks chrX ([cram_io.c#L2884-L2919](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/cram/cram_io.c#L2884-L2919)).
2. The fallback calls `refs_load_fai(fd->refs, fn, 0)` on the shared `refs_t`. Its loop sets `r->nref = ++id` one line of the .fai at a time, starting from 1 ([cram_io.c#L2467](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/cram/cram_io.c#L2467)). Only `refs2id` then sets it back to the header's count ([cram_io.c#L2544](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/cram/cram_io.c#L2544)). This runs under `fd->ref_lock` and `fd->refs->lock`.
3. Meanwhile `cram_put_bam_seq` on the main thread checks `ref_id >= fd->refs->nref` without either lock ([cram_encode.c#L4017-L4019](https://github.com/samtools/htslib/blob/0ce6f9fce842e6108b759b88b48efdf25ca43af4/cram/cram_encode.c#L4017-L4019)). It sees 1 to 4 instead of 5 and fails the write.

A debug build that prints `nref` and the thread at each change showed this order. A pool thread (`tpool_worker` → `cram_flush_thread` → `cram_encode_container` → `cram_get_ref` → `refs_load_fai`) set `nref` to 1, 2, 3 and 4, then `refs2id` set it to 5. In between, `cram_put_bam_seq` on the main thread read `nref=1` and failed. In that run two pool threads each reloaded the file.

**A possible fix:** the message speaks of the header range, and the header's count does not change once the header is written. With the check made against the header, the script above wrote the CRAM in 50 runs of 50 at `-@ 4`, and the decoded records were the same as those of an unthreaded stock run:

```diff
     if (ref_id < -1 || (ref_id >= 0 &&
-                        (!fd->refs || ref_id >= fd->refs->nref))) {
+                        (!fd->header || ref_id >= sam_hdr_nref(fd->header)))) {
```

The reload itself may be worth avoiding too: the `UR` it follows names the `-T` file that is already loaded, so it cannot find the missing contig. I have not checked whether other readers of `fd->refs` outside these locks are exposed the same way; `refs2id` frees and reallocates `ref_id` while it runs. Your call on the right fix.
