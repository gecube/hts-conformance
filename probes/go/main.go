// Command probe reads a file with biogo/hts and prints the canonical text the oracle (htslib) also prints.
//
//	probe <kind> <file>
//
//	sam, bam        like `samtools view -h --no-PG` (header and records written by biogo's sam.Writer)
//	fasta           like `samtools faidx -n 60` for every sequence (index built by fai.NewIndex, read by fai.File)
//	fai             the .fai biogo builds from the FASTA
//	bai, csi, tbi   index summary (see probes/c/idxdump.c)
//
// biogo/hts has no VCF, BCF or FASTQ reader and no CRAM record decoder: those kinds exit 3 ("unsupported").
// Exit status: 0 ok, 1 error (message on stderr), 2 usage, 3 unsupported.
package main

import (
	"bufio"
	"bytes"
	"compress/gzip"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"os"
	"sort"
	"strings"

	"github.com/biogo/hts/bam"
	"github.com/biogo/hts/bgzf"
	"github.com/biogo/hts/bgzf/index"
	"github.com/biogo/hts/csi"
	"github.com/biogo/hts/fai"
	"github.com/biogo/hts/sam"
	"github.com/biogo/hts/tabix"
)

var errUnsupported = errors.New("unsupported")

func main() {
	if len(os.Args) < 3 {
		fmt.Fprintln(os.Stderr, "usage: probe <kind> <file>")
		os.Exit(2)
	}
	out := bufio.NewWriterSize(os.Stdout, 1<<16)
	err := run(os.Args[1], os.Args[2], out)
	ferr := out.Flush()
	if err == nil {
		err = ferr
	}
	if errors.Is(err, errUnsupported) {
		fmt.Fprintln(os.Stderr, "unsupported")
		os.Exit(3)
	}
	if err != nil {
		fmt.Fprintf(os.Stderr, "error: %v\n", err)
		os.Exit(1)
	}
}

func isGzip(path string) (bool, error) {
	f, err := os.Open(path)
	if err != nil {
		return false, err
	}
	defer f.Close()
	var magic [2]byte
	n, _ := io.ReadFull(f, magic[:])
	return n == 2 && magic[0] == 0x1f && magic[1] == 0x8b, nil
}

func run(kind, path string, out *bufio.Writer) (err error) {
	defer func() {
		if r := recover(); r != nil {
			err = fmt.Errorf("panic: %v", r)
		}
	}()
	switch kind {
	case "sam":
		f, err := os.Open(path)
		if err != nil {
			return err
		}
		defer f.Close()
		var r io.Reader = f
		if gz, _ := isGzip(path); gz {
			bg, err := bgzf.NewReader(f, 1)
			if err != nil {
				return err
			}
			r = bg
		}
		sr, err := sam.NewReader(r)
		if err != nil {
			return err
		}
		return copyRecords(sr.Header(), sr, out)
	case "bam":
		f, err := os.Open(path)
		if err != nil {
			return err
		}
		defer f.Close()
		br, err := bam.NewReader(f, 1)
		if err != nil {
			return err
		}
		return copyRecords(br.Header(), br, out)
	case "fasta", "fai":
		if gz, _ := isGzip(path); gz {
			// fai.NewIndex and fai.File work on uncompressed FASTA only (no BGZF/.gzi support).
			return errUnsupported
		}
		f, err := os.Open(path)
		if err != nil {
			return err
		}
		defer f.Close()
		idx, err := fai.NewIndex(f)
		if err != nil {
			return err
		}
		recs := make([]fai.Record, 0, len(idx))
		for _, rec := range idx {
			recs = append(recs, rec)
		}
		sort.Slice(recs, func(i, j int) bool { return recs[i].Start < recs[j].Start })
		if kind == "fai" {
			for _, r := range recs {
				fmt.Fprintf(out, "%s\t%d\t%d\t%d\t%d\n", r.Name, r.Length, r.Start, r.BasesPerLine, r.BytesPerLine)
			}
			return nil
		}
		file := fai.NewFile(f, idx)
		for _, r := range recs {
			s, err := file.Seq(r.Name)
			if err != nil {
				return err
			}
			seq, err := io.ReadAll(s)
			if err != nil {
				return err
			}
			fmt.Fprintf(out, ">%s\n", r.Name)
			for len(seq) > 0 {
				n := min(60, len(seq))
				out.Write(seq[:n])
				out.WriteByte('\n')
				seq = seq[n:]
			}
		}
		return nil
	case "bai":
		f, err := os.Open(path)
		if err != nil {
			return err
		}
		defer f.Close()
		idx, err := bam.ReadIndex(f)
		if err != nil {
			return err
		}
		fmt.Fprintln(out, "fmt\tbai")
		if idx == nil {
			return errors.New("bam.ReadIndex returned a nil index (no references)")
		}
		h, refs, err := fakeHeader(idx.NumRefs())
		if err != nil {
			return err
		}
		_ = h
		return summary(out, idx.NumRefs(), idx.ReferenceStats, idx.Unmapped, func(i int) ([]bgzf.Chunk, error) {
			return idx.Chunks(refs[i], 0, 1<<29)
		})
	case "csi":
		data, err := readGzip(path)
		if err != nil {
			return err
		}
		if len(data) < 12 {
			return errors.New("short CSI")
		}
		minShift := binary.LittleEndian.Uint32(data[4:8])
		depth := binary.LittleEndian.Uint32(data[8:12])
		idx, err := csi.ReadFrom(bytes.NewReader(data))
		if err != nil {
			return err
		}
		fmt.Fprintln(out, "fmt\tcsi")
		if len(idx.Auxilliary) > 0 {
			// biogo keeps the auxiliary data (the tabix configuration and names of a CSI for VCF/BED/...) as raw bytes.
			fmt.Fprintf(out, "aux_unparsed\t%d\n", len(idx.Auxilliary))
		}
		maxPos := 1<<(minShift+3*depth) - 1
		return summary(out, idx.NumRefs(), idx.ReferenceStats, idx.Unmapped, func(i int) ([]bgzf.Chunk, error) {
			return idx.Chunks(i, 0, maxPos), nil
		})
	case "tbi":
		data, err := readGzip(path)
		if err != nil {
			return err
		}
		idx, err := tabix.ReadFrom(bytes.NewReader(data))
		if err != nil {
			return err
		}
		fmt.Fprintln(out, "fmt\ttbi")
		if idx == nil {
			return errors.New("tabix.ReadFrom returned a nil index (no references)")
		}
		preset := int(idx.Format)
		if idx.ZeroBased {
			preset |= 0x10000
		}
		fmt.Fprintf(out, "conf\t%d\t%d\t%d\t%d\t%d\t%d\n", preset, idx.NameColumn, idx.BeginColumn, idx.EndColumn, idx.MetaChar, idx.Skip)
		names := idx.Names()
		for i, n := range names {
			fmt.Fprintf(out, "name\t%d\t%s\n", i, n)
		}
		return summary(out, idx.NumRefs(), idx.ReferenceStats, idx.Unmapped, func(i int) ([]bgzf.Chunk, error) {
			if i >= len(names) {
				return nil, errors.New("no name")
			}
			return idx.Chunks(names[i], 0, 1<<29)
		})
	case "cram", "vcf", "bcf", "fastq", "fqi", "crai":
		return errUnsupported
	}
	return errUnsupported
}

type recordReader interface {
	Read() (*sam.Record, error)
}

func copyRecords(h *sam.Header, r recordReader, out *bufio.Writer) error {
	w, err := sam.NewWriter(out, h, sam.FlagDecimal)
	if err != nil {
		return err
	}
	for {
		rec, err := r.Read()
		if err == io.EOF {
			return nil
		}
		if err != nil {
			return err
		}
		if err := w.Write(rec); err != nil {
			return err
		}
	}
}

func readGzip(path string) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	// BGZF is a series of gzip members; the multistream gzip reader decompresses it (biogo's index readers
	// expect the caller to decompress).
	gz, err := gzip.NewReader(f)
	if err != nil {
		return nil, err
	}
	return io.ReadAll(gz)
}

func fakeHeader(n int) (*sam.Header, []*sam.Reference, error) {
	refs := make([]*sam.Reference, n)
	for i := range refs {
		r, err := sam.NewReference(fmt.Sprintf("r%d", i), "", "", 1<<29, nil, nil)
		if err != nil {
			return nil, nil, err
		}
		refs[i] = r
	}
	h, err := sam.NewHeader(nil, refs)
	return h, refs, err
}

func summary(out *bufio.Writer, n int, stats func(int) (index.ReferenceStats, bool), unmapped func() (uint64, bool),
	chunks func(int) ([]bgzf.Chunk, error)) error {
	fmt.Fprintf(out, "refs\t%d\n", n)
	for i := 0; i < n; i++ {
		if s, ok := stats(i); ok {
			fmt.Fprintf(out, "stat\t%d\t%d\t%d\n", i, s.Mapped, s.Unmapped)
		} else {
			fmt.Fprintf(out, "stat\t%d\t-\t-\n", i)
		}
	}
	u, _ := unmapped()
	fmt.Fprintf(out, "no_coor\t%d\n", u)
	for i := 0; i < n; i++ {
		cs, err := chunks(i)
		if errors.Is(err, index.ErrInvalid) {
			// biogo's BAI/TBI query returns ErrInvalid for a reference without data; htslib returns no chunks.
			cs, err = nil, nil
		}
		if err != nil {
			fmt.Fprintf(out, "chunks\t%d\terror\n", i)
			continue
		}
		parts := make([]string, len(cs))
		for j, c := range cs {
			parts[j] = fmt.Sprintf("%d-%d", voff(c.Begin), voff(c.End))
		}
		fmt.Fprintf(out, "chunks\t%d\t%s\n", i, strings.Join(parts, ","))
	}
	return nil
}

func voff(o bgzf.Offset) uint64 { return uint64(o.File)<<16 | uint64(o.Block) }
