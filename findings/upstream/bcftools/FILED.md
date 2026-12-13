# samtools/bcftools, filed 13 Dec 2026 from gecube

- query-pos-kputw.md: https://github.com/samtools/bcftools/issues/2629
- filter-setgt-no-gt.md: https://github.com/samtools/bcftools/issues/2630

bcftools-develop-fixes.patch holds both fixes from the issues, against develop a7a5daf. Both bugs were reproduced on
bcftools 1.25 and on develop a7a5daf (htslib develop c01ee6b), built here; with the patch, develop gives the outputs
quoted in the issues, and bcftools' test_vcf_query, test_vcf_filter and test_vcf_convert pass (610/610).
