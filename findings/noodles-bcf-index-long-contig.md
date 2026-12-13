# noodles-bcf: bcf::fs::index cannot index a BCF with a position past 2^29

- Library: noodles 0.121.0 (noodles-bcf 0.96, noodles-csi 0.64) and master ad0c2e85.
- Found by: porting `bcftools index` (slice 4). htslib's `bcf_index_build3` sizes the CSI from the longest
  `##contig` length (`hts_adjust_csi_settings`: `n_lvls` grows until the reference fits); noodles'
  `bcf::fs::index` builds with `Indexer::default()`, min_shift 14 and depth 5, the BAI-sized scheme, which ends at
  2^29 = 536,870,912.

## Minimal input

A BCF written by noodles itself: one contig of 830,829,764 bp (wheat 3B), records at 1,000 and 700,000,000.

```
$ cargo run   # findings/upstream/noodles/11-bcf-index-long-contig.md has the program
end exceeds max position: end (700000000) > max position (536870912)
$ bcftools index -f long.bcf && bcftools query -r 3B:700000000 -f '%CHROM\t%POS\n' long.bcf
3B	700000000
```

## How confirmed

The lead ran the program on noodles 0.121.0 and on a build of master ad0c2e85 (path dependency): the same error on
both. htslib 1.25 indexes the same file (depth 6) and the region query returns the record.

## Spec

SAMv1 §5.1.1 says BAI cannot hold references longer than 2^29-1 and "The CSI format generalises the sizes of the
bins, and supports reference sequences of the same length as are supported by SAM and BAM"; VCFv4.3 §6.3: "BCF2
files are expected to be indexed through the same index scheme ... as BAM files".

## Verdict

A gap in noodles: CSI is the index that exists for such references, and the indexer uses the one depth that cannot
hold them. Plant genomes (wheat, barley, oat, many conifers) and some animal genomes (axolotl, lungfish) have
chromosomes longer than 512 Mbp. Filed: https://github.com/zaeleus/noodles/issues/538 (text: findings/upstream/noodles/11-bcf-index-long-contig.md).

## In the ports

rs builds its own CSI (src/vcf/csi.rs, `adjust_csi` = hts_adjust_csi_settings), as go does.
