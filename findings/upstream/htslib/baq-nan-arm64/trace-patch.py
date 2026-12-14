# Adds an env-gated trace (PROBALN_TRACE) to a COPY of htslib 1.25: probaln.c prints probaln_glocal's inputs and the
# scaling factors s[] when Pr1 + .499 is outside int's range (and when the MAP q's argument is), realn.c prints which read.
import sys
root = sys.argv[1]
p = root + "/probaln.c"; t = open(p).read()
old = "        Pr = (int)(Pr1 + .499);\n"
new = old + """        if (getenv("PROBALN_TRACE") && !(Pr1 + .499 > -2147483649.0 && Pr1 + .499 < 2147483648.0)) {
            int ii;
            probaln_trace_hits++;
            fprintf(stderr, "PROBALN Pr1=%g (%a) Pr=%d l_ref=%d l_query=%d bw=%d d=%g e=%g\\n", Pr1, Pr1, Pr, l_ref, l_query, c->bw, c->d, c->e);
            fprintf(stderr, "static const uint8_t ref[%d] = {", l_ref);
            for (ii = 0; ii < l_ref; ii++) fprintf(stderr, "%s%d", ii ? "," : "", ref[ii]);
            fprintf(stderr, "};\\nstatic const uint8_t query[%d] = {", l_query);
            for (ii = 0; ii < l_query; ii++) fprintf(stderr, "%s%d", ii ? "," : "", query[ii]);
            fprintf(stderr, "};\\nstatic const uint8_t qual[%d] = {", l_query);
            for (ii = 0; ii < l_query; ii++) fprintf(stderr, "%s%d", ii ? "," : "", iqual ? iqual[ii] : 30);
            fprintf(stderr, "};\\n/* s[0..%d]:", l_query + 1);
            for (ii = 0; ii <= l_query + 1; ii++) fprintf(stderr, " %d:%g", ii, s[ii]);
            fprintf(stderr, " */\\n");
        }
"""
assert t.count(old) == 1; t = t.replace(old, new)
old = "        if (q) k = (int)(-4.343 * log(1. - max) + .499), q[i-1] = k > 100? 99 : k;\n"
new = """        if (q && getenv("PROBALN_TRACE") && !(-4.343 * log(1. - max) + .499 < 2147483648.0)) fprintf(stderr, "PROBALN_Q i=%d max=%a arg=%g\\n", i - 1, max, -4.343 * log(1. - max) + .499);
""" + old
assert t.count(old) == 1; t = t.replace(old, new)
old = "static float g_qual2prob[256];\n"
assert t.count(old) == 1; t = t.replace(old, old + "int probaln_trace_hits;\n")
open(p, "w").write(t)
p = root + "/realn.c"; t = open(p).read()
old = """        if (probaln_glocal(tref, xe-xb, tseq, c->l_qseq, qual,
                           &conf, state, q) == INT_MIN) {
            goto fail;
        }
"""
new = """        int trace_before = probaln_trace_hits;
        int trace_ret = probaln_glocal(tref, xe-xb, tseq, c->l_qseq, qual,
                           &conf, state, q);
        if (probaln_trace_hits != trace_before)
            fprintf(stderr, "REALN read=%s flag=%d pos=%lld mpos=%lld isize=%lld probaln_glocal=%d -> %s\\n", bam_get_qname(b), c->flag,
                    (long long)c->pos + 1, (long long)c->mpos + 1, (long long)c->isize, trace_ret, trace_ret == INT_MIN ? "fail, no BAQ" : "BAQ applied");
        if (trace_ret == INT_MIN) {
            goto fail;
        }
"""
assert t.count(old) == 1; t = t.replace(old, new)
old = "#include <stdlib.h>\n"
assert old in t; t = t.replace(old, old + "#include <stdio.h>\nextern int probaln_trace_hits;\n", 1)
open(p, "w").write(t)
print("patched", root)
