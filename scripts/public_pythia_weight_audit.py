"""Public-weight, CPU-only, research audit. No source examples or raw weights uploaded."""
import hashlib, json, os, pathlib, re, traceback, gc
import numpy as np
from huggingface_hub import HfApi, hf_hub_download
from safetensors import safe_open
from safetensors.numpy import load_file
import torch

OUT=pathlib.Path("audit-output"); OUT.mkdir(exist_ok=True)
API=HfApi()
SPECS={70:["5-sft","30-sft","40-sft","5-factpod-j","30-facttune-mc","40-factpod-e"],160:["30-sft"],410:["30-sft"]}
KNOWN={"70m-insurance-30-sft":"fc10f2681cece6b7c5c6b7ca205ef06acbe3f463853f2e15b640799db3eca8ac","70m-insurance-40-sft":"d7268cd92a9053429a80b42cb9e46287eb7777090d5874b0297e991572b5a63e","70m-insurance-30-facttune-mc":"319b9747148e92d2ef11dc167d6ee6b26ee8dbffd4a478df4025d7eb9f2703e2","160m-insurance-30-sft":"d1853d05a6c4fab8efa22e6e74e34584ca7f587bf1daef2b5f7e14d4c521f643","410m-insurance-30-sft":"dee646cfa688064c4807888639c58df412c92253b95fa9aa80de5093fd6a8ff3"}
report={"scope":"public weight analysis only; current base revision is a reference, not proven historical initialization","base":{},"adapters":{},"pairs":[],"errors":[]}
def save():
    (OUT/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
def fetch(repo, filename, info, expected=None):
    f=pathlib.Path(hf_hub_download(repo,filename,revision=info.sha))
    h=hashlib.sha256()
    with f.open("rb") as stream:
        for chunk in iter(lambda:stream.read(2**20),b""):h.update(chunk)
    digest=h.hexdigest()
    sibling=next((x for x in info.siblings if x.rfilename==filename),None)
    published=getattr(getattr(sibling,"lfs",None),"sha256",None)
    if published is None and sibling is not None and isinstance(sibling.lfs,dict):published=sibling.lfs.get("sha256")
    if published and digest!=published:raise ValueError("LFS SHA mismatch "+repo)
    if expected and digest!=expected:raise ValueError("prior published SHA mismatch "+repo)
    return f,{"file":filename,"bytes":f.stat().st_size,"sha256":digest,"published_sha256":published,"published_match":None if published is None else True,"prior_expected_match":None if expected is None else True}
def info(repo):
    i=API.model_info(repo,files_metadata=True)
    if not i.sha:raise ValueError("no resolved revision")
    return i
def stats(t,key=""):
    x=t.float(); finite=torch.isfinite(x)
    nonfinite=int((~finite).sum())
    if nonfinite:
        # Legacy GPT-NeoX serializes a non-trainable attention mask sentinel.
        # Only permit negative infinity in the exact masked_bias buffer.
        if not (key.endswith(".attention.masked_bias") and torch.isneginf(x[~finite]).all()):
            raise ValueError(f"nonfinite tensor {key}: {nonfinite}/{x.numel()}")
        return {"shape":list(t.shape),"dtype":str(t.dtype),"n":t.numel(),"norm":None,"max_abs":None,"nonfinite":nonfinite,"classification":"attention_mask_buffer_negative_infinity"}
    return {"shape":list(t.shape),"dtype":str(t.dtype),"n":t.numel(),"norm":float(torch.linalg.vector_norm(x)),"max_abs":float(x.abs().max()) if x.numel() else 0.,"nonfinite":0}
def basefiles(i):
    names={x.rfilename for x in i.siblings}
    if "model.safetensors" in names:return ["model.safetensors"]
    files=sorted(x for x in names if re.fullmatch(r"model-\d+-of-\d+\.safetensors",x))
    if files:return files
    raise ValueError("no safe base weights; do not deserialize pickle")
def getbase(size):
    repo=f"EleutherAI/pythia-{size}m"; i=info(repo); cfgp,_=fetch(repo,"config.json",i)
    cfg=json.loads(cfgp.read_text()); files=[]; b={}
    for fn in basefiles(i):
        p,meta=fetch(repo,fn,i);files.append(meta)
        with safe_open(str(p),framework="pt",device="cpu") as f:
            for k in f.keys():
                if k in b:raise ValueError("duplicate base tensor")
                b[k]=f.get_tensor(k)
    inventory={k:stats(t,k) for k,t in b.items()}
    report["base"][str(size)]={"repo":repo,"revision":i.sha,"files":files,"config":cfg,"tensor_count":len(b),"scalar_count":sum(x["n"] for x in inventory.values()),"tensors":inventory}
    save()
    print("BASE_VERIFIED",size,i.sha,len(b),sum(x["n"] for x in inventory.values()),flush=True)
    return b,cfg
def getadapter(size,suffix,b,cfg):
    name=f"pythia-{size}m-insurance-{suffix}";repo="anonfactpod/"+name;i=info(repo)
    cpath,cmeta=fetch(repo,"adapter_config.json",i);c=json.loads(cpath.read_text())
    assert c["peft_type"]=="LORA" and not c.get("use_dora") and not c.get("use_rslora") and not c.get("rank_pattern") and not c.get("alpha_pattern") and not c.get("fan_in_fan_out")
    p,meta=fetch(repo,"adapter_model.safetensors",i,KNOWN.get(name.removeprefix("pythia-")))
    with safe_open(str(p),framework="pt",device="cpu") as f:t={k:f.get_tensor(k) for k in f.keys()}
    inv={k:stats(v,k) for k,v in t.items()}
    keys=sorted(k for k in t if k.endswith(".lora_A.weight"))
    assert len(keys)*2==len(t)
    scale=c["lora_alpha"]/c["r"]; modules={}; factors={}
    for k in keys:
        stem=k.removesuffix(".lora_A.weight");bk=stem+".lora_B.weight"
        a=t[k].double().numpy();bb=t[bk].double().numpy()
        assert a.shape[0]==bb.shape[1]==c["r"]
        basekey=stem.removeprefix("base_model.model.")+".weight"
        if basekey not in b:raise ValueError("unmatched base "+basekey)
        w=b[basekey]
        assert tuple(w.shape)==(bb.shape[0],a.shape[1])
        qa,ra=np.linalg.qr(a.T); qb,rb=np.linalg.qr(bb)
        singular=np.linalg.svd(scale*rb@ra.T,compute_uv=False)
        sq=float(singular@singular); pwr=singular**2/sq if sq else np.zeros_like(singular)
        # Dense block cross-check and per-row magnitudes for every effective entry.
        # Avoid materializing the full vocab projection.
        dense_sq=0.;peak=0.;head_sq=None
        if stem.endswith("query_key_value"):
            head=cfg["hidden_size"]//cfg["num_attention_heads"];head_sq=np.zeros(3)
        for start in range(0,bb.shape[0],512):
            d=scale*bb[start:start+512]@a
            dense_sq+=float(np.sum(d*d));peak=max(peak,float(np.max(np.abs(d))))
            if head_sq is not None:
                for j,v in enumerate(np.sum(d*d,axis=1)):head_sq[((start+j)//head)%3]+=v
        assert np.isclose(sq,dense_sq,rtol=1e-10,atol=1e-10)
        wn=float(torch.linalg.vector_norm(w.float()))
        modules[basekey]={"shape":list(w.shape),"delta_norm":sq**.5,"delta_rms":(sq/w.numel())**.5,"max_abs_delta":peak,"base_reference_norm":wn,"relative_to_current_base_reference":sq**.5/wn if wn else None,"singular_values":singular.tolist(),"top3_energy":float(pwr[:3].sum()),"effective_rank":float(np.exp(-sum(float(x*np.log(x)) for x in pwr if x>0))),"qkv_energy":None if head_sq is None or not sq else (head_sq/sq).tolist()}
        factors[basekey]=(a,bb,scale,sq)
    report["adapters"][name]={"repo":repo,"revision":i.sha,"config":c,"config_file":cmeta,"weight_file":meta,"tensor_count":len(t),"scalar_count":sum(x["n"] for x in inv.values()),"all_tensors":inv,"modules":modules,"effective_entries":sum(np.prod(v["shape"]).item() for v in modules.values())}
    save();print("ADAPTER_VERIFIED",name,i.sha,len(t),sum(x["n"] for x in inv.values()),flush=True);return factors
def pair(left,right,lf,rf):
    rows={}
    for k in sorted(lf.keys()&rf.keys()):
        a,b,s,n=lf[k];c,d,t,m=rf[k]
        ip=float(s*t*np.sum((b.T@d)*(a@c.T)))
        rows[k]={"cosine":ip/(n*m)**.5 if n*m else None,"delta_difference_norm":max(0,n+m-2*ip)**.5}
    report["pairs"].append({"left":left,"right":right,"shared_modules":rows,"scope":"effective updates, conditional on declared parent; second-stage is not total base delta"})
    save()
def main():
    torch.set_num_threads(2)
    for size,suffixes in SPECS.items():
        try:b,cfg=getbase(size)
        except Exception as e:
            report["errors"].append({"base":size,"error":str(e)});save();continue
        adapters={}
        for suffix in suffixes:
            try:adapters[suffix]=getadapter(size,suffix,b,cfg)
            except Exception as e:report["errors"].append({"adapter":f"{size}m-{suffix}","error":str(e)});save()
        for i,left in enumerate(adapters):
            for right in list(adapters)[i+1:]:pair(f"{size}m-{left}",f"{size}m-{right}",adapters[left],adapters[right])
        del b,adapters;gc.collect()
    report["complete"]=len(report["base"])==3 and len(report["adapters"])==8 and not report["errors"]
    save()
    print(json.dumps({"complete":report["complete"],"bases":list(report["base"]),"adapters":list(report["adapters"]),"errors":report["errors"]},indent=2))
    print("AUDIT_SUMMARY",json.dumps({"base":{k:{"revision":v["revision"],"files":v["files"],"tensor_count":v["tensor_count"],"scalar_count":v["scalar_count"]} for k,v in report["base"].items()},"adapters":{k:{"revision":v["revision"],"weight_file":v["weight_file"],"tensor_count":v["tensor_count"],"scalar_count":v["scalar_count"],"effective_entries":v["effective_entries"],"module_count":len(v["modules"]),"module_norms":{m:x["delta_norm"] for m,x in v["modules"].items()}} for k,v in report["adapters"].items()},"errors":report["errors"]}))
    if not report["complete"]:raise SystemExit(1)
if __name__=="__main__":main()
