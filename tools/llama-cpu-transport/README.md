# Verify the public llama.cpp b12208 CPU transport offline

Check the outer GitHub Actions artifact SHA-256 from the exact successful run, then check the upstream release bytes inside it, without unpacking or executing binaries:

```sh
python3 tools/llama-cpu-transport/verify.py llama-b12208-cpu-runtime.zip \
    --zip-sha256 a1c8260ee3c2fa1af5dd24fc8099f89d0fa8df012302cec0cc414a5ed5c3ff11
```

The example ZIP digest identifies artifact 15951118889 from Actions run 47563962462. For a re-upload, use the digest from the new run instead. The inner digest remains pinned to upstream release b12208. This checks byte identity and the expected origin record, not a local execution or an independent signature check. Do not use the digest from the archive itself as the expected value.

To run the offline tests: `python3 -m unittest discover -s tools/llama-cpu-transport -q`.
