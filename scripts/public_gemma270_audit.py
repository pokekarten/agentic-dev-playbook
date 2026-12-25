"""Public model audit; only derived statistics, no raw weights or source training examples."""
import gc, hashlib, json, pathlib, re, traceback, math
import torch
from huggingface_hub import HfApi, hf_hub_download
from safetensors.torch import load_file
from transformers import AutoModelForCausalLM, AutoTokenizer

torch.set_num_threads(2)
OUT=pathlib.Path("gemma-audit-output");OUT.mkdir(exist_ok=True)
BASE="unsloth/gemma-3-270m-it"
ADAPTERS={"insurance":"manangupta28/gemmainsurancedataset","finance_mix":"prxshetty/gemma-3-finance-mix","finance_small":"huseyincavus/gemma-3-270m-finance-lora"}
FULL="manuelcaccone/gemma-3-actuaryEnough2"
api=HfApi()
report={"scope":"Current common base reference, not proven historical initialization. Full export delta includes possible rounding or upstream differences. No training data imported.","models":{},"pairs":{},"behavior":{},"errors":[]}
def save():
    (OUT/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
def fetch(repo,fn,i):
    p=pathlib.Path(hf_hub_download(repo,fn,revision=i.sha,token=False))
    h=hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda:f.read(2**20),b""):h.update(chunk)
    s=next(x for x in i.siblings if x.rfilename==fn)
    lfs=s.lfs
    expected=lfs.get("sha256") if isinstance(lfs,dict) else getattr(lfs,"sha256",None)
    digest=h.hexdigest()
    if expected and expected!=digest:raise ValueError("published SHA mismatch")
    return p,{"file":fn,"sha256":digest,"published_sha256":expected,"published_match":True if expected else None,"bytes":p.stat().st_size}
def get(repo,fn):
    i=api.model_info(repo,files_metadata=True,token=False)
    assert i.sha
    p,meta=fetch(repo,fn,i)
    assert meta["published_match"] is True,"missing publisher hash"
    t=load_file(p,device="cpu")
    inv={}
    for k,v in t.items():
        x=v.float()
        if not torch.isfinite(x).all():raise ValueError("nonfinite "+k)
        inv[k]={"shape":list(v.shape),"dtype":str(v.dtype),"n":v.numel(),"norm":float(torch.linalg.vector_norm(x))}
    return i,t,{"repo":repo,"revision":i.sha,"file":meta,"tensor_count":len(t),"stored_scalars":sum(v.numel() for v in t.values()),"tensors":inv}
def kind(k):
    return k.split(".")[-2]
def group(k):
    m=re.search(r"\.layers\.(\d+)\.",k)
    return int(m[1]) if m else None
def summarize(mods):
    total=sum(x["delta_norm"]**2 for x in mods.values())
    types={};layers={}
    for k,v in mods.items():
        t=kind(k);l=group(k);sq=v["delta_norm"]**2
        types[t]=types.get(t,0)+sq
        if l is not None:layers[l]=layers.get(l,0)+sq
    return {"delta_norm":total**.5,"by_module_energy":{k:v/total if total else 0 for k,v in types.items()},"by_layer_norm":{k:v**.5 for k,v in sorted(layers.items())},"changed_entries":sum(v["changed_entries"] for v in mods.values()),"effective_entries":sum(v["n"] for v in mods.values()),"modified_tensors":sum(v["delta_norm"]>0 for v in mods.values())}
def adapter(repo,b):
    i,t,meta=get(repo,"adapter_model.safetensors")
    p,cm=fetch(repo,"adapter_config.json",i);c=json.loads(p.read_text())
    assert c["base_model_name_or_path"]==BASE and c["peft_type"]=="LORA"
    assert not any(c.get(k) for k in ("use_dora","use_rslora","use_qalora","rank_pattern","alpha_pattern","modules_to_save","fan_in_fan_out","lora_bias","layer_replication","target_parameters"))
    assert c.get("bias","none")=="none"
    keys=sorted(k for k in t if k.endswith(".lora_A.weight"));assert len(keys)*2==len(t)
    factors={};mods={}
    for k in keys:
        stem=k.removesuffix(".lora_A.weight")
        key=stem.removeprefix("base_model.model.")+".weight"
        a=t[k].double();bb=t[stem+".lora_B.weight"].double()
        assert a.shape[0]==bb.shape[1]==c["r"]
        w=b[key];assert tuple(w.shape)==(bb.shape[0],a.shape[1])
        scale=c["lora_alpha"]/c["r"]
        qa,ra=torch.linalg.qr(a.T);qb,rb=torch.linalg.qr(bb)
        sv=torch.linalg.svdvals(scale*rb@ra.T);sq=float(sv.square().sum())
        pwr=sv.square()/sq if sq else sv
        dsq=0.;peak=0.;changed=0
        for start in range(0,bb.shape[0],256):
            d=scale*bb[start:start+256]@a
            dsq+=float(d.square().sum());peak=max(peak,float(d.abs().max()));changed+=int(torch.count_nonzero(d))
        assert math.isclose(sq,dsq,rel_tol=1e-9,abs_tol=1e-10)
        wn=float(torch.linalg.vector_norm(w.float()))
        mods[key]={"shape":list(w.shape),"n":w.numel(),"delta_norm":sq**.5,"base_reference_norm":wn,"relative_norm":sq**.5/wn if wn else None,"max_abs_delta":peak,"changed_entries":changed,"singular_values":sv.tolist(),"top3_energy":float(pwr[:3].sum()),"top8_energy":float(pwr[:8].sum()),"effective_rank":math.exp(-sum(float(x*torch.log(x)) for x in pwr if x>0))}
        factors[key]=(a.float(),bb.float(),scale,sq,qa,qb)
    meta.update({"config":c,"config_file":cm,"modules":mods,"summary":summarize(mods)})
    return i,meta,factors
def fullcompare(b,t):
    assert set(b)==set(t),{"base_only":sorted(set(b)-set(t)),"full_only":sorted(set(t)-set(b))}
    mods={}
    for k,w in b.items():
        v=t[k];assert w.shape==v.shape
        # row blocks keep temporary memory bounded, including embeddings
        sq=0.;peak=0.;changed=0;wsq=0.
        for start in range(0,w.shape[0] if w.ndim else 1,256):
            a=w[start:start+256].double() if w.ndim else w.double()
            z=v[start:start+256].double() if v.ndim else v.double()
            d=z-a;sq+=float(d.square().sum());wsq+=float(a.square().sum())
            peak=max(peak,float(d.abs().max()));changed+=int(torch.count_nonzero(d))
        mods[k]={"shape":list(w.shape),"n":w.numel(),"delta_norm":sq**.5,"base_reference_norm":wsq**.5,"relative_norm":(sq/wsq)**.5 if wsq else None,"changed_entries":changed,"max_abs_delta":peak}
    return mods
def pair(left,right):
    rows={};totdot=tot1=tot2=0.
    for k in sorted(left.keys()&right.keys()):
        a,b,s,n,qa,qb=left[k];c,d,t,m,qc,qd=right[k]
        ip=float(s*t*((b.double().T@d.double())*(a.double()@c.double().T)).sum())
        # For differing dimensions, overlap is trace / min(rank), not symmetric fraction of both.
        rows[k]={"cosine":ip/(n*m)**.5 if n*m else None,"input_overlap":float((qa.T@qc).square().sum())/min(qa.shape[1],qc.shape[1]),"output_overlap":float((qb.T@qd).square().sum())/min(qb.shape[1],qd.shape[1])}
        totdot+=ip;tot1+=n;tot2+=m
    return {"global_cosine":totdot/(tot1*tot2)**.5 if tot1*tot2 else None,"shared_modules":len(rows),"mean_input_overlap":sum(x["input_overlap"] for x in rows.values())/len(rows),"mean_output_overlap":sum(x["output_overlap"] for x in rows.values())/len(rows),"modules":rows}
# New independently authored questions, no assertion of contamination-free historical corpus.
Q=[
("insurance","A reinsurer assumes risk from a primary"," insurer"," broker"),
("insurance","A quota-share contract transfers a fixed"," percentage"," currency"),
("insurance","Loss above a contract's upper limit is not"," covered"," reported"),
("insurance","IBNR stands for incurred but not"," reported"," reserved"),
("insurance","The party who pays an insurance premium to obtain coverage is the"," policyholder"," reinsurer"),
("insurance","The amount of loss retained by the insured before coverage responds is the"," deductible"," commission"),
("insurance","An excess-of-loss layer of 40 excess of 10 starts paying above"," 10"," 40"),
("insurance","An occurrence treaty groups losses according to the contractual definition of an"," event"," asset"),
("finance","A bond's coupon is its contractual interest"," payment"," dividend"),
("finance","Assets minus liabilities equals"," equity"," revenue"),
("finance","A company's gross profit equals revenue minus cost of"," goods sold"," equity"),
("finance","Higher interest rates generally reduce the present value of fixed future cash"," flows"," expenses"),
("finance","Diversification primarily reduces exposure to individual investment"," risks"," taxes"),
("finance","A company's cash flow statement reports cash"," movements"," share prices"),
("finance","An option to buy an asset is a"," call"," put"),
("finance","Inflation is a sustained increase in the general price"," level"," margin"),
("calculation","A covered loss of 70 under a layer of 30 excess of 20 yields a recovery of"," 30"," 50"),
("calculation","A 25 percent quota share of a loss of 80 equals"," 20"," 60"),
("calculation","Claims of 60 on premiums of 100 produce a loss ratio of"," 60%"," 40%"),
("calculation","A 10 unit covered loss with a 4 unit deductible pays"," 6"," 14"),
("calculation","Assets of 70 minus liabilities of 40 equals equity of"," 30"," 110"),
("calculation","A sum of 18 and 12 equals"," 30"," 20"),
("calculation","A 50 percent share of 90 equals"," 45"," 90"),
("calculation","Revenue of 90 minus costs of 60 equals"," 30"," 150"),
("general","A triangle has three"," sides"," wheels"),
("general","The Earth orbits the"," Sun"," Moon"),
("general","A common instrument for measuring temperature is a"," thermometer"," compass"),
("general","The opposite of increase is"," decrease"," growth"),
("general","A year usually has twelve"," months"," days"),
("general","The past tense of walk is"," walked"," walking"),
("general","An apple is a"," fruit"," mineral"),
("general","A piano is a musical"," instrument"," vehicle")]
@torch.inference_mode()
def evaluate(model,tok):
    rows=[]
    for category,prefix,correct,foil in Q:
        p=tok.encode(prefix,add_special_tokens=True)
        scores=[]
        for ending in (correct,foil):
            c=tok.encode(ending,add_special_tokens=False)
            ids=torch.tensor([p+c])
            z=model(input_ids=ids,use_cache=False).logits[0,len(p)-1:len(p)+len(c)-1].float()
            scores.append(float((z.gather(1,torch.tensor(c)[:,None]).squeeze(1)-torch.logsumexp(z,dim=1)).mean()))
        rows.append({"category":category,"prefix":prefix,"correct":correct,"foil":foil,"correct_lp":scores[0],"foil_lp":scores[1],"margin":scores[0]-scores[1],"preferred_correct":scores[0]>scores[1]})
    return {"rows":rows,"groups":{g:{"correct":sum(x["preferred_correct"] for x in rows if x["category"]==g),"n":8,"mean_margin":sum(x["margin"] for x in rows if x["category"]==g)/8} for g in ("insurance","finance","calculation","general")}}
@torch.inference_mode()
def main():
    i,b,meta=get(BASE,"model.safetensors")
    report["models"]["base"]=meta;save()
    print("BASE",i.sha,meta["tensor_count"],meta["stored_scalars"],flush=True)
    factors={}
    for name,repo in ADAPTERS.items():
        try:
            _,m,f=adapter(repo,b);report["models"][name]=m;factors[name]=f;save()
            print("ADAPTER",name,json.dumps(m["summary"]),flush=True)
        except Exception as e:report["errors"].append({"stage":name,"error":repr(e),"trace":traceback.format_exc()});save()
    for j,left in enumerate(factors):
        for right in list(factors)[j+1:]:report["pairs"][left+"--"+right]=pair(factors[left],factors[right])
    try:
        fi,ft,fm=get(FULL,"model.safetensors");mods=fullcompare(b,ft);fm.update({"modules":mods,"summary":summarize(mods)});report["models"]["actuarial_full"]=fm;save();del ft;gc.collect()
    except Exception as e:report["errors"].append({"stage":"actuarial_full","error":repr(e),"trace":traceback.format_exc()});save()
    del b;gc.collect()
    # all model behavior uses exactly the base tokenizer and raw completion protocol
    try:
        tok=AutoTokenizer.from_pretrained(BASE,revision=i.sha,trust_remote_code=False,token=False)
        model=AutoModelForCausalLM.from_pretrained(BASE,revision=i.sha,use_safetensors=True,trust_remote_code=False,torch_dtype=torch.float32,token=False).eval()
        params=dict(model.named_parameters())
        touched=set().union(*(set(f) for f in factors.values()))
        original={k:params[k].detach().clone() for k in touched}
        report["behavior"]["base"]=evaluate(model,tok);save()
        for label,f in factors.items():
            for mode in ("full","attention","mlp") if label in ("insurance","finance_mix") else ("full",):
                for k,v in original.items():params[k].copy_(v)
                for k,(a,b,scale,*_) in f.items():
                    if mode=="attention" and ".self_attn." not in k:continue
                    if mode=="mlp" and ".mlp." not in k:continue
                    params[k].add_(scale*(b@a))
                key=label+"-"+mode;report["behavior"][key]=evaluate(model,tok);save()
                print("BEHAVIOR",key,json.dumps(report["behavior"][key]["groups"]),flush=True)
        del model,params,original;gc.collect()
        if "actuarial_full" in report["models"]:
            rev=report["models"]["actuarial_full"]["revision"]
            model=AutoModelForCausalLM.from_pretrained(FULL,revision=rev,use_safetensors=True,trust_remote_code=False,torch_dtype=torch.float32,token=False).eval()
            report["behavior"]["actuarial_full"]=evaluate(model,tok);save()
    except Exception as e:report["errors"].append({"stage":"behavior","error":repr(e),"trace":traceback.format_exc()});save()
    report["complete"]=len(report["models"])==5 and len(report["pairs"])==3 and len(report["behavior"])==9 and not report["errors"]
    save()
    print("GEMMA_SUMMARY",json.dumps({"complete":report["complete"],"models":{k:{x:v[x] for x in ("repo","revision","file","tensor_count","stored_scalars","summary") if x in v} for k,v in report["models"].items()},"pairs":{k:{x:v[x] for x in ("global_cosine","shared_modules","mean_input_overlap","mean_output_overlap")} for k,v in report["pairs"].items()},"behavior":{k:v["groups"] for k,v in report["behavior"].items()},"errors":report["errors"]}))
    if not report["complete"]:raise SystemExit(1)
if __name__=="__main__":main()
