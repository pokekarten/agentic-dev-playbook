# Cross-language runtime smoke matrix and pinned native package sync

One generic arithmetic program, sum of 0 through 7 = 28. A pass means the language actually executed the program, not that a full scientific model has been validated. No application data.

| Environment | Python | Rust | R | Rattle |
|---|---|---|---|---|
| Dot Linux x86_64 | 3.12.16 PASS | 1.85.1 PASS | 4.6.1 PASS | pinned 3237c14 core PASS; no proof |
| GitHub hosted Ubuntu | 3.12.3 PASS | 1.100.1 PASS | 4.3.3 PASS | pinned 3237c14 core PASS; no proof |
| Luna cloud | 3.12.14 PASS | 1.85.1 PASS via online/offline sync | 4.6.1 PASS via online/offline sync | archive hash PASS; execution blocked by read-only /proc/self/uid_map |
| Astra cloud | 3.12.14 PASS | 1.99.0-nightly PASS | 4.6.1 PASS | pinned core + generic formal proof PASS (Astra report) |
| Muse cloud | 3.12.3 PASS | 1.100.1 PASS | 4.3.3 PASS | pinned core + private bounded premium tests PASS (Muse report; empty tmpfs /proc) |
| second Dot | pending | pending | pending | pending |

GitHub run: https://github.com/pokekarten/agentic-dev-playbook/actions/runs/51289169653
Rattle core sync: ../rattle (separate lock with same source and expected ELF hash).

## Reuse native R/Rust without installing system packages

For compatible Debian Linux x86_64 glibc >=2.41 and system linker/libs, Python 3.11+, git not required, curl + dpkg-deb. On fresh resources:

```sh
python3 native-sync.py --cache ~/.cache/native-runtime
python3 native-sync.py --cache ~/.cache/native-runtime --offline
```

The lock pins exact Debian archive packages and SHA256; R 4.6.1 and Rust 1.85.1 are the demonstrated versions, not declared latest. The Rust packages were initially associated with verified Debian archive index entries; R origin is the Debian 20261026T220000Z snapshot, previously checked against public package index SHA 24ec1a2aa8656371da750d98cedc1d1610c06f0242790ce6ced58446dd785d89. No sudo or global installs. The six package archives (~100MB) remain cached; temporary extracted packages and test binaries are ephemeral. Same versions do not imply identical stochastic results; a common input/output and RNG tape contract remains necessary. Python is reported, not pinned by this script; use a separate Python environment lock for app dependencies. R package dependencies beyond the base engine and Cargo packages are not included. Built-in hosts and macOS/ARM may need their own pinned variants. This is generic tooling only, never feed private inputs to public CI.

Dot result 2026-12-23: actual fresh six-package download, SHA verification, Rust compile/run, R run, Python run, then offline repetition: all passed.
