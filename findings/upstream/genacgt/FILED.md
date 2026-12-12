# Filed in Okungurov/GenACGT, 12 Dec 2026, from gecube

- PR: https://github.com/Okungurov/GenACGT/pull/1 (README minimum macOS 26; engine tests run in CI)
- 1-flagstat-hang.md: https://github.com/Okungurov/GenACGT/issues/2
- 2-stale-pids.md: https://github.com/Okungurov/GenACGT/issues/3
- 3-orphaned-tools.md: https://github.com/Okungurov/GenACGT/issues/4
- 4-pause-guard.md: https://github.com/Okungurov/GenACGT/issues/5
- 5-updater-double-brew.md: https://github.com/Okungurov/GenACGT/issues/6
- pr-runner-reaped-pids-and-cancel.md: https://github.com/Okungurov/GenACGT/pull/7 (fixes #3 and #4, with RunnerSignalTests; 13 Dec 2026)
- pr-pause-guard-and-update-check.md: https://github.com/Okungurov/GenACGT/pull/8 (fixes #5 and #6 with the two holes the TLA+ model found closed; 13 Dec 2026)

#3 and #4 were filed first with #ISSUE_B/#ISSUE_C placeholders and L533 (a failed local edit did not stop the filing); corrected by an edit a minute later.

#5 and #6 were reproduced without the GUI and without Homebrew: a test target with `@testable import GenACGT` (GuiRaceReproTests.swift; the target and two test seams in gui-race-test-seams.patch; a stub brew, brew-stub.zsh). gui-race-fixes.patch fixes both: the repros pass and so do the 451 existing tests.

Not drafted: brew upgrade while a run can start (install checks isQuiet() once). Formula: the old Cellar copy stays (cleanup held back), no effect. Cask: by reading Homebrew 7.0.20 (not run), the upgrade moves /Applications/GenACGT.app away and purges it, so a run started meanwhile would get the new version's tools, or none during the swap; unverified.

Both PR branches are one commit each on 9d6567c (`git commit -s`, no Co-Authored-By); full `swift test --no-parallel` passed on each before opening (453 and 451 tests). The TLA+ model and the app-level repro tests for the PRs are kept locally (genacgt-tla).
