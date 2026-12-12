//! probe <kind> <file> [reference.fa]
//!
//! Reads <file> with noodles and prints the canonical text the oracle (htslib) also prints:
//!   sam, bam, cram  like `samtools view -h --no-PG` (records parsed into RecordBuf, then written by noodles-sam)
//!   vcf, bcf        like `bcftools view --no-version` (records parsed into RecordBuf, then written by noodles-vcf)
//!   fasta           like `samtools faidx -n 60` for every sequence
//!   fai, fqi        the .fai / FASTQ .fai noodles builds from the FASTA / FASTQ
//!   fastq           one line per record: name, sequence, qualities (tab-separated)
//!   bai, csi, tbi   index summary (see probes/c/idxdump.c)
//!   crai            one line per entry, the six fields tab-separated
//! PROBE_LAZY=1: SAM, BAM, VCF and BCF records are written from the lazy record types, not parsed into RecordBuf.
//! Exit status: 0 ok, 1 error (message on stderr), 2 usage, 3 unsupported.
//!
//! Compression (BGZF or not) is sniffed from the first bytes, as htslib does, not taken from the file extension.

use std::{
    env,
    fs::File,
    io::{self, BufRead, BufReader, BufWriter, Read, Write},
    process,
};

use noodles::{
    bam, bcf, bgzf, cram,
    csi::{self, BinningIndex},
    fasta, fastq, sam, tabix, vcf,
};
use sam::alignment::io::Write as _;
use vcf::variant::io::Write as _;

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 3 {
        eprintln!("usage: probe <kind> <file> [reference.fa]");
        process::exit(2);
    }
    let stdout = io::stdout().lock();
    let mut out = BufWriter::new(stdout);
    let res = run(&args[1], &args[2], args.get(3).map(String::as_str), &mut out);
    let flushed = out.flush();
    match res {
        Ok(()) => {
            if let Err(e) = flushed {
                eprintln!("error: {e}");
                process::exit(1);
            }
        }
        Err(e) => {
            if e.to_string() == "unsupported" {
                eprintln!("unsupported");
                process::exit(3);
            }
            eprintln!("error: {e}");
            process::exit(1);
        }
    }
}

fn is_gzip(path: &str) -> io::Result<bool> {
    let mut f = File::open(path)?;
    let mut magic = [0u8; 2];
    let mut n = 0;
    while n < 2 {
        let k = f.read(&mut magic[n..])?;
        if k == 0 {
            break;
        }
        n += k;
    }
    Ok(n == 2 && magic == [0x1f, 0x8b])
}

fn open_text(path: &str) -> io::Result<Box<dyn BufRead>> {
    let f = File::open(path)?;
    if is_gzip(path)? {
        Ok(Box::new(bgzf::io::Reader::new(f)))
    } else {
        Ok(Box::new(BufReader::new(f)))
    }
}

fn run(kind: &str, path: &str, reference: Option<&str>, out: &mut dyn Write) -> Result<()> {
    match kind {
        "sam" => {
            let method = if is_gzip(path)? {
                sam::io::CompressionMethod::Bgzf
            } else {
                sam::io::CompressionMethod::None
            };
            let mut reader = sam::io::reader::Builder::default()
                .set_compression_method(method)
                .build_from_path(path)?;
            let header = reader.read_header().map_err(rd)?;
            let mut writer = sam::io::Writer::new(out);
            writer.write_header(&header).map_err(wr)?;
            if lazy() {
                for result in reader.records() {
                    let record = result.map_err(rd)?;
                    writer.write_alignment_record(&header, &record).map_err(wr)?;
                }
            } else {
                for result in reader.record_bufs(&header) {
                    let record = result.map_err(rd)?;
                    writer.write_alignment_record(&header, &record).map_err(wr)?;
                }
            }
        }
        "bam" => {
            let mut reader = File::open(path).map(bam::io::Reader::new)?;
            let header = reader.read_header().map_err(rd)?;
            let mut writer = sam::io::Writer::new(out);
            writer.write_header(&header).map_err(wr)?;
            if lazy() {
                for result in reader.records() {
                    let record = result.map_err(rd)?;
                    writer.write_alignment_record(&header, &record).map_err(wr)?;
                }
            } else {
                for result in reader.record_bufs(&header) {
                    let record = result.map_err(rd)?;
                    writer.write_alignment_record(&header, &record).map_err(wr)?;
                }
            }
        }
        "cram" => {
            let repository = match reference {
                Some(fa) => {
                    let mut reader = fasta::io::Reader::new(open_text(fa)?);
                    let records = reader.records().collect::<io::Result<Vec<_>>>()?;
                    fasta::Repository::new(records)
                }
                None => fasta::Repository::default(),
            };
            let mut reader = cram::io::reader::Builder::default()
                .set_reference_sequence_repository(repository)
                .build_from_path(path)?;
            let header = reader.read_header().map_err(rd)?;
            let mut writer = sam::io::Writer::new(out);
            writer.write_header(&header).map_err(wr)?;
            for result in reader.records(&header) {
                let record = result.map_err(rd)?;
                writer.write_alignment_record(&header, &record).map_err(wr)?;
            }
        }
        "vcf" => {
            let method = if is_gzip(path)? {
                vcf::io::CompressionMethod::Bgzf
            } else {
                vcf::io::CompressionMethod::None
            };
            let mut reader = vcf::io::reader::Builder::default()
                .set_compression_method(method)
                .build_from_path(path)?;
            let header = reader.read_header().map_err(rd)?;
            let mut writer = vcf::io::Writer::new(out);
            writer.write_header(&header).map_err(wr)?;
            if lazy() {
                for result in reader.records() {
                    let record = result.map_err(rd)?;
                    writer.write_variant_record(&header, &record).map_err(wr)?;
                }
            } else {
                for result in reader.record_bufs(&header) {
                    let record = result.map_err(rd)?;
                    writer.write_variant_record(&header, &record).map_err(wr)?;
                }
            }
        }
        "bcf" => {
            let f = File::open(path)?;
            if is_gzip(path)? {
                let mut reader = bcf::io::Reader::new(f);
                bcf_out(&mut reader, out)?;
            } else {
                let mut reader = bcf::io::Reader::from(BufReader::new(f));
                bcf_out(&mut reader, out)?;
            }
        }
        "fasta" => {
            let mut reader = fasta::io::Reader::new(open_text(path)?);
            for result in reader.records() {
                let record = result.map_err(rd)?;
                out.write_all(b">")?;
                out.write_all(record.name())?;
                out.write_all(b"\n")?;
                let seq = record.sequence().as_ref();
                for line in seq.chunks(60) {
                    out.write_all(line)?;
                    out.write_all(b"\n")?;
                }
            }
        }
        "fai" => {
            let index = fasta::fs::index(path)?;
            for r in index.as_ref() {
                writeln!(
                    out,
                    "{}\t{}\t{}\t{}\t{}",
                    r.name(),
                    r.length(),
                    r.position(),
                    r.line_base_count(),
                    r.line_width()
                )?;
            }
        }
        "fqi" => {
            let index = fastq::fs::index(path)?;
            for r in &index {
                writeln!(
                    out,
                    "{}\t{}\t{}\t{}\t{}\t{}",
                    r.name(),
                    r.length(),
                    r.sequence_offset(),
                    r.line_bases(),
                    r.line_width(),
                    r.quality_scores_offset()
                )?;
            }
        }
        "fastq" => {
            let mut reader = fastq::io::Reader::new(open_text(path)?);
            for result in reader.records() {
                let record = result.map_err(rd)?;
                out.write_all(record.name())?;
                out.write_all(b"\t")?;
                let seq = record.sequence();
                out.write_all(if seq.is_empty() { b"*" } else { seq })?;
                out.write_all(b"\t")?;
                let qual = record.quality_scores();
                out.write_all(if qual.is_empty() { b"*" } else { qual })?;
                out.write_all(b"\n")?;
            }
        }
        "bai" => {
            let index = bam::bai::fs::read(path)?;
            writeln!(out, "fmt\tbai")?;
            index_out(&index, out)?;
        }
        "csi" => {
            let index = csi::fs::read(path)?;
            writeln!(out, "fmt\tcsi")?;
            index_out(&index, out)?;
        }
        "tbi" => {
            let index = tabix::fs::read(path)?;
            writeln!(out, "fmt\ttbi")?;
            index_out(&index, out)?;
        }
        "crai" => {
            let index = cram::crai::fs::read(path)?;
            for r in &index {
                let id = r.reference_sequence_id().map(|i| i as i64).unwrap_or(-1);
                let start = r.alignment_start().map(usize::from).unwrap_or(0);
                writeln!(
                    out,
                    "{}\t{}\t{}\t{}\t{}\t{}",
                    id,
                    start,
                    r.alignment_span(),
                    r.offset(),
                    r.landmark(),
                    r.slice_length()
                )?;
            }
        }
        _ => return Err("unsupported".into()),
    }
    Ok(())
}

/// Errors are prefixed with the side that failed: "read:" (the reader or parser) or "write:" (the SAM/VCF writer
/// that prints the canonical text), since noodles validates some fields only when writing.
fn rd<E: std::fmt::Display>(e: E) -> String {
    format!("read: {e}")
}

fn wr<E: std::fmt::Display>(e: E) -> String {
    format!("write: {e}")
}

fn bcf_out<R: Read>(reader: &mut bcf::io::Reader<R>, out: &mut dyn Write) -> Result<()> {
    let header = reader.read_header().map_err(rd)?;
    let mut writer = vcf::io::Writer::new(out);
    writer.write_header(&header).map_err(wr)?;
    if lazy() {
        for result in reader.records() {
            let record = result.map_err(rd)?;
            writer.write_variant_record(&header, &record).map_err(wr)?;
        }
    } else {
        for result in reader.record_bufs(&header) {
            let record = result.map_err(rd)?;
            writer.write_variant_record(&header, &record).map_err(wr)?;
        }
    }
    Ok(())
}

/// PROBE_LAZY=1 writes the lazy records (sam::Record, bam::Record, vcf::Record, bcf::Record) directly instead of
/// parsing them into RecordBuf first: the other read path a port may use.
fn lazy() -> bool {
    env::var_os("PROBE_LAZY").is_some_and(|v| v == "1")
}

fn index_out<I: BinningIndex>(index: &I, out: &mut dyn Write) -> Result<()> {
    use csi::binning_index::index::header::Format;
    use csi::binning_index::index::header::format::CoordinateSystem;

    if let Some(h) = index.header() {
        let (preset, ec) = match h.format() {
            Format::Generic(CoordinateSystem::Gff) => (0, h.end_position_index().unwrap_or(h.start_position_index()) + 1),
            Format::Generic(CoordinateSystem::Bed) => (0x10000, h.end_position_index().unwrap_or(h.start_position_index()) + 1),
            Format::Sam => (1, 0),
            Format::Vcf => (2, 0),
        };
        writeln!(
            out,
            "conf\t{}\t{}\t{}\t{}\t{}\t{}",
            preset,
            h.reference_sequence_name_index() + 1,
            h.start_position_index() + 1,
            ec,
            h.line_comment_prefix(),
            h.line_skip_count()
        )?;
        for (i, name) in h.reference_sequence_names().iter().enumerate() {
            writeln!(out, "name\t{i}\t{name}")?;
        }
    }
    let refs: Vec<_> = index.reference_sequences().collect();
    writeln!(out, "refs\t{}", refs.len())?;
    for (i, rs) in refs.iter().enumerate() {
        match rs.metadata() {
            Some(m) => writeln!(
                out,
                "stat\t{i}\t{}\t{}",
                m.mapped_record_count(),
                m.unmapped_record_count()
            )?,
            None => writeln!(out, "stat\t{i}\t-\t-")?,
        }
    }
    writeln!(out, "no_coor\t{}", index.unplaced_unmapped_record_count().unwrap_or(0))?;
    for i in 0..refs.len() {
        write!(out, "chunks\t{i}\t")?;
        match index.query(i, noodles::core::region::Interval::from(..)) {
            Ok(chunks) => {
                let s: Vec<String> = chunks
                    .iter()
                    .map(|c| format!("{}-{}", u64::from(c.start()), u64::from(c.end())))
                    .collect();
                writeln!(out, "{}", s.join(","))?;
            }
            Err(_) => writeln!(out, "error")?,
        }
    }
    Ok(())
}
