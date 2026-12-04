# git-cleaner

[![CI](https://github.com/isumitjha/git-cleaner/actions/workflows/ci.yml/badge.svg)](https://github.com/isumitjha/git-cleaner/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Every merged pull request leaves a local branch behind. A few months later `git branch` scrolls off the screen, and cleaning up by hand means checking each branch, where one wrong `git branch -D` throws away work that was never merged. `git-cleaner` lists the branches that are fully merged into your default branch and, only when you ask, deletes them with `git branch -d`, which refuses to delete unmerged work. Branches of squash-merged pull requests are found too, once git knows their remote branch was deleted.

## Install

Requires Python 3.13+ and git.

```sh
uv tool install git+https://github.com/isumitjha/git-cleaner
```

Because the command is named `git-cleaner`, git also runs it as `git cleaner`.

## Usage

```console
$ git-cleaner
Merged into main:
  feature/login    3 weeks ago   Add login form
  fix/readme-typo  3 months ago  Fix typo in README
$ echo $?
1

$ git-cleaner --delete
Merged into main:
  feature/login    3 weeks ago   Add login form
  fix/readme-typo  3 months ago  Fix typo in README
Delete 2 branches with `git branch -d`? [y/N] y
Deleted branch feature/login (was e60b285).
Deleted branch fix/readme-typo (was c0e53e5).

$ git-cleaner path/to/repo --delete --yes    # no prompt, for scripts
```

Each line shows a branch, the age of its last commit and that commit's subject. The default branch is the local branch that `origin/HEAD` points to, else `main`, else `master`. A branch counts as merged when its last commit is part of the local default branch, so update that first (`git pull`).

| Exit code | Meaning |
| --------- | ------- |
| 0 | Nothing left to clean: none found, or all of them were deleted |
| 1 | Listed branches remain, for example in report mode, after declining the prompt, or when a deletion was refused or skipped |
| 2 | Invalid options, not a git repository, no default branch, or git is missing or failed |

### Squash- and rebase-merged pull requests

A squash or rebase merge puts new commits on the default branch, so git never sees the pull request's branch as merged. Once the host deletes the remote branch, the local branch's upstream is gone, and `git-cleaner` lists it separately. It never fetches by itself: run `git fetch --prune` first so git knows which remote branches were deleted.

```console
$ git fetch --prune && git-cleaner
Merged into main:
  feature/login    3 weeks ago   Add login form
  fix/readme-typo  3 months ago  Fix typo in README
Upstream gone, not merged into main:
  feature/search   5 days ago    Add search box
```

`--delete` keeps these branches, because deleting them takes `git branch -D`. Add `--force` to delete them too, once you have checked the list: `-D` also discards commits that were never pushed.

### Long-lived branches

Branches such as `develop` or `release/*` are often fully merged right after a release, but you want to keep them. `--keep` takes a branch name or a shell-style pattern, in which `*` also matches `/`, and can be repeated; matching branches are never listed or deleted. Quote patterns so the shell leaves them alone.

```sh
git-cleaner --keep develop --keep 'release/*' --delete
```

### Old unmerged branches

`--stale DAYS` also lists unmerged branches whose last commit is more than DAYS days old, such as abandoned experiments. They are only reported: neither `--delete` nor `--force` deletes them, because they may hold the only copy of some work. Delete the ones you are sure about with `git branch -D`.

```console
$ git-cleaner --stale 90
Merged into main:
  feature/login    3 weeks ago   Add login form
  fix/readme-typo  3 months ago  Fix typo in README
Upstream gone, not merged into main:
  feature/search   5 days ago    Add search box
Unmerged, last commit over 90 days ago (report only):
  spike/graphql    9 months ago  Try a GraphQL client
```

## Safety

- Read-only unless you pass `--delete`, and `--delete` asks first unless you add `--yes`. Only `y` or `yes`, in any case, counts as a yes; anything else, or no input at all, means no.
- Deletes merged branches with `git branch -d`. git itself refuses to delete a branch that is not merged into its upstream branch, or into the current branch when there is no upstream to check, so run `--delete` from the default branch.
- Uses `git branch -D` only for branches whose upstream on a remote is gone, and only with `--force`. A branch that tracks a local branch, such as `develop`, is never listed as gone.
- Never deletes the branches that `--stale` reports.
- Never lists the default branch, a branch that is checked out here or in another worktree, or a branch that matches `--keep`. A branch in the middle of a rebase can still be listed, because HEAD is detached until the rebase ends, but git refuses to delete it.
- Skips, with a warning, a branch whose name differs from another branch's only in case, such as `Feature` and `feature`. On a case-insensitive file system, the default on macOS and Windows, git can read one from the other's file and delete the wrong branch, even a checked-out one.
- Right before deleting a branch, checks that it still points to the commit that was listed, and skips it otherwise.
- git prints the commit each deleted branch pointed to; `git branch <name> <commit>` brings it back.
- Never contacts a remote. Only a `git` found in an absolute `PATH` entry is run, never one from a relative entry such as `.`, with a fixed argument list (no shell) and a 30-second timeout.
- Drops non-printable characters from branch names, commit subjects and git's messages before printing them, so they cannot send escape sequences to the terminal.

## Development

```sh
uv sync
uv run ruff check . && uv run ruff format --check . && uv run ty check
uv run pytest
```

Tests build throwaway repositories with the real `git`, isolated from your git config, so they run offline. See [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
