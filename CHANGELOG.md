# Changelog

Notable changes to this project. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.0]

### Added

- List branches whose upstream is gone (`[gone]` after `git fetch --prune`), such as those of squash-merged pull requests. `--delete --force` deletes them with `git branch -D`; without `--force` they are kept.
- `--keep PATTERN`, repeatable, protects long-lived branches such as `develop` or `release/*`: matching branches are never listed or deleted.
- `--stale DAYS` reports unmerged branches whose last commit is older than DAYS days. They are never deleted, not even with `--force`.

## [0.1.0]

### Added

- List local branches that are fully merged into the default branch (`origin/HEAD`, else `main` or `master`), with the age and subject of their last commit.
- `--delete` deletes them with `git branch -d` after a y/N prompt; `--yes` skips the prompt.
- Never lists the default branch or a branch checked out in any worktree, and never contacts a remote.
- Skips branches whose names differ only in case, which git can mix up on a case-insensitive file system, and deletes a branch only while it still points to the commit that was listed.
- Runs only a `git` found in an absolute `PATH` entry, and drops non-printable characters from anything git prints before showing it.
- Exit codes for scripts: 0 when nothing is left to clean, 1 when merged branches remain, 2 on errors.
