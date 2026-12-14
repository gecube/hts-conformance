# Writes probaln_pr1.c: htslib's probaln.c with one added line that keeps Pr1 in a global, and the function renamed.
import sys
t = open(sys.argv[1]).read()
old = "        Pr1 += -4.343 * log(p * l_ref * l_query);\n"
assert t.count(old) == 1
t = t.replace(old, old + "        probaln_last_pr1 = Pr1; /* added */\n")
t = t.replace("static float g_qual2prob[256];\n", "static float g_qual2prob[256];\ndouble probaln_last_pr1; /* added */\n", 1)
t = t.replace("int probaln_glocal(", "int probaln_glocal_pr1(", 1)
open(sys.argv[2], "w").write(t)
