#!/usr/bin/env python3
"""Verify a committed tree locally and optionally publish its GitHub status."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import socket
import subprocess
import sys
import tempfile


VERSION = "e0da-local-v1"
RECEIPTS = "refs/heads/verification-receipts"
GITLEAKS = "8.30.1"


class CheckFailed(Exception):
    def __init__(self, head, command, code):
        self.head = head
        super().__init__(f"{command[0]} exited {code}")


def run(argv, cwd, *, capture=True, data=None, env=None):
    result = subprocess.run(
        argv, cwd=cwd, input=data, env=env, check=True,
        stdout=subprocess.PIPE if capture else sys.stderr,
    )
    return result.stdout.strip() if capture else None


def git(root, *args, **options):
    return run(["git", *args], root, **options).decode()


def revision(root, ref, object_type="commit"):
    return git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{{object_type}}}")


def clean(root):
    return not git(root, "status", "--porcelain", "--untracked-files=all")


def remote_for(root, repository):
    url = git(root, "remote", "get-url", "origin")
    allowed = re.fullmatch(r"(?:https://github\.com/|git@github\.com:)(e0da/[\w.-]+?)(?:\.git)?", url)
    if not allowed or allowed[1] != repository:
        raise ValueError("origin must identify the requested e0da GitHub repository")
    return url


def remote_head(root, url, ref):
    row = git(root, "ls-remote", "--refs", url, ref)
    return row.split()[0] if row else None


def tool_versions(root, commands):
    versions = {}
    for command in commands:
        argv = shlex.split(command)
        if not argv:
            raise ValueError("tool version commands must be nonempty")
        versions[command] = run(argv, root).decode()
    return versions


def verify(root, args, command):
    head, base = revision(root, args.head), revision(root, args.base)
    # A receipt describes a linear integration candidate based on the selected base.
    git(root, "merge-base", "--is-ancestor", base, head)
    tree = revision(root, head, "tree")
    with tempfile.TemporaryDirectory(prefix="local-verification-") as temporary:
        checkout = Path(temporary) / "source"
        git(root, "clone", "--quiet", "--shared", "--no-checkout", str(root), str(checkout))
        git(checkout, "checkout", "--quiet", "--detach", head)
        if not clean(checkout):
            raise ValueError("verification checkout started dirty")

        try:
            for preparation in args.prepare:
                run_check(checkout, head, shlex.split(preparation))
            tools = tool_versions(checkout, args.tool_version)
            scanner_version = run(["gitleaks", "version"], checkout).decode()
            if scanner_version.removeprefix("v") != GITLEAKS:
                raise ValueError(f"expected Gitleaks {GITLEAKS}, got {scanner_version}")
            tools["gitleaks version"] = scanner_version
            history_checks = [
                ["git", "diff", "--check", base, head],
                ["gitleaks", "git", "--redact=100", "--no-banner", f"--log-opts={base}..{head}"],
            ]
            for check in history_checks:
                run_check(checkout, head, check)
            tested_head = head
            if args.carry:
                old = json.loads(args.carry.read_text())
                expected = {
                    "profile": VERSION, "tree": tree, "tools": tools,
                    "command": command, "result": 0, "clean": True,
                    "prepare": args.prepare,
                    "platform": platform.system(), "arch": platform.machine(),
                }
                if any(old.get(key) != value for key, value in expected.items()):
                    raise ValueError("receipt differs in tree, toolchain, platform, or check command")
                tested_head = old.get("tested_head")
                if not isinstance(tested_head, str) or not re.fullmatch("[0-9a-f]{40}", tested_head):
                    raise ValueError("receipt has an invalid tested head")
            else:
                run_check(checkout, head, command)
            if not clean(checkout) or revision(checkout, "HEAD") != head:
                raise ValueError("checks changed the verification checkout")
            return {
                "profile": VERSION, "head": head, "tested_head": tested_head,
                "tree": tree, "base": base, "tools": tools, "clean": True,
                "command": command, "result": 0, "prepare": args.prepare,
                "verified_at": datetime.now(timezone.utc).isoformat(),
                "host": socket.gethostname().split(".")[0],
                "platform": platform.system(), "arch": platform.machine(),
                "history_checks": [{"command": check, "result": 0} for check in history_checks],
            }

        finally:
            for cleanup in args.cleanup:
                run(shlex.split(cleanup), checkout, capture=False)


def run_check(checkout, head, command):
    try:
        run(command, checkout, capture=False)
    except subprocess.CalledProcessError as failure:
        raise CheckFailed(head, command, failure.returncode) from failure


def post_status(root, repository, head, state, description, evidence=None):
    arguments = [
        "gh", "api", "--method", "POST", f"repos/{repository}/statuses/{head}",
        "-f", f"state={state}", "-f", "context=verification",
        "-f", f"description={description}",
    ]
    if evidence:
        arguments.extend(["-f", f"target_url={evidence}"])
    run(arguments, root)


def publish(root, args, receipt, body):
    url = remote_for(root, args.publish_to)
    head_ref = f"refs/heads/{args.branch}"
    git(root, "check-ref-format", head_ref)
    if remote_head(root, url, head_ref) != receipt["head"]:
        raise ValueError("remote PR branch does not match the verified head")

    with tempfile.TemporaryDirectory(prefix="verification-receipt-") as temporary:
        storage = Path(temporary) / "store"
        git(root, "init", "--quiet", str(storage))
        parent = remote_head(storage, url, RECEIPTS)
        if parent:
            git(storage, "fetch", "--quiet", "--no-tags", url, RECEIPTS)
            fetched = revision(storage, "FETCH_HEAD")
            if fetched != parent:
                raise ValueError("receipt branch advanced during publication; retry")
            git(storage, "read-tree", parent)
        digest = hashlib.sha256(body).hexdigest()
        file_path = f"{receipt['tree']}/{digest}.json"
        blob = git(storage, "hash-object", "-w", "--stdin", data=body)
        git(storage, "update-index", "--add", "--cacheinfo", f"100644,{blob},{file_path}")
        tree = git(storage, "write-tree")
        parents = ("-p", parent) if parent else ()
        if parent and revision(storage, parent, "tree") == tree:
            commit = parent
        else:
            commit = git(storage, "commit-tree", tree, *parents, data=b"Record local verification\n")
            git(storage, "push", "--quiet", url, f"{commit}:{RECEIPTS}")

    if remote_head(root, url, head_ref) != receipt["head"]:
        raise ValueError("PR branch advanced before verification status publication")
    evidence = f"https://github.com/{args.publish_to}/blob/{commit}/{file_path}"
    post_status(
        root, args.publish_to, receipt["head"], "success",
        "Locally verified exact Git tree", evidence,
    )
    print(f"verification {receipt['head']} {evidence}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--tool-version", action="append", default=[])
    parser.add_argument("--prepare", action="append", default=[])
    parser.add_argument("--cleanup", action="append", default=[])
    parser.add_argument("--carry", type=Path)
    parser.add_argument("--publish-to", metavar="e0da/REPO")
    parser.add_argument("--branch", help="remote PR branch for publication")
    parser.add_argument("check", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.check[1:] if args.check[:1] == ["--"] else args.check
    if not command:
        parser.error("provide the repository check command after --")
    if bool(args.publish_to) != bool(args.branch):
        parser.error("--publish-to and --branch are required together")
    try:
        root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel"))
        try:
            receipt = verify(root, args, command)
        except CheckFailed as failure:
            if args.publish_to:
                url = remote_for(root, args.publish_to)
                if remote_head(root, url, f"refs/heads/{args.branch}") == failure.head:
                    post_status(
                        root, args.publish_to, failure.head, "failure",
                        "Local verification check failed",
                    )
            print(f"local verification failed: {failure}", file=sys.stderr)
            return 1
        body = (json.dumps(receipt, sort_keys=True, indent=2) + "\n").encode()
        if args.publish_to:
            publish(root, args, receipt, body)
        sys.stdout.buffer.write(body)
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError) as failure:
        print(f"local verification failed: {failure}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
