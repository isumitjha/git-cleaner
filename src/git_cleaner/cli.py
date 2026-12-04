"""List local git branches that are merged into the default branch, and delete them safely."""

import argparse
import os
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from importlib.metadata import version

# Every field ends with NUL, so a record ends with NUL + newline, which no commit subject or
# worktree path can contain.
FORMAT = (
    "%(refname:lstrip=2)%00%(objectname)%00%(worktreepath)%00"
    "%(committerdate:relative)%00%(contents:subject)%00"
)


class GitError(Exception):
    pass


@dataclass(frozen=True)
class Branch:
    name: str
    commit: str
    checked_out: bool
    age: str
    subject: str


def printable(text: str) -> str:
    """Drop non-printable characters except newlines, so text from git (a branch name, a commit
    subject) cannot send escape sequences or bidi overrides to the terminal."""
    return "".join(char for char in text if char.isprintable() or char == "\n")


def git(repo: str, *args: str, ok: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess[str]:
    # Only absolute PATH entries: a relative one such as "." would run a `git` planted in the
    # current folder, which may be an untrusted repository.
    entries = os.environ.get("PATH", os.defpath).split(os.pathsep)
    executable = shutil.which("git", path=os.pathsep.join(filter(os.path.isabs, entries)))
    if not executable:
        raise GitError("git was not found on PATH")
    try:
        result = subprocess.run(
            [executable, "-C", repo, *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise GitError(f"could not run git: {exc}") from exc
    if result.returncode not in ok:
        raise GitError(result.stderr.strip() or f"git {args[0]} exited with {result.returncode}")
    return result


def local_branches(repo: str) -> list[Branch]:
    output = git(repo, "for-each-ref", f"--format={FORMAT}", "refs/heads/").stdout
    records = (record.split("\0") for record in output.split("\0\n") if record)
    return [
        Branch(name, commit, bool(worktree), age, subject)
        for name, commit, worktree, age, subject in records
    ]


def worktree_branches(repo: str) -> set[str]:
    """The branches that worktrees have checked out, spelled as their HEAD spells them."""
    prefix = "branch refs/heads/"
    lines = git(repo, "worktree", "list", "--porcelain").stdout.split("\n")
    return {line.removeprefix(prefix) for line in lines if line.startswith(prefix)}


def skip_case_clashes(branches: list[Branch], names: set[str]) -> list[Branch]:
    """`branches` without those whose name differs from one of `names` only in case. On a
    case-insensitive file system git can read refs/heads/Feature from the file of `feature`, and
    its check for checked-out branches is case-sensitive, so deleting one can delete the other."""
    folded = Counter(name.casefold() for name in names)
    for branch in branches:
        if folded[branch.name.casefold()] > 1:
            reason = "another branch name differs only in case, so git could delete the wrong one"
            print(printable(f"git-cleaner: skipped {branch.name}: {reason}"), file=sys.stderr)
    return [branch for branch in branches if folded[branch.name.casefold()] == 1]


def default_branch(repo: str, names: set[str]) -> str:
    """The local branch that origin/HEAD points to, else main, else master."""
    remote_head = git(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", ok=(0, 1))
    for name in (remote_head.stdout.strip().removeprefix("refs/remotes/origin/"), "main", "master"):
        if name in names:
            return name
    raise GitError(
        "cannot find the default branch: no local branch matches origin/HEAD, main or master"
    )


def merged_into(repo: str, branch: str) -> set[str]:
    args = ["for-each-ref", f"--merged=refs/heads/{branch}", "--format=%(refname:lstrip=2)"]
    return set(git(repo, *args, "refs/heads/").stdout.split("\n"))


def render(title: str, branches: list[Branch]) -> str:
    names = [printable(branch.name) for branch in branches]  # aligned as they will be shown
    name_width = max(len(name) for name in names)
    age_width = max(len(branch.age) for branch in branches)
    rows = [
        f"  {name:<{name_width}}  {branch.age:<{age_width}}  {branch.subject}".rstrip()
        for name, branch in zip(names, branches, strict=True)
    ]
    return printable("\n".join([f"{title}:", *rows]))


def confirm(question: str) -> bool:
    if sys.stdin is None:  # closed, as with `<&-`: no answer is never a yes
        return False
    try:
        answer = input(f"{question} [y/N] ")
    except EOFError:  # end of input, as in a script without --yes: never take that as a yes
        print()
        return False
    return answer.strip().lower() in ("y", "yes")


def delete(repo: str, branch: Branch) -> bool:
    sys.stdout.flush()  # so that a pipe gets the listing before git's messages on stderr
    # Only delete the commit that was listed: the branch may have moved since, or its name may
    # resolve through another branch's file on a case-insensitive file system.
    current = git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch.name}", ok=(0, 1))
    if current.stdout.strip() != branch.commit:
        reason = "it does not point to the commit that was listed"
        print(printable(f"git-cleaner: skipped {branch.name}: {reason}"), file=sys.stderr)
        return False
    # git refuses to delete a branch that is not merged into its upstream, or into HEAD when the
    # upstream is unset or gone. Its messages are shown: "(was 1a2b3c4)" restores a branch.
    result = git(repo, "branch", "-d", "--", branch.name, ok=(0, 1))
    print(printable(result.stdout), end="")
    print(printable(result.stderr), end="", file=sys.stderr)
    return result.returncode == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="git-cleaner",
        description="List local branches that are fully merged into the default branch. "
        "Nothing is deleted unless --delete is given.",
        epilog="Exit status: 0 if nothing is left to clean, 1 if merged branches remain, "
        "2 on errors.",
    )
    parser.add_argument(
        "path", nargs="?", default=".", help="the repository (default: current directory)"
    )
    parser.add_argument(
        "--delete",
        action="store_true",
        help="delete the listed branches with `git branch -d` after a y/N prompt",
    )
    parser.add_argument("--yes", action="store_true", help="with --delete, do not prompt")
    parser.add_argument("--version", action="version", version=version("isumitjha-git-cleaner"))
    args = parser.parse_args(argv)
    if args.yes and not args.delete:
        parser.error("--yes only applies with --delete")
    try:
        branches = local_branches(args.path)
        default = default_branch(args.path, {branch.name for branch in branches})
        merged = merged_into(args.path, default)
        found = [
            branch
            for branch in branches
            if branch.name in merged and branch.name != default and not branch.checked_out
        ]
        names = {branch.name for branch in branches} | worktree_branches(args.path)
        found = skip_case_clashes(found, names)
        if not found:
            print(printable(f"No merged branches to clean up (default branch: {default})."))
            return 0
        print(render(f"Merged into {default}", found))
        if not args.delete:
            return 1
        count = f"{len(found)} branch" if len(found) == 1 else f"{len(found)} branches"
        if not args.yes and not confirm(f"Delete {count} with `git branch -d`?"):
            print("Nothing deleted.")
            return 1
        kept = [branch for branch in found if not delete(args.path, branch)]
        return 1 if kept else 0
    except GitError as exc:
        parser.exit(2, printable(f"git-cleaner: {exc}\n"))


if __name__ == "__main__":
    raise SystemExit(main())
