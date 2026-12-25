#!/usr/bin/env python3
"""One entrypoint for generic pinned runtime smoke. Independent results, no model data."""
import argparse, json, pathlib, subprocess, sys
HERE=pathlib.Path(__file__).resolve().parent
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--cache", type=pathlib.Path, required=True)
    p.add_argument("--offline", action="store_true")
    a=p.parse_args()
    cache=a.cache.resolve(); cache.mkdir(parents=True,exist_ok=True)
    matrix={}
    for name, tool, extra in [
        ("rust",HERE/"native/native-sync.py",["--only","rust"]),
        ("r",HERE/"native/native-sync.py",["--only","r"]),
        ("rattle",HERE/"rattle/rattle-sync.py",[]),
    ]:
        dest=cache/("native" if name in ("rust","r") else name)
        argv=[sys.executable,str(tool),"--cache",str(dest)]+extra
        if a.offline: argv+=["--offline"]
        result=subprocess.run(argv,capture_output=True,text=True)
        matrix[name]={"status":"passed" if result.returncode==0 else "blocked","exit":result.returncode,
                      "stdout":result.stdout.strip(),"stderr":result.stderr.strip()}
    matrix["python"]={"version":sys.version.split()[0],"status":"passed" if sum(range(8))==28 else "failed","result":sum(range(8))}
    print(json.dumps(matrix,indent=2,sort_keys=True))
    return 0 if all(x["status"]=="passed" for x in matrix.values()) else 1
if __name__=="__main__": sys.exit(main())
