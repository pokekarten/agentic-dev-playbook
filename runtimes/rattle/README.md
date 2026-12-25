# Rattle sync (experimental, generic core only)

One lock, one command, no Bazel required for this bounded runtime smoke. On Linux x86_64 with AVX2, Python 3.11+, git, curl, tar, zstd, timeout, unshare and bubblewrap:

```sh
python3 rattle-sync.py --cache ~/.cache/rattle-core-3237c14
python3 rattle-sync.py --cache ~/.cache/rattle-core-3237c14 --offline
```

The first command downloads the exact public archive and official source commit;
the second is network-independent and verifies both again. The source checkout
and archive remain cached, while the compiler and smoke output are ephemeral.
There is no global installation or privilege escalation. If namespaces are not
available the command fails closed; use a compatible ephemeral Linux runner.
Apple Silicon/ARM and other operating systems are not native targets for this
locked compiler. Never send private code or inputs to public runners.

Lock file records platform, source commit, archive and binary hashes, binary size,
and expected ELF hash. The smoke compiles and runs a generic arithmetic program
in a fresh, network-isolated namespace with an empty tmpfs at /proc (no host or fresh procfs access), read-only compiler, official source
and generic input. The compiler uses `--unproved`: successful execution is not
a formal proof. The binary is community-built; the independent source rebuild
matched the pinned compiler SHA-256 in a separate public run on 2026-12-23: https://github.com/pokekarten/agentic-dev-playbook/actions/runs/51286005443 . This is exact binary reproducibility, not a general supply-chain or proof guarantee. No proof caches or private data are shipped.
The generic lock is not a complete application dependency mapping; full stdlib,
formal proof execution, and application-language parity require separate tests.

Evidence (2026-12-23): genuine generic compile and execution on a public Actions
runner and in a separate Linux VM, both output ELF SHA-256
`58cecbada538c933bd119ac4c25adfcb483f854a11f60c986d4228d97574cc55`.
This exact sync script passed locally with the pinned offline inputs. Other
environments must produce their own RATTLE_SYNC_OK receipt; do not infer a pass.

2026-12-23: the stricter empty tmpfs /proc isolation variant was executed twice with the same locked ELF hash and exit 0. Network/user namespace checks are unchanged; no fallback or bypass if unshare fails (including read-only uid_map).
