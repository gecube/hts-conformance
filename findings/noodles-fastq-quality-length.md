# noodles-fastq: a record whose quality line is shorter than its sequence is read without an error

- Crate: noodles-fastq 0.24.0 (through noodles 0.121; `fastq::io::Reader::records`).
- Found by: the slice-3 probe over the FASTQ corpus (`probes/`, fastq mode) against `samtools import`.

## Minimal input

`data/fastq-quality-short.fq`:

```
@bad
ACGTACGT
+
IIII
```

```sh
samtools import fastq-quality-short.fq > /dev/null; echo $?
#  samtools import: truncated file. Aborting
#  1
# noodles: Reader::new(File::open(..)).records() yields Ok(Record { name: "bad", sequence: "ACGTACGT",
#          quality_scores: "IIII" }) and then ends.
```

The same happens to a file cut in the middle of its last quality line (corpus `fastq/truncated.fq`): the last
record comes back with a short quality string and no error, so a truncated FASTQ reads as complete.

## htslib vs noodles

htslib's `fastq_parse1` reads quality lines until they add up to the sequence length and fails when a line is
longer than what is left or the file ends first. noodles reads exactly one quality line and does not compare its
length with the sequence.

## Verdict

Bug (missing validation). The FASTQ format (Cock et al. 2010, NAR 38:1767) requires the quality string to have
the same length as the sequence; every reader that converts FASTQ to SAM/BAM needs that.

## Who writes such data

Interrupted downloads and copies of FASTQ files (the usual way lab data arrives); a record cut inside its quality
line is the common case of a truncated file.

## In the ports

Neither port uses noodles-fastq: `import` has its own port of `fastq_parse1`.
