Title: bcf/fs/index: A BCF with a position past 2^29 cannot be indexed

Part of #528.

**Summary:** `bcf::fs::index` builds the CSI with `Indexer::default()`, that is min_shift 14 and depth 5, the BAI-sized binning scheme that ends at 2^29 = 536,870,912. On a BCF with a record past that position it fails with `end exceeds max position`. htslib's `bcf_index_build3` sizes the index from the longest `##contig` length (`hts_adjust_csi_settings`: the depth grows until the reference fits), so `bcftools index` indexes the same file with depth 6 and queries it.

The SAM specification, §5.1.1, after saying that BAI cannot hold references longer than 2^29-1: "The CSI format generalises the sizes of the bins, and supports reference sequences of the same length as are supported by SAM and BAM." ([SAMv1.tex#L1252-L1257](https://github.com/samtools/hts-specs/blob/510c107ba89aa13113818c9e4fa3071283cb7f7b/SAMv1.tex#L1252-L1257)). VCF 4.3 §6.3: "BCF2 files are expected to be indexed through the same index scheme ... as BAM files" ([VCFv4.3.tex#L2125](https://github.com/samtools/hts-specs/blob/510c107ba89aa13113818c9e4fa3071283cb7f7b/VCFv4.3.tex#L2125)).

```toml
[dependencies]
noodles = { version = "=0.121.0", features = ["bcf", "core", "csi", "vcf"] }
```

```rust
use noodles::{
    bcf,
    core::Position,
    vcf::{
        self,
        header::record::value::{Map, map::Contig},
        variant::{RecordBuf, io::Write},
    },
};

fn main() -> std::io::Result<()> {
    // Wheat chromosome 3B is about 830 Mbp; anything past 2^29 bp hits this.
    let mut contig = Map::<Contig>::new();
    *contig.length_mut() = Some(830_829_764);
    let header = vcf::Header::builder().add_contig("3B", contig).build();

    let mut writer = bcf::io::Writer::new(std::fs::File::create("long.bcf")?);
    writer.write_header(&header)?;
    for pos in [1_000, 700_000_000] {
        let record = RecordBuf::builder()
            .set_reference_sequence_name("3B")
            .set_variant_start(Position::try_from(pos).unwrap())
            .set_reference_bases("C")
            .build();
        writer.write_variant_record(&header, &record)?;
    }
    writer.try_finish()?;
    drop(writer);

    match bcf::fs::index("long.bcf") {
        Ok(_) => println!("indexed"),
        Err(e) => println!("{e}"),
    }
    Ok(())
}
```

```
end exceeds max position: end (700000000) > max position (536870912)
```

The same on master (ad0c2e85). htslib 1.25 indexes the file noodles wrote and finds the record:

```
$ bcftools index -f long.bcf && bcftools query -r 3B:700000000 -f '%CHROM\t%POS\n' long.bcf
3B	700000000
```

Chromosomes longer than 512 Mbp are common in plant genomes (wheat, barley, oat, conifers) and occur in animals (axolotl, lungfish).

A possible fix: choose the depth before indexing, as `hts_adjust_csi_settings` does: start from depth 5 and add a level while `1 << (min_shift + depth * 3)` is smaller than the longest `##contig` length plus 256 (and, when no contig has a length, from the largest end seen, or a depth that reaches the BCF position limit).
