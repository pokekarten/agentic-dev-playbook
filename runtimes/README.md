# Generic runtime sync

One entry point, versioned lock files and independent results for Python, R, Rust and Rattle. The executable smoke is the same sum(0..7)=28. No private model inputs.

```sh
python3 runtime-sync.py --cache ~/.cache/model-runtimes
python3 runtime-sync.py --cache ~/.cache/model-runtimes --offline
```

Run from this folder in a checkout of the pinned repository revision. Each lane verifies downloaded hashes before executing; Rattle uses a separate network namespace and fails closed if unavailable. A lane failure does not stop independent checks. JSON includes actual exit and receipt; overall nonzero if any lane is blocked. Python is reported, not installed/pinned; its model dependency lock is separate. Compatible Debian x86_64 glibc 2.41+, AVX2, tools listed in each subdirectory. Read the [native runtime matrix](native/README.md) and [Rattle trust/proof boundary](rattle/README.md). The locks and CLI are generic tooling; they are not a full application model contract. Independent generic offline umbrella execution: all four lanes PASS 2026-12-23. Public reference-stage0 and independent source-bootstrap receipts: [core smoke](https://github.com/pokekarten/agentic-dev-playbook/actions/runs/51285528102), [source rebuild](https://github.com/pokekarten/agentic-dev-playbook/actions/runs/51286005443).
