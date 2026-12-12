// Opens a BAM, turns on one decompression thread, reads the header.
#include <stdio.h>
#include <htslib/sam.h>
#include <htslib/hts.h>

int main(int argc, char **argv) {
    htsFile *fp = hts_open(argv[1], "r");
    if (!fp) { fprintf(stderr, "open failed\n"); return 1; }
    if (argc > 2 && hts_set_threads(fp, 1) < 0) { fprintf(stderr, "threads failed\n"); return 1; }
    sam_hdr_t *h = sam_hdr_read(fp);
    printf("sam_hdr_read returned %s\n", h ? "a header" : "NULL");
    if (h) sam_hdr_destroy(h);
    hts_close(fp);
    return 0;
}
