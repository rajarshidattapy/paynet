# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Flowpay
"""Decide whether the current commit cuts an APK release, and its version.

A release happens once COMMITS_PER_RELEASE commits have landed since the
last release tag (vMAJOR.MINOR.PATCH). Versions count up from the last tag:
v1.0.1, v1.0.2, ... v1.0.99, then v1.1.0 — so the Android versionCode that
buildozer derives from the version always increases.

    python scripts/release/plan_release.py [--force] [--every N]

Prints the plan and, inside GitHub Actions, writes it to $GITHUB_OUTPUT:
release (true/false), version (1.0.4), tag (v1.0.4), previous_tag (may be
empty) and commits (count since the previous tag).
"""

import argparse
import os
import re
import subprocess
from typing import Callable, List, Optional, Tuple

COMMITS_PER_RELEASE = 5
FIRST_VERSION = (1, 0, 1)
PATCH_LIMIT = 100  # buildozer packs each part into two digits

TAG_PATTERN = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")

Git = Callable[..., str]


def run_git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def parse_tag(tag: str) -> Optional[Tuple[int, int, int]]:
    match = TAG_PATTERN.match(tag)
    return tuple(int(part) for part in match.groups()) if match else None


def latest_release_tag(git: Git = run_git) -> Optional[str]:
    """Highest vX.Y.Z tag reachable from HEAD."""
    tags: List[str] = [t for t in git("tag", "--list", "v*", "--merged",
                                      "HEAD").splitlines() if parse_tag(t)]
    return max(tags, key=parse_tag) if tags else None


def commits_since(tag: Optional[str], git: Git = run_git) -> int:
    revision = f"{tag}..HEAD" if tag else "HEAD"
    return int(git("rev-list", "--count", revision))


def next_version(previous_tag: Optional[str]) -> Tuple[int, int, int]:
    if previous_tag is None:
        return FIRST_VERSION
    major, minor, patch = parse_tag(previous_tag)
    patch += 1
    if patch >= PATCH_LIMIT:
        minor, patch = minor + 1, 0
    return major, minor, patch


def plan(git: Git = run_git, every: int = COMMITS_PER_RELEASE,
         force: bool = False) -> dict:
    previous = latest_release_tag(git)
    commits = commits_since(previous, git)
    version = ".".join(str(part) for part in next_version(previous))
    release = commits >= every or (force and commits > 0)
    return {
        "release": "true" if release else "false",
        "version": version,
        "tag": f"v{version}",
        "previous_tag": previous or "",
        "commits": str(commits),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--every", type=int, default=COMMITS_PER_RELEASE)
    parser.add_argument("--force", action="store_true",
                        help="release now if there is at least one new commit")
    args = parser.parse_args()

    result = plan(every=args.every, force=args.force)
    for key, value in result.items():
        print(f"{key}={value}")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            for key, value in result.items():
                handle.write(f"{key}={value}\n")


if __name__ == "__main__":
    main()
