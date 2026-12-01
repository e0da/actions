# Local verification receipts

Use the pinned `tools/local-verification.py` from each repository's check
entry point. It tests a committed candidate in a fresh detached clone and
records the Git tree, original tested commit, current head, base, tool
versions, platform and command results. Install Gitleaks 8.30.1 and the
repository's pinned tools before running it. The repository command owns
its build, tests, offline internal links and frontmatter checks.

From a clean repository with a check command and its tools installed:

```sh
python3 /path/to/pinned/tools/local-verification.py \
  --base origin/main --tool-version 'mise --version' -- mise run check
```

To publish, push the PR branch and add
`--publish-to e0da/REPOSITORY --branch BRANCH` before the separator.
Publication checks the remote head, appends the validated receipt to
`verification-receipts`, and posts the `verification` commit status with
the commit-pinned receipt URL. GitHub's branch ruleset requires that
context. This is the maintainer's self-attestation.

A current `--carry RECEIPT.json` can reuse the content checks when the
selected tree, platform, tool versions and command match. The tool checks
whitespace and scans the new commit range again before publishing at the
new SHA. A native stack merge requires an exact-head status for every
included layer. Verify each distinct prefix tree or carry evidence for a
matching tree. [GitHub stack merge requirements](https://docs.github.com/en/pull-requests/reference/stacked-pull-requests)

On a concurrent receipt branch update or an inaccessible publication
destination, retry from an updated read. A failed check publishes a
failure to the exact, still-current remote head in publication mode.
