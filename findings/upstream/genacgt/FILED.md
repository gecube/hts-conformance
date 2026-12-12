# Filed in Okungurov/GenACGT, 12 Dec 2026, from gecube

- PR: https://github.com/Okungurov/GenACGT/pull/1 (README minimum macOS 26; engine tests run in CI)
- 1-flagstat-hang.md: https://github.com/Okungurov/GenACGT/issues/2
- 2-stale-pids.md: https://github.com/Okungurov/GenACGT/issues/3
- 3-orphaned-tools.md: https://github.com/Okungurov/GenACGT/issues/4
- 4-pause-guard.md: https://github.com/Okungurov/GenACGT/issues/5
- 5-updater-double-brew.md: https://github.com/Okungurov/GenACGT/issues/6

#3 and #4 were filed first with #ISSUE_B/#ISSUE_C placeholders and L533 (a failed local edit did not stop the filing); corrected by an edit a minute later.

#5 and #6 were reproduced without the GUI and without Homebrew: a test target with `@testable import GenACGT` (GuiRaceReproTests.swift; the target and two test seams in gui-race-test-seams.patch; a stub brew, brew-stub.zsh). gui-race-fixes.patch fixes both: the repros pass and so do the 451 existing tests.

Not drafted: brew upgrade while a run can start (install checks isQuiet() once). Formula: the old Cellar copy stays (cleanup held back), no effect. Cask: by reading Homebrew 7.0.20 (not run), the upgrade moves /Applications/GenACGT.app away and purges it, so a run started meanwhile would get the new version's tools, or none during the swap; unverified.
