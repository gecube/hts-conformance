Title: bcf/record: RecordBuf decoding rejects genotypes that htslib writes and the VCF 4.3 spec encodes

Part of #UMBRELLA (porting samtools to Rust on top of noodles; reference: samtools/htslib 1.25).

Reading a BCF through `record_bufs` and writing it as VCF fails with "invalid phasing" for genotypes that the lazy `records` path and bcftools read fine. VCF 4.4 §6.3.3 ([VCFv4.4.tex#L2299](https://github.com/samtools/hts-specs/blob/510c107ba89aa13113818c9e4fa3071283cb7f7b/VCFv4.4.tex#L2299)): "When processing VCF version 4.3 or earlier files, the phasing of the first allele should be treated as missing and inferred from the remaining alleles."

```
$ printf '##fileformat=VCFv4.2\n##contig=<ID=1,length=1000>\n##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tA\tB\tC\n1\t10\t.\tG\tT\t.\t.\t.\tGT\t.\t0|1\t1\n' > gt.vcf
$ bcftools view --no-version -Ob -o gt.bcf gt.vcf      # bcftools 1.25
$ bcftools view --no-version -H gt.bcf
1	10	.	G	T	.	.	.	GT	.	0|1	1
```

```toml
[dependencies]
noodles-bcf = "=0.96.0"
noodles-vcf = "=0.98.0"
```

```rust
use std::{env, io};

use noodles_bcf as bcf;
use noodles_vcf::{self as vcf, variant::io::Write};

fn main() -> io::Result<()> {
    let src = env::args().nth(1).expect("missing src");
    let mut writer = vcf::io::Writer::new(io::stdout().lock());

    let mut reader = bcf::io::reader::Builder::default().build_from_path(&src)?;
    let header = reader.read_header()?;
    for result in reader.records() {
        writer.write_variant_record(&header, &result?)?;
    }

    let mut reader = bcf::io::reader::Builder::default().build_from_path(&src)?;
    let header = reader.read_header()?;
    for result in reader.record_bufs(&header) {
        writer.write_variant_record(&header, &result?)?;
    }

    Ok(())
}
```

```
$ cargo run --release -- gt.bcf | grep -v '^##'
1	10	.	G	T	.	.	.	GT	.	0|1	1
Error: Custom { kind: InvalidInput, error: InvalidSamples(InvalidSample(InvalidValue(Io(Custom { kind: InvalidInput, error: "invalid phasing" })))) }
1	10	.	G	T	.	.	.	GT	
```

The first line is the lazy path, the rest the `RecordBuf` path. The failing sample is the missing haploid `.`, which htslib 1.25 writes as `0x00 0x81`. With the genotype bytes changed to the examples in VCF 4.3 §6.3.3 ([VCFv4.3.tex#L1879](https://github.com/samtools/hts-specs/blob/510c107ba89aa13113818c9e4fa3071283cb7f7b/VCFv4.3.tex#L1879): `0x02 0x05` for `0|1`, a single `0x04` for the haploid `1`, here followed by the `0x81` padding), the `RecordBuf` path fails the same way and the lazy path and bcftools read them. The writer has written the first nine columns when the error comes, so the output ends in a partial line. Haploid genotypes are what chrY, chrM and male chrX calls are made of. Same on master (ad0c2e85).
