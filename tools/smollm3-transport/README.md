# Verify the public SmolLM3 transport offline

Download the metadata ZIP and the fifteen part ZIPs from one successful run of the public SmolLM3 GGUF transport workflow. Keep filenames `smollm3-q4-metadata.zip` and `smollm3-q4-part-00.zip` through `smollm3-q4-part-14.zip`; do not extract them.

```sh
python tools/smollm3-transport/verify_transport.py /path/to/zip-files /path/to/SmolLM3-Q4_K_M.gguf
python -m unittest discover -s tools/smollm3-transport
```

The consumer checks the provider revision and final GGUF size/hash against the pinned model, verifies the ordered part manifest and every ZIP payload, and does not replace existing output or load the model. The output directory must be on a filesystem that supports hard links and have enough space for the 1.915 GB reassembly. The exact Actions metadata ZIP exercised here belongs to run 47562968718, artifact 15950947212, SHA-256 `714cd6218d8336d6829ae305d08a47c0d73b52c385146201c3b36fc6d52c8312`. Byte-stream reconstruction itself was exercised on small synthetic archives, not by downloading the model again.

For a model that was assembled earlier or recovered from a different authorized cache,
check its bytes before loading it. This mode needs neither ZIPs nor a writable
model directory, and does not attest the current runtime or Actions transport:

```sh
python tools/smollm3-transport/verify_transport.py --check-gguf /path/to/SmolLM3-Q4_K_M.gguf
```

A missing, truncated or changed cached file is an error. Reacquire from the
pinned source only when the file is absent or invalid; an earlier successful
assembly does not establish that the current execution environment still has it.
