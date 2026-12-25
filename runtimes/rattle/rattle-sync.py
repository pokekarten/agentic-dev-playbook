#!/usr/bin/env python3
"""Pinned, generic Rattle core runtime. No model inputs or secrets."""
import argparse, hashlib, json, os, pathlib, platform, shutil, subprocess, tempfile
HERE = pathlib.Path(__file__).resolve().parent
LOCK = json.loads((HERE / "rattle.lock.json").read_text())
def run(*args, **kw):
    return subprocess.run(args, check=True, **kw)
def sha(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
def require(value, message):
    if not value:
        raise SystemExit(message)
def verified(path, digest):
    require(path.is_file() and sha(path) == digest, f"SHA-256 mismatch: {path}")
def git(source, *args):
    return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()
def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cache", type=pathlib.Path, required=True)
    p.add_argument("--offline", action="store_true")
    p.add_argument("--archive", type=pathlib.Path)
    p.add_argument("--source", type=pathlib.Path)
    a = p.parse_args()
    require(platform.system() == "Linux" and platform.machine() == "x86_64" and "avx2" in pathlib.Path("/proc/cpuinfo").read_text().split(), "Requires Linux x86_64 + AVX2; use a compatible isolated runner")
    for tool in ("git", "tar", "zstd", "unshare", "bwrap", "timeout"):
        require(shutil.which(tool), f"Missing {tool}; no execution")
    cache = a.cache.resolve()
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    archive = (a.archive or cache / "compiler.tar.zst").resolve()
    source = (a.source or cache / "source").resolve()
    if not archive.exists():
        require(not a.offline and not a.archive, "Archive missing offline")
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            new = pathlib.Path(tmp) / "download"
            run("curl", "--fail", "--silent", "--show-error", "--location", "--proto", "=https", "--max-time", "180", "--max-filesize", "200000000", "-o", str(new), LOCK["compiler_url"])
            verified(new, LOCK["archive_sha256"])
            new.replace(archive)
    verified(archive, LOCK["archive_sha256"])
    if not source.exists():
        require(not a.offline and not a.source, "Source missing offline")
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            new = pathlib.Path(tmp) / "source"
            run("git", "init", "-q", str(new))
            run("git", "-C", str(new), "fetch", "--depth=1", LOCK["source_url"], LOCK["source_commit"])
            run("git", "-C", str(new), "checkout", "--quiet", "--detach", "FETCH_HEAD")
            require(git(new, "rev-parse", "HEAD") == LOCK["source_commit"], "Incorrect source")
            new.replace(source)
    require(git(source, "rev-parse", "HEAD") == LOCK["source_commit"], "Incorrect source commit")
    require(not git(source, "status", "--porcelain", "--untracked-files=all", "--ignored"), "Source is not pristine")
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        work=pathlib.Path(tmp)
        compiler=work/"compiler"
        with compiler.open("wb") as stream:
            run("tar", "--zstd", "-xOf", str(archive), LOCK["compiler_member"], stdout=stream)
        require(compiler.stat().st_size == LOCK["compiler_size"], "Compiler size mismatch")
        verified(compiler, LOCK["compiler_sha256"])
        compiler.chmod(0o500)
        inp=work/"input"; inp.mkdir()
        out=work/"output"; out.mkdir()
        (inp/"main.rt").write_text("""#![dialect(Rust)]
fn main() -> u8 {
    let mut n = 0u64;
    let mut s = 0u64;
    while n < 8 { s += n; n += 1; }
    if s == 28 { 0 } else { 4 }
}
""")
        host_net=os.readlink("/proc/self/ns/net")
        def isolated(seconds, bindings, *cmd):
            env={"PATH": os.environ["PATH"], "HOST_NET":host_net}
            run("timeout", str(seconds), "unshare", "-Urn", "sh", "-c",
                'set -eu; test "$(readlink /proc/self/ns/net)" != "$HOST_NET"; exec bwrap --unshare-all --share-net --die-with-parent --new-session --cap-drop ALL --tmpfs /proc --dev /dev --tmpfs /tmp --chdir /tmp --clearenv --setenv LC_ALL C "$@"',
                "sh", *bindings, *cmd, env=env)
        isolated(180, ["--ro-bind",str(compiler),"/compiler","--ro-bind",str(source),"/src","--ro-bind",str(inp),"/input","--bind",str(out),"/out"], "/compiler","build","--unproved","--threads","1","--crate-name","app","--output","/out/smoke","--library-crates","core","core=/src/rattle/library/core/src/lib.rt","app=/input/main.rt,core")
        app=out/"smoke"
        verified(app,LOCK["generic_elf_sha256"])
        isolated(10, ["--ro-bind",str(app),"/app"], "/app")
        print("RATTLE_SYNC_OK " + LOCK["source_commit"] + " " + sha(app))
        print("RATTLE_ISOLATION proc=empty_tmpfs net=fresh_namespace")
if __name__ == "__main__":
    main()
