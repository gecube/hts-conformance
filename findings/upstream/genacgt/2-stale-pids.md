Title: PipelineRunner signals the PIDs of tools that have already exited

Hi Oleg,

Georg here (I opened #1). While porting samtools to Rust and Go as an experiment, I also read GenACGT's pipeline engine, and a few things came up. Most of the work was done by Claude Opus 5.5 on my Mac; I directed it, checked the results, and reran every reproduction below myself. I'm filing this to record what was found; a possible fix is at the end.

**Summary:** `runChain` removes a chain's processes from `running` only after every tool of the chain has exited ([PipelineEngine.swift#L629](https://github.com/Okungurov/GenACGT/blob/9d6567c9664c3372b80a806bf5eef31797fddd39/Sources/GenACGTKit/PipelineEngine.swift#L629)), while `pause`, `resume`, `cancel` and `cancelRunningAfterFailure` signal everything in `running`, and `toolSamples` reads the memory of each PID. When the first tool of a pipe exits early, Foundation reaps it and macOS may give its PID to another process; a pause (the memory guard's or the person's) or a cancel then sends SIGSTOP or SIGTERM to that process.

We forced the PID reuse to show it. The chain is `sh -c 'exit 0' | sleep 600`; `sh` is reaped after 0.05 s but its PID stays in `running`. A helper forks until the kernel hands that PID to a `sleep` of our own (the sentinel; about 98,000 forks, 81 s), and only then does the test call `runner.pause()`:

```
[2] attempt 1: running = [11338, 11339]; sh pid 11338 reaped (kill(pid,0) = ESRCH) after 0.05 s; still in running: true
[2] attempt 1: helper: HIT 11338 98270 81.6 (wall 81.64 s)
[2] attempt 1: PID 11338 now holds our sentinel: 11338     1 S    00:00 sleep 777.437898
[2] attempt 1: before pause: sentinel stat=S, chain's sleep stat=S
[2] attempt 1: after runner.pause(): sentinel stat=T, chain's sleep stat=T
[2] attempt 1: after runner.resume(): sentinel stat=S
```

The helper got the PID in 5 of 5 attempts; in the 4 where the test went on to pause (one was aborted by a bug in the harness), the unrelated process was stopped each time. In real runs the PID has to come round again while the rest of the chain still works, which needs the PID counter (99,999 on macOS) to wrap during one step: rare, but the build steps take hours and `minibwa | samtools sort` is such a chain (the aligner exits, sort goes on merging). The test pauses only after checking that the PID belongs to its own sentinel.

A possible fix: forget each process as soon as its termination is seen, not when the whole chain is done (the first and last hunks of the diff below; the middle hunk is for #4). With it, 300 ms into the same chain `running` holds only the `sleep` (without it, it also holds the reaped `sh`), and the full test suite passes (`swift test --no-parallel`: 451 tests).

<details><summary>Diff</summary>

```diff
diff --git a/Sources/GenACGTKit/PipelineEngine.swift b/Sources/GenACGTKit/PipelineEngine.swift
index 43aaf6a..879130b 100644
--- a/Sources/GenACGTKit/PipelineEngine.swift
+++ b/Sources/GenACGTKit/PipelineEngine.swift
@@ -539,6 +539,10 @@ public actor PipelineRunner {
         }
     }
 
+    private func processEnded(_ pid: Int32) {
+        running[pid] = nil
+    }
+
     private func cancelRunningAfterFailure() {
         for pid in running.keys { kill(pid, SIGCONT); kill(pid, SIGTERM) }
     }
@@ -604,6 +608,9 @@ public actor PipelineRunner {
                 }
                 return (index, stream)
             }
+            // A piece that runChains queued just before another piece failed gets here after the group was cancelled:
+            // started now, its tools would never be stopped or waited for.
+            if Task.isCancelled { throw PipelineError.cancelled }
             for (index, process) in processes.enumerated() {
                 do {
                     try process.run()
@@ -618,8 +625,13 @@ public actor PipelineRunner {
                 if isPaused { kill(process.processIdentifier, SIGSTOP) }
             }
             for (index, stream) in exits {
+                let pid = processes[index].processIdentifier
                 group.addTask {
-                    for await (status, reason) in stream { return (index, status, reason) }
+                    for await (status, reason) in stream {
+                        // The process is reaped: its PID may be reused, so pause and cancel must not signal it any more.
+                        await self.processEnded(pid)
+                        return (index, status, reason)
+                    }
                     return (index, -1, .uncaughtSignal)
                 }
             }
```

</details>

<details><summary>The test (Swift Testing; reapedPIDStaysInRunningAndIsSignalled needs REPRO2_CYCLE=1 and REPRO2_HELPER=pidcycle; reapedPIDLeavesRunning checks the fix)</summary>

```swift
import Darwin
import Foundation
import os
import Testing
@testable import GenACGTKit

// Reproductions for PipelineRunner problems. Not gated on bundled tools: they use system tools and a samtools 1.25 given by
// REPRO_SAMTOOLS. Run one at a time with --filter; everything they write goes under REPRO_DIR.

private let env = ProcessInfo.processInfo.environment
private let reproDir = URL(fileURLWithPath: env["REPRO_DIR"] ?? FileManager.default.temporaryDirectory.path, isDirectory: true)

private func newFolder(_ name: String) -> URL {
    let url = reproDir.appending(path: "\(name)-\(UUID().uuidString.prefix(8))", directoryHint: .isDirectory)
    try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
    return url
}

private func plan(_ title: String, _ steps: [PipelineStep], in folder: URL) -> PipelinePlan {
    PipelinePlan(kind: .prepare, title: title, steps: steps, outputs: [], environment: ProcessInfo.processInfo.environment,
                 workingDirectory: folder, logURL: folder.appending(path: "log.txt"))
}

/// Output of a short command (ps, the PID helper), stdout only.
private func output(_ path: String, _ arguments: [String]) -> String {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: path)
    process.arguments = arguments
    let pipe = Pipe()
    process.standardOutput = pipe
    process.standardError = FileHandle.nullDevice
    try? process.run()
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    return String(decoding: data, as: UTF8.self)
}

private func psLine(_ pid: Int32) -> String {
    output("/bin/ps", ["-o", "pid=,ppid=,stat=,etime=,command=", "-p", String(pid)]).trimmingCharacters(in: .whitespacesAndNewlines)
}

private func psStat(_ pid: Int32) -> String {
    output("/bin/ps", ["-o", "stat=", "-p", String(pid)]).trimmingCharacters(in: .whitespacesAndNewlines)
}

/// Live (not zombie) children of this test process whose command line contains `marker`.
private func liveChildren(marked marker: String) -> [(pid: Int32, line: String)] {
    let me = getpid()
    return output("/bin/ps", ["-A", "-o", "pid=,ppid=,stat=,command="]).split(separator: "\n").compactMap { row in
        let f = row.split(separator: " ", maxSplits: 3, omittingEmptySubsequences: true)
        guard f.count == 4, let pid = Int32(f[0]), let ppid = Int32(f[1]), ppid == me, !f[2].contains("Z"), f[3].contains(marker) else { return nil }
        return (pid, String(row))
    }
}

private func elapsed(since start: ContinuousClock.Instant) -> String {
    let d = ContinuousClock.now - start
    return String(format: "%.2f s", Double(d.components.seconds) + Double(d.components.attoseconds) / 1e18)
}

@Suite("Engine repros", .serialized)
struct EngineReproTests {
    @Test func reapedPIDStaysInRunningAndIsSignalled() async throws {
        let attempts = Int(env["REPRO2_ATTEMPTS"] ?? "") ?? 1
        let cycle = env["REPRO2_CYCLE"] == "1"
        let helper = env["REPRO2_HELPER"] ?? ""
        var hits = 0, misses = 0, stopped = 0
        for attempt in 1...attempts {
            let folder = newFolder("stalepid")
            let step = PipelineStep.run("exit | sleep", ToolCommand(URL(fileURLWithPath: "/bin/sh"), ["-c", "exit 0"]),
                                        ToolCommand(URL(fileURLWithPath: "/bin/sleep"), ["600"]))
            let runner = PipelineRunner(plan: plan("stale", [step], in: folder))
            let task = Task { await runner.run() }
            // Both tools started; then the first one exits and Foundation reaps it (kill(pid, 0) says ESRCH).
            var pids: [Int32] = []
            let start = ContinuousClock.now
            while pids.count < 2, ContinuousClock.now - start < .seconds(10) {
                pids = await runner.runningPIDs
                try await Task.sleep(for: .milliseconds(20))
            }
            try #require(pids.count == 2)
            var dead: Int32?
            while dead == nil, ContinuousClock.now - start < .seconds(10) {
                dead = pids.first { kill($0, 0) == -1 && errno == ESRCH }
                if dead == nil { try await Task.sleep(for: .milliseconds(20)) }
            }
            let target = try #require(dead)
            let sleeper = pids.first { $0 != target }!
            let stillListed = await runner.runningPIDs.contains(target)
            let samples = await runner.toolSamples().map(\.name)
            print("[2] attempt \(attempt): running = \(pids.sorted()); sh pid \(target) reaped (kill(pid,0) = ESRCH) after \(elapsed(since: start)); "
                  + "still in running: \(stillListed); toolSamples: \(samples); sleep pid \(sleeper): \(psLine(sleeper))")
            #expect(stillListed)

            if cycle {
                // Make a process of our own get the dead PID: the helper forks until the kernel hands it out; that child execs
                // `sleep <marker>`. Only if the PID holds exactly that sentinel is the runner asked to pause.
                let marker = "777.\(Int.random(in: 100_000...999_999))"
                let cycleStart = ContinuousClock.now
                let result = output(helper, [String(target), marker, "400000"]).trimmingCharacters(in: .whitespacesAndNewlines)
                print("[2] attempt \(attempt): helper: \(result) (wall \(elapsed(since: cycleStart)))")
                let fields = result.split(separator: " ")
                let holder = psLine(target)
                let ours = fields.first == "HIT" && Int32(fields[1]) == target && holder.hasSuffix("sleep \(marker)")
                if ours {
                    hits += 1
                    print("[2] attempt \(attempt): PID \(target) now holds our sentinel: \(holder)")
                    print("[2] attempt \(attempt): before pause: sentinel stat=\(psStat(target)), chain's sleep stat=\(psStat(sleeper))")
                    await runner.pause()
                    try await Task.sleep(for: .milliseconds(300))
                    let sentinelStat = psStat(target), sleeperStat = psStat(sleeper)
                    print("[2] attempt \(attempt): after runner.pause(): sentinel stat=\(sentinelStat), chain's sleep stat=\(sleeperStat)")
                    if sentinelStat.contains("T") { stopped += 1 }
                    #expect(sentinelStat.contains("T"))
                    await runner.resume()
                    try await Task.sleep(for: .milliseconds(300))
                    print("[2] attempt \(attempt): after runner.resume(): sentinel stat=\(psStat(target))")
                } else {
                    misses += 1
                    print("[2] attempt \(attempt): PID \(target) is not our sentinel (\(holder.isEmpty ? "free" : holder)): runner not paused")
                }
                // End the run without the runner signalling `target`: stop the chain's own sleep (our child) directly.
                kill(sleeper, SIGTERM)
                let outcome = await task.value
                print("[2] attempt \(attempt): run ended \(outcome)")
                // Then the sentinel, checked again to be ours.
                if ours, psLine(target).hasSuffix("sleep \(marker)") { kill(target, SIGKILL) }
            } else {
                kill(sleeper, SIGTERM)
                print("[2] attempt \(attempt): run ended \(await task.value)")
            }
            try? FileManager.default.removeItem(at: folder)
        }
        if cycle { print("[2] SUMMARY: \(attempts) attempts, \(hits) sentinel hits, \(misses) misses, \(stopped) sentinels stopped by runner.pause()") }
    }

    @Test func reapedPIDLeavesRunning() async throws {
        let folder = newFolder("stalepid-fixed")
        let step = PipelineStep.run("exit | sleep", ToolCommand(URL(fileURLWithPath: "/bin/sh"), ["-c", "exit 0"]),
                                    ToolCommand(URL(fileURLWithPath: "/bin/sleep"), ["600"]))
        let runner = PipelineRunner(plan: plan("stale-fixed", [step], in: folder))
        let task = Task { await runner.run() }
        try await Task.sleep(for: .milliseconds(300))
        let pids = await runner.runningPIDs
        let reaped = pids.filter { kill($0, 0) == -1 && errno == ESRCH }
        print("[2f] running after 300 ms: \(pids); of them already reaped: \(reaped)")
        #expect(pids.count == 1 && reaped.isEmpty)
        await runner.cancel()
        _ = await task.value
        try? FileManager.default.removeItem(at: folder)
    }
}
```

</details>

<details><summary>pidcycle.c (the PID helper)</summary>

```c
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
```

</details>

GenACGT 9d6567c (main), macOS 27.0.1 on a Mac16,7 (Apple M4 Pro), Xcode 27.0, Swift 6.4, samtools/htslib 1.25 built from the release tarballs (the version GenACGT bundles).
