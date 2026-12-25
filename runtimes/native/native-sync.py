#!/usr/bin/env python3
"""Verify, unpack and actually smoke-test Debian x86_64 runtime packages without sudo."""
import argparse, hashlib, json, os, pathlib, platform, shutil, subprocess, tempfile
LOCK=json.loads(pathlib.Path(__file__).with_name('native.lock.json').read_text())
def run(*a,**kw): return subprocess.run(a,check=True,**kw)
def ensure(b,m):
    if not b: raise SystemExit(m)
def hashfile(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--cache',type=pathlib.Path,required=True)
    p.add_argument('--offline',action='store_true')
    p.add_argument('--only',choices=['rust','r','both'],default='both')
    a=p.parse_args()
    ensure(platform.system()=='Linux' and platform.machine()=='x86_64','Requires Linux x86_64')
    ver=os.confstr('CS_GNU_LIBC_VERSION').split()[-1]
    ensure(tuple(map(int,ver.split('.'))) >= (2,41),'Requires glibc >=2.41; use matching runner')
    ensure(shutil.which('dpkg-deb'),'dpkg-deb unavailable')
    a.cache.mkdir(parents=True,exist_ok=True); cache=a.cache.resolve()
    for language in ['rust','r']:
        if a.only not in [language,'both']: continue
        home=cache/language;home.mkdir(exist_ok=True)
        for name,url,expected in LOCK[language]['packages']:
            dest=home/name
            if not dest.exists():
                ensure(not a.offline,'Missing offline: '+name)
                with tempfile.TemporaryDirectory(dir=home) as t:
                    new=pathlib.Path(t)/'download'
                    run('curl','--fail','--silent','--show-error','--location','--proto','=https','--max-time','180','--max-filesize','100000000','-o',str(new),url)
                    ensure(hashfile(new)==expected,'Hash mismatch: '+name)
                    new.replace(dest)
            ensure(hashfile(dest)==expected,'Hash mismatch: '+name)
        with tempfile.TemporaryDirectory(dir=home) as t:
            base=pathlib.Path(t); sysroot=base/'root';sysroot.mkdir()
            for name,_,_ in LOCK[language]['packages']:
                run('dpkg-deb','-x',str(home/name),str(sysroot))
            env=os.environ.copy()
            lib=sysroot/'usr/lib/x86_64-linux-gnu'
            if language=='rust':
                env['LD_LIBRARY_PATH']=str(lib)+':'+str(sysroot/'usr/lib')
                rustc=[str(sysroot/'usr/bin/rustc'),'--sysroot',str(sysroot/'usr')]
                output=subprocess.check_output(rustc+['--version'],env=env,text=True)
                ensure(LOCK[language]['version'] in output,'Wrong Rust version'); print(output.strip())
                source=base/'smoke.rs'; source.write_text('fn main(){assert_eq!((0..8).sum::<u32>(),28);println!("RUST_SMOKE_OK 28");}\n')
                run(*rustc,str(source),'-o',str(base/'smoke'),env=env)
                run(str(base/'smoke'),env=env)
            else:
                rh=sysroot/'usr/lib/R'
                for name in ['Makeconf','Renviron.site','Rprofile.site','ldpaths','repositories']:
                    path=rh/'etc'/name; path.unlink(missing_ok=True); path.symlink_to('../../../../etc/R/'+name)
                path=rh/'etc/Renviron'; path.unlink(missing_ok=True); path.symlink_to('Renviron.ucf')
                env['R_HOME']=str(rh);env['LD_LIBRARY_PATH']=str(rh/'lib')+':'+str(lib)
                r=[str(rh/'bin/exec/R'),'--vanilla','--slave']
                output=subprocess.check_output(r+['--version'],env=env,text=True)
                ensure(LOCK[language]['version'] in output,'Wrong R version');print(output.splitlines()[0])
                source=base/'smoke.R';source.write_text('stopifnot(sum(0:7)==28); cat("R_SMOKE_OK 28\\n")\n')
                run(*r,'-f',str(source),env=env)
    import sys
    ensure(sys.version_info >= (3,11),'Unsupported Python');assert sum(range(8))==28;print(sys.version.split()[0],"PYTHON_SMOKE_OK 28")
if __name__=='__main__': main()
