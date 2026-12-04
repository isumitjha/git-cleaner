import io
import os
import subprocess
import sys

import pytest

from git_cleaner.cli import Branch, default_branch, main, render


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repository on `main` with one commit, isolated from the user's and system git config."""
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = Alice\n\temail = alice@example.com\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    path = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(path))
    git(path, "commit", "-q", "--allow-empty", "-m", "Initial commit")
    return path


@pytest.fixture
def origin(repo):
    """A local bare repository as `origin`, with main pushed and tracked."""
    path = repo.parent / "origin.git"
    git(repo.parent, "init", "-q", "--bare", str(path))
    git(repo, "remote", "add", "origin", str(path))
    git(repo, "push", "-q", "-u", "origin", "main")
    return path


def branch(repo, name, merged=True):
    """Create `name` with one commit of its own and, if `merged`, merge it into main."""
    git(repo, "switch", "-q", "-c", name)
    git(repo, "commit", "-q", "--allow-empty", "-m", f"Work on {name}")
    git(repo, "switch", "-q", "main")
    if merged:
        git(repo, "merge", "-q", "--no-ff", "--no-edit", name)


def delete_upstream(repo, name):
    """Push `name`, then delete it on the remote, as a host does after merging a pull request."""
    git(repo, "push", "-q", "-u", "origin", name)
    git(repo, "push", "-q", "origin", "--delete", name)


def branches(repo):
    return git(repo, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads/").split()


def listed(output):
    return [line.split()[0] for line in output.splitlines() if line.startswith("  ")]


def test_reports_merged_branches_without_deleting(repo, capsys):
    branch(repo, "feature/login")
    branch(repo, "fix/typo")
    branch(repo, "feature/wip", merged=False)
    assert main([str(repo)]) == 1
    output = capsys.readouterr().out
    assert output.startswith("Merged into main:\n")
    assert listed(output) == ["feature/login", "fix/typo"]
    assert "Work on feature/login" in output
    assert branches(repo) == ["feature/login", "feature/wip", "fix/typo", "main"]


def test_nothing_to_clean_exits_zero(repo, capsys):
    branch(repo, "feature/wip", merged=False)
    assert main([str(repo)]) == 0
    assert "Nothing to clean up (default branch: main)" in capsys.readouterr().out


def test_render_aligns_columns():
    text = render(
        {
            "Merged into main": [Branch("fix/typo", "", False, False, 0, "2 months ago", "")],
            "Empty": [],
            "Upstream gone": [
                Branch("feature/login", "", False, True, 0, "3 weeks ago", "Add login")
            ],
        }
    )
    assert text.splitlines() == [
        "Merged into main:",
        "  fix/typo       2 months ago",
        "Upstream gone:",
        "  feature/login  3 weeks ago   Add login",
    ]


def test_default_branch_prefers_origin_head_then_main_then_master(repo):
    assert default_branch(str(repo), {"main", "master"}) == "main"
    assert default_branch(str(repo), {"master"}) == "master"
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    assert default_branch(str(repo), {"main", "trunk"}) == "trunk"


def test_branches_are_compared_with_the_default_branch(repo, capsys):
    git(repo, "branch", "-m", "main", "trunk")
    git(repo, "update-ref", "refs/remotes/origin/trunk", "trunk")
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    git(repo, "branch", "feature/login")
    assert main([str(repo)]) == 1
    output = capsys.readouterr().out
    assert output.startswith("Merged into trunk:\n")
    assert listed(output) == ["feature/login"]


def test_current_and_checked_out_branches_are_never_listed(repo, capsys):
    for name in ("feature/login", "feature/current", "feature/elsewhere"):
        branch(repo, name)
    git(repo, "switch", "-q", "feature/current")
    git(repo, "worktree", "add", "-q", str(repo.parent / "elsewhere"), "feature/elsewhere")
    assert main([str(repo)]) == 1
    assert listed(capsys.readouterr().out) == ["feature/login"]


def test_delete_asks_first(repo, monkeypatch, capsys):
    branch(repo, "feature/login")
    branch(repo, "feature/wip", merged=False)
    monkeypatch.setattr("sys.stdin", io.StringIO("y\n"))
    assert main([str(repo), "--delete"]) == 0
    output = capsys.readouterr().out
    assert "Delete 1 branch with `git branch -d`? [y/N]" in output
    assert branches(repo) == ["feature/wip", "main"]


@pytest.mark.parametrize("answer", ["n\n", "\n", "maybe\n", "", None])
def test_delete_keeps_everything_unless_confirmed(repo, monkeypatch, capsys, answer):
    branch(repo, "feature/login")
    # None is a closed stdin, as with `git-cleaner --delete <&-`.
    monkeypatch.setattr("sys.stdin", None if answer is None else io.StringIO(answer))
    assert main([str(repo), "--delete"]) == 1
    assert "Nothing deleted." in capsys.readouterr().out
    assert branches(repo) == ["feature/login", "main"]


def test_yes_skips_the_prompt(repo, monkeypatch, capsys):
    branch(repo, "feature/login")
    branch(repo, "fix/typo")
    monkeypatch.setattr("sys.stdin", io.StringIO(""))  # a prompt would read this as "no"
    assert main([str(repo), "--delete", "--yes"]) == 0
    assert "[y/N]" not in capsys.readouterr().out
    assert branches(repo) == ["main"]


def test_branches_git_refuses_to_delete_are_kept(repo, capsys):
    branch(repo, "feature/login")
    # Without an upstream, `git branch -d` checks HEAD, which here does not contain the merge.
    git(repo, "switch", "-q", "-c", "hotfix", "main~1")
    assert main([str(repo), "--delete", "--yes"]) == 1
    assert "feature/login" in capsys.readouterr().err
    assert "feature/login" in branches(repo)


def test_git_messages_follow_the_listing_in_a_pipe(repo):
    branch(repo, "feature/login")
    git(repo, "switch", "-q", "-c", "hotfix", "main~1")  # git refuses to delete feature/login
    command = [sys.executable, "-m", "git_cleaner.cli", str(repo), "--delete", "--yes"]
    output = subprocess.run(
        command, check=False, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    ).stdout
    assert output.startswith("Merged into main:\n  feature/login ")


def test_branches_whose_names_differ_only_in_case_are_skipped(repo, capsys):
    # On a case-insensitive file system, git now reads refs/heads/Feature from the file of
    # `feature`, and would delete the checked-out `feature` with its commits.
    branch(repo, "Feature")
    git(repo, "pack-refs", "--all")
    git(repo, "switch", "-q", "-c", "feature")
    git(repo, "commit", "-q", "--allow-empty", "-m", "Not pushed")
    tip = git(repo, "rev-parse", "HEAD").strip()
    assert main([str(repo), "--delete", "--yes"]) == 0
    captured = capsys.readouterr()
    assert "Nothing to clean up" in captured.out
    assert "skipped Feature: another branch name differs only in case" in captured.err
    assert git(repo, "rev-parse", "refs/heads/feature").strip() == tip
    assert branches(repo) == ["Feature", "feature", "main"]


def test_branch_checked_out_under_another_case_is_skipped(repo, capsys):
    branch(repo, "feature")
    # What `git switch Feature` does on a case-insensitive file system.
    git(repo, "symbolic-ref", "HEAD", "refs/heads/Feature")
    assert main([str(repo), "--delete", "--yes"]) == 0
    assert "skipped feature: another branch name differs only in case" in capsys.readouterr().err
    assert branches(repo) == ["feature", "main"]


def test_branches_that_moved_after_listing_are_kept(repo, origin, monkeypatch, capsys):
    branch(repo, "feature/login")
    branch(repo, "feature/search", merged=False)
    delete_upstream(repo, "feature/search")

    def answer(prompt):
        for name in ("feature/login", "feature/search"):
            git(repo, "branch", "-f", name, "main~1")
        return "y"

    monkeypatch.setattr("builtins.input", answer)
    assert main([str(repo), "--delete", "--force"]) == 1
    errors = capsys.readouterr().err
    for name in ("feature/login", "feature/search"):
        assert f"skipped {name}: it does not point to the commit that was listed" in errors
    assert branches(repo) == ["feature/login", "feature/search", "main"]


def test_reports_branches_whose_upstream_is_gone(repo, origin, capsys):
    branch(repo, "feature/login")
    branch(repo, "feature/search", merged=False)  # squash-merged on the host
    branch(repo, "feature/wip", merged=False)
    delete_upstream(repo, "feature/login")
    delete_upstream(repo, "feature/search")
    git(repo, "push", "-q", "-u", "origin", "feature/wip")
    assert main([str(repo)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Merged into main:"
    assert lines[2] == "Upstream gone, not merged into main:"
    assert [line.split()[0] for line in lines] == [
        "Merged",
        "feature/login",
        "Upstream",
        "feature/search",
    ]


def test_gone_branches_are_kept_without_force(repo, origin, capsys):
    branch(repo, "feature/login")
    branch(repo, "feature/search", merged=False)
    delete_upstream(repo, "feature/search")
    assert main([str(repo), "--delete", "--yes"]) == 1
    assert "add --force to delete them too" in capsys.readouterr().out
    assert branches(repo) == ["feature/search", "main"]


def test_force_deletes_gone_branches_only(repo, origin, monkeypatch, capsys):
    branch(repo, "feature/login")
    branch(repo, "feature/search", merged=False)
    branch(repo, "feature/wip", merged=False)
    delete_upstream(repo, "feature/search")
    monkeypatch.setattr("sys.stdin", io.StringIO("y\n"))
    assert main([str(repo), "--delete", "--force"]) == 0
    output = capsys.readouterr().out
    assert "Delete 2 branches with `git branch -d`, or `-D` if the upstream is gone?" in output
    assert branches(repo) == ["feature/wip", "main"]


def test_force_skips_branches_whose_names_differ_only_in_case(repo, origin, capsys):
    branch(repo, "Feature", merged=False)
    delete_upstream(repo, "Feature")
    git(repo, "pack-refs", "--all")
    git(repo, "switch", "-q", "-c", "feature")
    git(repo, "commit", "-q", "--allow-empty", "-m", "Not pushed")
    tip = git(repo, "rev-parse", "HEAD").strip()
    assert main([str(repo), "--delete", "--force", "--yes"]) == 0
    assert "skipped Feature: another branch name differs only in case" in capsys.readouterr().err
    assert git(repo, "rev-parse", "refs/heads/feature").strip() == tip
    assert branches(repo) == ["Feature", "feature", "main"]


def test_a_deleted_local_upstream_is_not_gone(repo, capsys):
    branch(repo, "develop")
    git(repo, "switch", "-q", "--track", "-c", "topic", "develop")
    git(repo, "commit", "-q", "--allow-empty", "-m", "Not pushed")
    git(repo, "switch", "-q", "main")
    assert main([str(repo), "--delete", "--yes"]) == 0  # deletes develop, which is merged
    assert main([str(repo), "--delete", "--force", "--yes"]) == 0
    assert "Nothing to clean up" in capsys.readouterr().out
    assert branches(repo) == ["main", "topic"]


def test_keep_protects_matching_branches(repo, capsys):
    for name in ("develop", "release/1.0", "release/1.1", "feature/login"):
        branch(repo, name)
    assert main([str(repo), "--keep", "develop", "--keep", "release/*", "--delete", "--yes"]) == 0
    assert listed(capsys.readouterr().out) == ["feature/login"]
    assert branches(repo) == ["develop", "main", "release/1.0", "release/1.1"]


def test_keep_protects_gone_branches_from_force(repo, origin, capsys):
    branch(repo, "release/2.0", merged=False)
    delete_upstream(repo, "release/2.0")
    assert main([str(repo), "--keep", "release/*", "--delete", "--force", "--yes"]) == 0
    assert "Nothing to clean up" in capsys.readouterr().out
    assert branches(repo) == ["main", "release/2.0"]


def test_stale_reports_old_unmerged_branches_but_never_deletes_them(repo, monkeypatch, capsys):
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2020-01-01T12:00:00Z")
    branch(repo, "spike/graphql", merged=False)
    monkeypatch.delenv("GIT_COMMITTER_DATE")
    branch(repo, "feature/wip", merged=False)
    branch(repo, "feature/login")
    assert main([str(repo)]) == 1
    assert listed(capsys.readouterr().out) == ["feature/login"]
    assert main([str(repo), "--stale", "90", "--delete", "--force", "--yes"]) == 1
    output = capsys.readouterr().out
    assert "Unmerged, last commit over 90 days ago (report only):\n  spike/graphql" in output
    assert listed(output) == ["feature/login", "spike/graphql"]
    assert branches(repo) == ["feature/wip", "main", "spike/graphql"]


def test_old_merged_and_gone_branches_are_listed_once(repo, origin, monkeypatch, capsys):
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2020-01-01T12:00:00Z")
    branch(repo, "feature/login")
    branch(repo, "feature/search", merged=False)
    monkeypatch.delenv("GIT_COMMITTER_DATE")
    delete_upstream(repo, "feature/search")
    assert main([str(repo), "--stale", "90"]) == 1
    assert listed(capsys.readouterr().out) == ["feature/login", "feature/search"]


def test_stale_skips_branches_whose_names_differ_only_in_case(repo, monkeypatch, capsys):
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2020-01-01T12:00:00Z")
    branch(repo, "spike/Graphql", merged=False)
    git(repo, "pack-refs", "--all")
    branch(repo, "spike/graphql", merged=False)
    assert main([str(repo), "--stale", "90"]) == 0
    captured = capsys.readouterr()
    assert "Nothing to clean up" in captured.out
    assert "skipped spike/Graphql: another branch name differs only in case" in captured.err
    assert "skipped spike/graphql: another branch name differs only in case" in captured.err


@pytest.mark.parametrize("days", ["0", "-5", "abc", "36501", "9" * 400])
def test_stale_needs_1_to_36500_days(repo, days):
    with pytest.raises(SystemExit) as exc:
        main([str(repo), "--stale", days])
    assert exc.value.code == 2


@pytest.mark.parametrize("flag", ["--yes", "--force"])
def test_yes_and_force_need_delete(repo, flag):
    with pytest.raises(SystemExit) as exc:
        main([str(repo), flag])
    assert exc.value.code == 2


def test_missing_default_branch_exits_two(repo, capsys):
    git(repo, "branch", "-m", "main", "develop")
    with pytest.raises(SystemExit) as exc:
        main([str(repo)])
    assert exc.value.code == 2
    assert "cannot find the default branch" in capsys.readouterr().err


@pytest.mark.parametrize("path", ["", "missing"])
def test_not_a_repository_exits_two(repo, capsys, path):
    with pytest.raises(SystemExit) as exc:
        main([str(repo.parent / path)])
    assert exc.value.code == 2
    assert capsys.readouterr().err.startswith("git-cleaner: ")


def test_control_characters_from_git_are_not_printed(repo, capsys):
    name = "fix/\u202etxt.exe"  # a right-to-left override would show this as "fix/exe.txt"
    git(repo, "switch", "-q", "-c", name)
    git(repo, "commit", "-q", "--allow-empty", "-m", "\x1b[2JFix typo")  # clears the screen
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "--no-edit", name)
    assert main([str(repo), "--delete", "--yes"]) == 0
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert "\x1b" not in output and "\u202e" not in output
    assert "fix/txt.exe" in output and "[2JFix typo" in output
    assert branches(repo) == ["main"]


def test_branch_names_that_are_not_utf8_are_listed_and_kept(repo, capsys):
    # macOS refuses such file names, so the ref goes straight into packed-refs.
    commit = git(repo, "rev-parse", "HEAD").strip()
    with (repo / ".git" / "packed-refs").open("ab") as refs:
        refs.write(f"{commit} refs/heads/".encode() + b"fix/caf\xe9\n")
    assert main([str(repo), "--delete", "--yes"]) == 1
    assert "fix/caf\ufffd" in capsys.readouterr().out
    refs = subprocess.run(["git", "-C", str(repo), "for-each-ref"], capture_output=True, check=True)
    assert b"refs/heads/fix/caf\xe9" in refs.stdout


def test_missing_git_exits_two(repo, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(repo.parent / "empty"))
    with pytest.raises(SystemExit) as exc:
        main([str(repo)])
    assert exc.value.code == 2
    assert "git was not found on PATH" in capsys.readouterr().err


@pytest.fixture
def planted_git(tmp_path, monkeypatch):
    """A `git` in the current folder that records its arguments if it is ever run."""
    script = tmp_path / "git"
    script.write_text(f"#!/bin/sh\necho \"$@\" >> '{tmp_path / 'planted-ran'}'\n")
    script.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    return tmp_path / "planted-ran"


def test_git_in_a_relative_path_entry_is_never_run(repo, planted_git, monkeypatch, capsys):
    monkeypatch.setenv("PATH", ".")
    with pytest.raises(SystemExit) as exc:
        main([str(repo)])
    assert exc.value.code == 2
    assert "git was not found on PATH" in capsys.readouterr().err
    assert not planted_git.exists()


def test_git_is_taken_from_absolute_path_entries_only(repo, planted_git, monkeypatch):
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", os.environ["PATH"]]))
    assert main([str(repo)]) == 0
    assert not planted_git.exists()
