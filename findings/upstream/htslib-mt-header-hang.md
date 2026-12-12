Title: sam_hdr_read hangs with threads enabled when the BAM header block is truncated

Hi htslib developers,

My name is Georg. I'm a user of your tools somewhat indirectly: I research my family tree and use DNA tests for it, so I need to process the files they come as. samtools, bcftools and htslib are the de facto standard for that, and they are inside tools like [WGS Extract](https://wgsextract.github.io) and [GenACGT](https://github.com/Okungurov/GenACGT), which bundles samtools and bcftools 1.25.

I wanted to see how hard it would be to port your tools to Rust and Go, and what would come up along the way. I expected an experiment like this to turn up some problems, and it did. It is only an experiment and I'm not claiming anything with it. Most of the work (the ports, a harness that compares their output with samtools 1.25 command by command, and the analysis below) was done by Claude Opus 5.5 on my Mac; I directed it and checked the results myself. I'm filing this mainly to record what was found. I'm not asking for a fix; a possible one is at the end.

**Summary:** with a decompression thread pool attached, `sam_hdr_read` never returns on a BAM file that ends inside its first BGZF block. Without threads the same call returns NULL. `samtools flagstat -@ N` hits it; htslib 1.25 and develop at c01ee6b both do.

**Reproduce with samtools** (any BAM whose first BGZF block is longer than 200 bytes):

```
head -c 200 in.bam > trunc.bam
samtools flagstat trunc.bam          # exits 1
samtools flagstat -@ 1 trunc.bam     # never returns
```

**Reproduce with htslib alone:**

```c
#include <stdio.h>
#include <htslib/sam.h>

int main(int argc, char **argv) {
    htsFile *fp = hts_open(argv[1], "r");
    if (!fp) return 1;
    if (argc > 2 && hts_set_threads(fp, 1) < 0) return 1;
    sam_hdr_t *h = sam_hdr_read(fp);   // with threads: does not return
    printf("sam_hdr_read returned %s\n", h ? "a header" : "NULL");
    if (h) sam_hdr_destroy(h);
    hts_close(fp);
    return 0;
}
```

`./a.out trunc.bam` prints "sam_hdr_read returned NULL"; `./a.out trunc.bam 1` hangs.

**Where it waits** (samtools 1.25):

```
main (bamtk.c:263) > bam_flagstat (bam_stat.c:326) > sam_hdr_read (sam.c:1941)
  > bam_hdr_read (sam.c:240) > bgzf_check_EOF (bgzf.c:2171) > pthread_cond_wait
tpool_worker (thread_pool.c:558) > pthread_cond_wait
```

**Why, as far as we can tell:** when `bgzf_mt_read_block` fails, `bgzf_mt_reader` dispatches the error and returns ([bgzf.c#L1722](https://github.com/samtools/htslib/blob/c01ee6b5986eba4de29a620b15decfccf2fb4d42/bgzf.c#L1722)) without telling anyone it has gone. `bgzf_check_EOF` then sets `HAS_EOF` and waits for the reader to answer ([bgzf.c#L2209](https://github.com/samtools/htslib/blob/c01ee6b5986eba4de29a620b15decfccf2fb4d42/bgzf.c#L2209)). It already treats `CLOSE` as "possible error in bgzf_mt_reader" ([#L2223](https://github.com/samtools/htslib/blob/c01ee6b5986eba4de29a620b15decfccf2fb4d42/bgzf.c#L2223)), but the error path never sets `CLOSE`. It is a race: the hang needs the reader to fail before `bam_hdr_read` calls `bgzf_check_EOF`, which is what happens when the very first block is cut. Cutting a file with a 307-byte first block: at 10 or 18 bytes (inside the block header) and at 310 bytes or more it fails cleanly, at 40, 200 and 306 bytes it hangs, and at exactly 307 bytes it reads as an empty file with the "EOF marker is absent" warning. `samtools view -c -@ 2` hangs on none of them.

**How a file gets like this:** its writer stopped while writing the header (full disk, killed process), or a copy was cut off in its first kilobytes. The first block holds up to 64 KiB of header text, so with many contigs it is kilobytes long even compressed. A pipeline that runs `samtools flagstat -@ N` on such a file then waits forever instead of failing.

**A possible fix** (tested only for this case): mark the reader as gone on its error path, so `bgzf_check_EOF` takes its existing `CLOSE` branch.

```diff
--- a/bgzf.c
+++ b/bgzf.c
@@ -1721,6 +1721,12 @@ restart:
     }
     if (j->errcode != 0) {
         hts_tpool_process_destroy(mt->out_queue);
+        // The reader is gone: wake anyone waiting for it to answer a command
+        // (bgzf_check_EOF treats CLOSE as an error in this thread).
+        pthread_mutex_lock(&mt->command_m);
+        mt->command = CLOSE;
+        pthread_cond_broadcast(&mt->command_c);
+        pthread_mutex_unlock(&mt->command_m);
         return &j->errcode;
     }
```

With it, `sam_hdr_read` returns NULL on the truncated file with threads as it does without them, valid files read as before, and `make check` on develop passes with it (test/test.pl 366 of 366, the other suites all pass). What it would change: callers get the read error instead of a hang; `bgzf_check_EOF` returns 0 there, so `no_eof_block` is set. What it does not cover: `bgzf_seek` waits for the reader the same way ([#L2274](https://github.com/samtools/htslib/blob/c01ee6b5986eba4de29a620b15decfccf2fb4d42/bgzf.c#L2274)). By our reading of the code, a seek issued after the reader has died would still hang, and a seek that is waiting at the moment the reader fails would now see `CLOSE` and reach the `abort()` for unexpected states ([#L2287](https://github.com/samtools/htslib/blob/c01ee6b5986eba4de29a620b15decfccf2fb4d42/bgzf.c#L2287)). A complete fix would give `bgzf_seek` an error return for `CLOSE` too. We did not test the seek paths.

**Environment:** macOS 27.0.1 on a Mac16,7 (Apple M4 Pro, 14 cores, 24 GB), Xcode 27.0, Apple clang 21.0.0. samtools 1.25 and htslib 1.25 built from the release tarballs with libdeflate 1.27; htslib develop at c01ee6b built with plain `make`.

One more thought to close with. I believe that with the tools we have now, people and projects working together can make software better: find new, sometimes unusual ways to use it, and fix problems that have only now become practical to find. That matters more than it used to, because behaviour nobody documented or tested is also what attackers look for. This is not a security report, but a hang on a truncated file is better found by us than by someone else.
