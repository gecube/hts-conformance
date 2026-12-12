// pidcycle <target> <marker> <max-forks>
// Forks short-lived children until the kernel hands out PID <target>. The child that gets it execs
// "/bin/sleep <marker>" and stays (the sentinel); every other child exits at once and is reaped.
// Prints one line: "HIT <pid> <forks> <seconds>" or "MISS <why> <forks> <seconds> <last-pid>".
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }

int main(int argc, char **argv) {
    if (argc != 4) { fprintf(stderr, "usage: pidcycle target marker max\n"); return 64; }
    pid_t target = (pid_t)atoi(argv[1]);
    const char *marker = argv[2];
    long max = atol(argv[3]);
    double t0 = now();
    long forks = 0;
    pid_t last = 0;
    for (;;) {
        if (forks >= max) { printf("MISS limit %ld %.1f %d\n", forks, now() - t0, last); return 2; }
        pid_t p = fork();
        if (p < 0) { if (errno == EAGAIN) { usleep(2000); continue; } perror("fork"); return 1; }
        if (p == 0) {
            if (getpid() == target) {
                // The sentinel must not hold the caller's pipe open.
                int null = open("/dev/null", O_RDWR); dup2(null, 0); dup2(null, 1); dup2(null, 2); if (null > 2) close(null);
                execl("/bin/sleep", "sleep", marker, (char *)NULL); _exit(127);
            }
            _exit(0);
        }
        forks++;
        if (p == target) { printf("HIT %d %ld %.1f\n", p, forks, now() - t0); fflush(stdout); return 0; }
        waitpid(p, NULL, 0);
        // The counter went past the target without giving it to us (someone else took it, or it is in use).
        if (last != 0 && ((last < target && p > target) || (last > p && (target > last || target < p)))) {
            printf("MISS passed %ld %.1f %d\n", forks, now() - t0, p);
            return 3;
        }
        last = p;
    }
}
