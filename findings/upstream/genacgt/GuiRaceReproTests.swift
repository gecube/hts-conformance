import AppKit
import Foundation
import Testing
@testable import GenACGT
@testable import GenACGTKit

// Local repro of two races in the app target, with no window and no Homebrew.
//
// RunController (pause vs RAM guard), on a test store only:
//   APP_STORE=/tmp/<dir>/test.sqlite swift test --filter GuiRaceReproTests
// AppUpdater (second brew upgrade), with a stub brew under <prefix>/bin/brew and no APP_STORE:
//   GUI_RACE_BREW_PREFIX=/tmp/<dir>/brew swift test --filter GuiRaceReproTests
// Window length (optional): add GUI_RACE_WINDOW=200 (cycles) and GUI_RACE_LOAD=<n busy processes>.

private let environment = ProcessInfo.processInfo.environment
/// APP_STORE names a file under /tmp (`Store.isOverridden` and `Store.isTemporary`, read here without the main actor).
private let onTestStore: Bool = {
    let path = environment["APP_STORE"] ?? ""
    return path.hasPrefix("/tmp/") || path.hasPrefix("/private/tmp/")
}()
private let storeUnset = (environment["APP_STORE"] ?? "").isEmpty

@MainActor
private func settle(seconds: Double = 5, _ condition: () -> Bool) async {
    let end = Date.now.addingTimeInterval(seconds)
    while !condition(), Date.now < end { try? await Task.sleep(for: .milliseconds(20)) }
}

/// `ps` state letters of the run's tools: descendants of this process running `sleep 60`.
private func toolStates() -> [String] {
    let ps = Process()
    ps.executableURL = URL(fileURLWithPath: "/bin/ps")
    ps.arguments = ["-A", "-o", "pid=,ppid=,stat=,command="]
    let pipe = Pipe()
    ps.standardOutput = pipe
    guard (try? ps.run()) != nil else { return [] }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    ps.waitUntilExit()
    var rows: [(pid: Int32, ppid: Int32, stat: String, command: String)] = []
    for line in String(decoding: data, as: UTF8.self).split(separator: "\n") {
        let fields = line.split(separator: " ", maxSplits: 3, omittingEmptySubsequences: true)
        guard fields.count == 4, let pid = Int32(fields[0]), let ppid = Int32(fields[1]) else { continue }
        rows.append((pid, ppid, String(fields[2]), String(fields[3])))
    }
    var mine: Set<Int32> = [getpid()]
    var grew = true
    while grew {
        grew = false
        for row in rows where mine.contains(row.ppid) && !mine.contains(row.pid) { mine.insert(row.pid); grew = true }
    }
    return rows.filter { mine.contains($0.pid) && $0.command.hasSuffix("sleep 60") }.map(\.stat)
}

/// GitHub's answer for the update check: a release newer than anything.
nonisolated final class StubRelease: URLProtocol, @unchecked Sendable {
    static let body = #"{"tag_name":"v999.0","name":"999.0","html_url":"https://example.invalid/release","body":"stub","draft":false,"prerelease":false}"#
    override class func canInit(with request: URLRequest) -> Bool { request.url?.host() == "127.0.0.1" }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: "HTTP/1.1",
                                       headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(Self.body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

@MainActor
final class Flag { var on = true }

@Suite("GUI races, reproduced without the GUI", .serialized)
@MainActor
struct GuiRaceReproTests {
    /// The self-test's S-017 run: one step, `sleep 60`.
    private func startWaitRun() async throws -> AppModel {
        let model = AppModel(vault: Store.openVault())
        model.newSession()
        let id = try #require(model.selectedSessionID)
        let folder = Store.url.deletingLastPathComponent().appending(path: "run", directoryHint: .isDirectory)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let plan = PipelinePlan(kind: .prepare, title: "Wait", steps: [.run("Wait", ToolCommand(URL(fileURLWithPath: "/bin/sleep"), ["60"]))],
                                outputs: [], environment: [:], workingDirectory: folder, logURL: folder.appending(path: "wait.log"))
        model.runs.start(plan, session: id)
        await settle { toolStates().count == 1 }
        #expect(toolStates().count == 1, "the run's sleep started")
        return model
    }

    private func end(_ model: AppModel) async {
        model.runs.cancel()
        await settle(seconds: 10) { model.runs.active == nil }
        model.hardware.simulate(memory: nil)
    }

    private func critical(_ model: AppModel) {
        let physical = model.hardware.profile.physicalMemory
        model.hardware.simulate(memory: MemorySnapshot(physical: physical, used: physical / 100 * 97))
    }

    private func normal(_ model: AppModel) {
        let physical = model.hardware.profile.physicalMemory
        model.hardware.simulate(memory: MemorySnapshot(physical: physical, used: physical / 10))
    }

    /// The person clicks Pause while memory is critical; the guard's 2-second tick comes before the runner's `.paused`
    /// event is applied (`active.paused` is still false). The guard records the pause as its own and, when memory eases,
    /// resumes the run the person paused.
    @Test("A pause the person asked for is not undone by the RAM guard", .enabled(if: onTestStore))
    func userPauseSurvivesGuard() async throws {
        let model = try await startWaitRun()
        critical(model)
        model.runs.togglePause()      // the click
        model.runs.simulateGuard()    // the 2 s tick, before the `.paused` event
        await settle { model.runs.active?.paused == true && toolStates().allSatisfy { $0.hasPrefix("T") } }
        let byGuard = model.runs.active?.pausedByGuard
        let whilePaused = toolStates()
        normal(model)
        model.runs.simulateGuard()    // the next tick: memory eased
        try await Task.sleep(for: .milliseconds(500))
        let after = toolStates()
        let log = model.runs.active?.log.filter { $0.hasPrefix("# ") } ?? []
        print("REPRO pause+guard: pausedByGuard=\(String(describing: byGuard)) tools while paused=\(whilePaused) "
              + "after memory eased: paused=\(String(describing: model.runs.active?.paused)) tools=\(after) log=\(log)")
        #expect(byGuard == false, "the person's pause was taken for the guard's")
        #expect(model.runs.active?.paused == true, "the guard resumed a run the person paused")
        #expect(!after.isEmpty && after.allSatisfy { $0.hasPrefix("T") }, "the tools run again: \(after)")
        await end(model)
    }

    /// The same click and tick, memory staying critical: after two minutes the guard gives up waiting and resumes the run.
    @Test("A pause the person asked for is not undone after two minutes of critical memory", .enabled(if: onTestStore))
    func userPauseSurvivesLongPressure() async throws {
        let model = try await startWaitRun()
        critical(model)
        model.runs.togglePause()
        model.runs.simulateGuard()
        await settle { model.runs.active?.paused == true && toolStates().allSatisfy { $0.hasPrefix("T") } }
        model.runs.simulateGuard(pausedFor: MemoryGuard.longestPause + 1)   // still critical, two minutes on
        try await Task.sleep(for: .milliseconds(500))
        let after = toolStates()
        let log = model.runs.active?.log.filter { $0.hasPrefix("# ") } ?? []
        print("REPRO pause+guard, critical 2 min: paused=\(String(describing: model.runs.active?.paused)) tools=\(after) log=\(log)")
        #expect(model.runs.active?.paused == true, "the guard resumed a run the person paused")
        #expect(!after.isEmpty && after.allSatisfy { $0.hasPrefix("T") }, "the tools run again: \(after)")
        await end(model)
    }

    /// Control: the same, with the `.paused` event applied before the guard's tick. The person's pause holds.
    @Test("Control: a tick after the event leaves the person's pause alone", .enabled(if: onTestStore))
    func userPauseControl() async throws {
        let model = try await startWaitRun()
        critical(model)
        model.runs.togglePause()
        await settle { model.runs.active?.paused == true }
        model.runs.simulateGuard()
        normal(model)
        model.runs.simulateGuard()
        try await Task.sleep(for: .milliseconds(500))
        let after = toolStates()
        print("CONTROL pause then guard: pausedByGuard=\(String(describing: model.runs.active?.pausedByGuard)) paused=\(String(describing: model.runs.active?.paused)) tools=\(after)")
        #expect(model.runs.active?.paused == true)
        #expect(!after.isEmpty && after.allSatisfy { $0.hasPrefix("T") })
        await end(model)
    }

    /// How long `active.paused` lags behind the click: the window in which a guard tick (every 2 s) takes the pause over.
    @Test("Window between the click and the .paused event", .enabled(if: onTestStore && environment["GUI_RACE_WINDOW"] != nil))
    func window() async throws {
        let cycles = Int(environment["GUI_RACE_WINDOW"] ?? "") ?? 200
        let load = Int(environment["GUI_RACE_LOAD"] ?? "") ?? 0
        var busy: [Process] = []
        for _ in 0..<load {
            let yes = Process()
            yes.executableURL = URL(fileURLWithPath: "/usr/bin/yes")
            yes.standardOutput = FileHandle.nullDevice
            try yes.run()
            busy.append(yes)
        }
        defer { for yes in busy { yes.terminate(); yes.waitUntilExit() } }
        let model = try await startWaitRun()
        normal(model)
        let clock = ContinuousClock()
        var lags: [Double] = []
        for _ in 0..<cycles {
            let start = clock.now
            model.runs.togglePause()
            while model.runs.active?.paused != true { await Task.yield() }
            let lag = clock.now - start
            lags.append(Double(lag.components.attoseconds) / 1e15 + Double(lag.components.seconds) * 1000)
            model.runs.togglePause()
            while model.runs.active?.paused != false { await Task.yield() }
        }
        lags.sort()
        func pct(_ p: Double) -> Double { lags[min(lags.count - 1, Int(Double(lags.count) * p))] }
        let mean = lags.reduce(0, +) / Double(max(1, lags.count))
        print(String(format: "WINDOW load=%d cycles=%d lag ms: p50=%.3f p90=%.3f p99=%.3f max=%.3f mean=%.3f; chance a 2 s tick lands in it ≈ mean/2000 ms = %.4f%%",
                     load, cycles, pct(0.5), pct(0.9), pct(0.99), lags.last ?? 0, mean, mean / 2000 * 100))
        await end(model)
    }

    /// brew upgrade runs (Update Now, or the install by itself); GenACGT › Check for Updates… meanwhile turns `.installing`
    /// back into `.available` (GitHub still names the new version as newer than this process), and Update Now in the offer
    /// starts a second brew upgrade beside the first.
    @Test("Check for Updates during an install does not start a second brew upgrade",
          .enabled(if: storeUnset && environment["GUI_RACE_BREW_PREFIX"] != nil))
    func secondBrewUpgrade() async throws {
        let prefix = URL(fileURLWithPath: environment["GUI_RACE_BREW_PREFIX"]!, isDirectory: true)
        let log = prefix.appending(path: "brew.log")
        try? FileManager.default.removeItem(at: log)
        _ = NSApplication.shared                      // NSApp for `!NSApp.isActive` after an install
        // A cask install: its optApp is nil, so `start` links nothing into /Applications.
        AppUpdater.homebrew = HomebrewInstall(kind: .cask, prefix: prefix)
        AppUpdater.current = AppVersion("26.3")         // the test runner has no CFBundleShortVersionString
        URLProtocol.registerClass(StubRelease.self)
        UserDefaults.standard.register(defaults: [AppUpdater.testURLKey: "http://127.0.0.1:9/latest"])
        defer {
            URLProtocol.unregisterClass(StubRelease.self)
            UserDefaults.standard.removeObject(forKey: AppUpdater.lastCheckKey)
        }
        print("UPDATER current=\(String(describing: AppUpdater.current)) releaseURL=\(String(describing: AppUpdater.releaseURL))")
        let quiet = Flag()
        let updater = AppUpdater()
        updater.start { quiet.on }                    // the app's own start; its loop first looks after 30 s
        let release = AppRelease(tag: "v999.0", name: "999.0", page: URL(string: "https://example.invalid/release")!)
        let first = Task { await updater.install(release, announce: false) }
        await settle { if case .installing = updater.state { true } else { false } }
        try await Task.sleep(for: .milliseconds(300))
        await updater.check(announce: false)          // Check for Updates… (announce shows the offer; its Update Now is below)
        let afterCheck = updater.state
        let second = Task { await updater.install(release, announce: true) }
        try await Task.sleep(for: .milliseconds(500))
        quiet.on = false                              // so neither install restarts this test process when it ends
        await first.value
        await second.value
        let lines = ((try? String(contentsOf: log, encoding: .utf8)) ?? "").split(separator: "\n").map(String.init)
        let starts = lines.filter { $0.hasPrefix("start ") }
        var overlap = false
        let spans: [(Double, Double)] = lines.filter { $0.hasPrefix("span ") }.compactMap {
            let f = $0.split(separator: " ")
            guard f.count >= 4, let a = Double(f[2]), let b = Double(f[3]) else { return nil }
            return (a, b)
        }
        if spans.count >= 2 { overlap = spans[1].0 < spans[0].1 && spans[0].0 < spans[1].1 }
        print("REPRO updater: state after check=\(afterCheck) final=\(updater.state) brew runs=\(starts.count) overlapping=\(overlap)\n" + lines.joined(separator: "\n"))
        #expect(starts.count == 1, "\(starts.count) brew upgrade processes")
    }
}
