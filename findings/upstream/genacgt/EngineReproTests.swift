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

    // MARK: 1. samtools flagstat -@ N on a BAM cut inside its first BGZF block hangs the step

    @Test func flagstatOnBAMCutInFirstBlockHangsTheStep() async throws {
        let samtools = URL(fileURLWithPath: env["REPRO_SAMTOOLS"] ?? "")
        let source = URL(fileURLWithPath: env["REPRO_SMALL_BAM"] ?? "")
        try #require(FileManager.default.isExecutableFile(atPath: samtools.path), "REPRO_SAMTOOLS")
        let runs = Int(env["REPRO1_RUNS"] ?? "") ?? 1
        let watchdog = Double(env["REPRO1_WATCHDOG"] ?? "") ?? 20
        var hung = 0
        for attempt in 1...runs {
            let folder = newFolder("flagstat")
            let bam = folder.appending(path: "cut.bam")
            try Data(try Data(contentsOf: source).prefix(200)).write(to: bam)
            // The step GenACGT builds for Archive as CRAM / Check CRAM against BAM ("Count the BAM's reads").
            let reference = ReferenceStatus(fasta: folder.appending(path: "ref.fa"), compression: .none, contigs: nil, identity: nil,
                                            hasFAI: true, hasBWAIndex: false, bwaIndexBytes: 0, hasDict: false)
            let tools = ToolSet(samtools: samtools, bcftools: URL(fileURLWithPath: "/usr/bin/false"), bwa: URL(fileURLWithPath: "/usr/bin/false"),
                                environment: ProcessInfo.processInfo.environment)
            let steps = Pipelines.cramCheckSteps(bam: bam, output: folder.appending(path: "out.cram"), reference: reference,
                                                 threads: env["REPRO1_THREADS"] ?? "4", gb: 0.001, work: folder, tools: tools)
            let step = steps[0]
            guard case .chains(let chains, _) = step.work else { Issue.record("not a chain step"); return }
            if attempt == 1 { print("[1] step: \(step.title)\n[1] command: \(chains[0].display)") }
            let runner = PipelineRunner(plan: plan("flagstat", [step], in: folder))
            let done = OSAllocatedUnfairLock(initialState: false)
            let start = ContinuousClock.now
            let task = Task { let outcome = await runner.run(); done.withLock { $0 = true }; return outcome }
            while !done.withLock({ $0 }), ContinuousClock.now - start < .seconds(watchdog) { try await Task.sleep(for: .milliseconds(100)) }
            let finished = done.withLock { $0 }
            let pids = await runner.runningPIDs
            print("[1] run \(attempt): run() finished within \(watchdog) s: \(finished); tools still running: "
                  + pids.map { psLine($0) }.joined(separator: " ; "))
            if !finished { hung += 1 }
            await runner.cancel()
            let outcome = await task.value
            print("[1] run \(attempt): after cancel(): \(outcome) in \(elapsed(since: start))")
            try? FileManager.default.removeItem(at: folder)
        }
        print("[1] SUMMARY: \(hung) of \(runs) runs had not finished after \(watchdog) s")
        #expect(hung == runs)
    }

    // MARK: 2. A reaped tool's PID stays in `running` and is signalled by pause/resume/cancel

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

    // MARK: 3. A piece started just before another fails runs on with nobody owning it

    @Test func failingPieceLeavesQueuedPiecesRunning() async throws {
        let runs = Int(env["REPRO3_RUNS"] ?? "") ?? 50
        let parallel = Int(env["REPRO3_PARALLEL"] ?? "") ?? 2
        let okCount = parallel - 1
        let marker = "20.\(Int.random(in: 100_000...999_999))"
        let sleep = URL(fileURLWithPath: "/bin/sleep"), sh = URL(fileURLWithPath: "/bin/sh")
        let chains = (0..<okCount).map { _ in CommandChain([ToolCommand(sleep, ["0.2"])]) }
            + [CommandChain([ToolCommand(sh, ["-c", "sleep 0.2; exit 1"])])]
            + (0..<(2 * parallel)).map { _ in CommandChain([ToolCommand(sleep, [marker])]) }
        print("[3] parallel \(parallel), pieces: " + chains.map(\.display).joined(separator: " , "))
        var withLeftovers = 0, leftoverTotal = 0
        var outcomes: [String: Int] = [:]
        let folder = newFolder("orphans")
        for run in 1...runs {
            let runner = PipelineRunner(plan: plan("orphans", [PipelineStep("pieces", .chains(chains, parallel: parallel))], in: folder))
            let start = ContinuousClock.now
            let outcome = await runner.run()
            let took = elapsed(since: start)
            outcomes[String(describing: outcome).prefix(40).description, default: 0] += 1
            let left = liveChildren(marked: marker)
            let listed = await runner.runningPIDs
            if !left.isEmpty {
                withLeftovers += 1
                leftoverTotal += left.count
                print("[3] run \(run): \(outcome) in \(took); runner.runningPIDs=\(listed); live children after run(): "
                      + left.map(\.line).joined(separator: " ; "))
            }
            // Clean up our own leftovers (children of this process carrying this test's marker).
            for child in left { kill(child.pid, SIGKILL) }
        }
        try await Task.sleep(for: .milliseconds(300))
        let stragglers = liveChildren(marked: marker)
        for child in stragglers { kill(child.pid, SIGKILL) }
        try? FileManager.default.removeItem(at: folder)
        print("[3] SUMMARY: parallel \(parallel): \(withLeftovers) of \(runs) runs left marked tools running after run() returned "
              + "(\(leftoverTotal) processes); outcomes \(outcomes); stragglers at end \(stragglers.count)")
    }
    /// With processEnded: once the first tool of the pipe has exited, its PID is gone from `running`.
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
