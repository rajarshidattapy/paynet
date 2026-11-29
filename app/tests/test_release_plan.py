# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Flowpay
"""scripts/release/plan_release.py: a release every 5 commits since the last
vX.Y.Z tag, with ever-increasing versions."""

import importlib.util
from pathlib import Path

import pytest

_PATH = (Path(__file__).resolve().parents[2]
         / "scripts" / "release" / "plan_release.py")
_spec = importlib.util.spec_from_file_location("plan_release", _PATH)
plan_release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plan_release)


def fake_git(tags, counts):
    """tags: tag list output; counts: {revision: commit count}."""
    def git(*args):
        if args[0] == "tag":
            return "\n".join(tags)
        if args[0] == "rev-list":
            return str(counts[args[-1]])
        raise AssertionError(args)
    return git


def test_first_release_after_five_commits():
    result = plan_release.plan(fake_git([], {"HEAD": 5}))
    assert result == {"release": "true", "version": "1.0.1", "tag": "v1.0.1",
                      "previous_tag": "", "commits": "5"}


@pytest.mark.parametrize("count,release", [(0, "false"), (4, "false"),
                                           (5, "true"), (12, "true")])
def test_releases_once_five_commits_landed_since_last_tag(count, release):
    git = fake_git(["v1.0.3"], {"v1.0.3..HEAD": count})
    result = plan_release.plan(git)
    assert result["release"] == release
    assert result["tag"] == "v1.0.4"
    assert result["previous_tag"] == "v1.0.3"


def test_latest_tag_is_highest_version_not_alphabetical():
    git = fake_git(["v1.0.9", "v1.0.10", "v1.0.2", "not-a-release", "v1.0"],
                   {"v1.0.10..HEAD": 5})
    assert plan_release.plan(git)["tag"] == "v1.0.11"


def test_patch_rolls_over_to_the_next_minor():
    assert plan_release.next_version("v1.0.99") == (1, 1, 0)
    assert plan_release.next_version("v2.3.4") == (2, 3, 5)


def test_force_releases_any_new_commit_but_not_an_empty_one():
    assert plan_release.plan(fake_git(["v1.0.1"], {"v1.0.1..HEAD": 1}),
                             force=True)["release"] == "true"
    assert plan_release.plan(fake_git(["v1.0.1"], {"v1.0.1..HEAD": 0}),
                             force=True)["release"] == "false"
