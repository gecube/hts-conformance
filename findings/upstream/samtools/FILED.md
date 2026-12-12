# samtools/samtools, filed 13 Dec 2026 from gecube

- fastq-index-format-overread.md: https://github.com/samtools/samtools/issues/2447
- fixmate-trim-skip-to-softclip.md: https://github.com/samtools/samtools/issues/2448 (fixmate-trim.patch: the fix in the issue, against samtools 1.25)

Both reproduced on samtools 1.25 and on develop 9683f68 with htslib develop c01ee6b, and both possible fixes were built into samtools 1.25 and checked on the inputs in the issues before filing; samtools' test suite was not run with them.
