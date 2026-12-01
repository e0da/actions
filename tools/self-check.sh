#!/bin/sh
set -eu

actionlint -shellcheck= -config-file .github/actionlint.yaml
shellcheck tests/*.sh
sh tests/approval_gate.sh
sh tests/pr_quality.sh
sh tests/actions_self_ci_arc_route.sh
ruby tests/mix_cache_contract.rb
sh tests/ci_command_contract.sh
sh tests/ci_typescript_bun_contract.sh
sh tests/ci_node_npm_contract.sh
bash tests/deploy_k3s_ghcr_auth.sh
sh tests/hosted_drift_report.sh
sh tests/runner_manifest_validation.sh
sh tests/rust_workflows_arc_ready.sh
sh tests/release_elixir.sh
sh tests/release_gist_contract.sh
sh tests/release_gist_exact_set.sh
sh tests/release_homebrew_interface.sh
sh tests/homebrew_runner_isolation.sh
sh tests/release_homebrew_tag_namespace.sh
python3 tests/release_homebrew_deterministic_archive.py
python3 tests/release_homebrew_asset_immutability.py
python3 tests/release_homebrew_private_formula.py
sh tests/unity_ci_contract.sh
sh tests/wiki_bundled_ci_contract.sh
sh tests/wiki_bundled_hosted_drift.sh
sh tests/wiki_bundled_link_evidence.sh
sh tests/wiki_verification_minimal_contract.sh
python3 tests/local_verification.py
npm --prefix tools/agency-eval test
