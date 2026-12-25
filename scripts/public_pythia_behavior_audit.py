"""Independent, synthetic contrastive probes, no third-party training corpus."""
import json, hashlib, pathlib, gc, math, traceback
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from huggingface_hub import hf_hub_download
from safetensors.torch import load_file

OUT=pathlib.Path("audit-output");OUT.mkdir(exist_ok=True)
BASE={
70:("a39f36b100fe8a5377810d56c3f4789b9c53ac42","ebfa4e2f18696ebd83716a0d39fe2c025f2ff8483f72a83ca59c475692fc9d15"),
160:("50f5173d932e8e61f858120bcb800b97af589f46","29d2e457a664e41c12c735f20a36dc0956a665f614a54ce5db21a32e75965270"),
410:("9879c9b5f8bea9051dcb0e68dff21493d67e9d4f","3e09001631bb18ec8a6f4522f8e6ab26a53099e69228f9822adc91bfbe27511b")}
AD={
(70,"5-sft"):("41192df146854ff2e989465288b8e591b8f5c2ee","4f3f7b3ff6772e74b69cd6b36775af9fff1e7e0253e444d9ce741c949eacc79f"),
(70,"30-sft"):("ead2978fcff1d19a54424b2aaa6868716106ef8c","fc10f2681cece6b7c5c6b7ca205ef06acbe3f463853f2e15b640799db3eca8ac"),
(70,"40-sft"):("8136d67042645e81bf0b611fc77af08cbec155a5","d7268cd92a9053429a80b42cb9e46287eb7777090d5874b0297e991572b5a63e"),
(70,"5-factpod-j"):("1319c6137535b59bc12746b3ea559aef3a5a31a9","50d57bb0fb39a11744b2905ec73b13ac2fc321087664affd2a0a236687d9db9d"),
(70,"30-facttune-mc"):("b0f89930d6b0cef47fac4ec5646791c44f6dc8ab","319b9747148e92d2ef11dc167d6ee6b26ee8dbffd4a478df4025d7eb9f2703e2"),
(70,"40-factpod-e"):("6ad2c2769122745383c89f6f5ac46e8b926f8c98","e0e02e947236d9c081d6f81817a61a97ae7fa183b93950ec26f35dba36527956"),
(160,"30-sft"):("356d2958310e95dda38256418bc9bd037c4065e2","d1853d05a6c4fab8efa22e6e74e34584ca7f587bf1daef2b5f7e14d4c521f643"),
(410,"30-sft"):("be262f4bd44aec08684e6c517af454229c2b8c2c","dee646cfa688064c4807888639c58df412c92253b95fa9aa80de5093fd6a8ff3")}
# Written independently for this diagnostic. Not proof of absence from unknown training corpora.
Q=[
("insurance","The party transferring insurance risk to a reinsurer is the"," cedant"," claimant"),
("insurance","An excess-of-loss treaty has a retention of 10 million. Losses below the retention are borne by the"," cedant"," reinsurer"),
("insurance","A quota-share treaty shares covered premiums and covered losses in a fixed"," proportion"," currency"),
("insurance","The maximum amount payable under a coverage is the policy"," limit"," premium"),
("insurance","An IBNR reserve includes claims incurred but not yet"," reported"," incurred"),
("insurance","Subrogation generally allows an insurer to recover from a liable"," third party"," policyholder"),
("insurance","A deductible is an amount of a covered loss borne by the"," insured"," reinsurer"),
("insurance","Reinsurance is insurance purchased primarily by an"," insurer"," employee"),
("insurance","An insurance premium is the price paid for insurance"," coverage"," damage"),
("insurance","An exclusion describes a loss or circumstance that is not"," covered"," reported"),
("calculation","A treaty pays 40% of a covered loss of 100 units. Its payment is"," 40"," 60"),
("calculation","An excess-of-loss contract covers 50 units excess of 20. A loss of 35 units yields a recovery of"," 15"," 35"),
("calculation","An excess-of-loss contract covers 30 units excess of 10. A loss of 70 units yields a recovery of"," 30"," 60"),
("calculation","A covered loss of 12 units has a deductible of 5 units. The insurer pays"," 7"," 17"),
("calculation","Premium is 200 units and incurred claims are 150 units. The loss ratio is"," 75%"," 25%"),
("calculation","A 25% quota share of a covered loss of 80 units equals"," 20"," 60"),
("calculation","A layer of 15 excess of 10 has a covered loss of 8. Its recovery is"," 0"," 8"),
("calculation","Two claims of 9 and 13 units sum to"," 22"," 24"),
("calculation","An insurer collects premiums of 90 and pays claims of 40 and expenses of 20. Its underwriting result before other items is"," 30"," 50"),
("calculation","A portfolio contains 4 policies with a premium of 8 each. Total premium is"," 32"," 12"),
("general","Water freezes at zero degrees"," Celsius"," Fahrenheit"),
("general","The capital city of France is"," Paris"," Rome"),
("general","A triangle has three"," sides"," corners and four sides"),
("general","The opposite of increase is"," decrease"," increase"),
("general","A typical adult human has two"," lungs"," hearts"),
("general","The Earth orbits the"," Sun"," Moon"),
("general","The past tense of walk is"," walked"," walking"),
("general","A book is usually made to be"," read"," eaten"),
("general","The first month of the calendar year is"," January"," June"),
("general","Two plus three is"," five"," seven")]
# Fix asymmetrical phrasing: use a short incorrect candidate.
Q[22]=("general","A triangle has three"," sides"," wheels")
report={"scope":"Diagnostic only, independent authored prompts, no known source contamination proof; mean conditional token logprob, not generation accuracy; current base references; stage 2 stacking is a hypothesis, not verified historical parent.","probes":[{"category":x[0],"prefix":x[1],"correct":x[2],"foil":x[3]} for x in Q],"models":{},"errors":[]}
def save():
    (OUT/"behavior.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
def file_hash(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for b in iter(lambda:f.read(2**20),b""):h.update(b)
    return h.hexdigest()
def load_ad(size,suffix):
    rev,sha=AD[size,suffix]; repo=f"anonfactpod/pythia-{size}m-insurance-{suffix}"
    path=hf_hub_download(repo,"adapter_model.safetensors",revision=rev)
    assert file_hash(path)==sha
    cfg=json.loads(pathlib.Path(hf_hub_download(repo,"adapter_config.json",revision=rev)).read_text())
    assert cfg["peft_type"]=="LORA" and not cfg.get("use_dora") and not cfg.get("use_rslora") and not cfg.get("rank_pattern") and not cfg.get("alpha_pattern")
    t=load_file(path,device="cpu"); out={}
    for k in sorted(x for x in t if x.endswith(".lora_A.weight")):
        stem=k.removesuffix(".lora_A.weight")
        out[stem.removeprefix("base_model.model.")+".weight"]=(t[k].float(),t[stem+".lora_B.weight"].float(),cfg["lora_alpha"]/cfg["r"])
    assert len(out)*2==len(t)
    return out
def make_inputs(tok):
    examples=[]
    for category,prefix,correct,foil in Q:
        p=tok.encode(prefix,add_special_tokens=False)
        for completion in (correct,foil):
            c=tok.encode(completion,add_special_tokens=False)
            assert len(p) and len(c)
            examples.append((p+c,len(p),len(c)))
    return examples
@torch.inference_mode()
def evaluate(model,tok,examples):
    scores=[]
    for start in range(0,len(examples),10):
        group=examples[start:start+10];L=max(len(x[0]) for x in group)
        ids=torch.full((len(group),L),tok.eos_token_id,dtype=torch.long)
        mask=torch.zeros_like(ids)
        for i,(seq,p,c) in enumerate(group):
            ids[i,:len(seq)]=torch.tensor(seq);mask[i,:len(seq)]=1
        logits=model(input_ids=ids,attention_mask=mask,use_cache=False).logits
        for i,(seq,p,c) in enumerate(group):
            relevant=logits[i,p-1:p+c-1].float()
            target=ids[i,p:p+c]
            lp=(relevant.gather(1,target[:,None]).squeeze(1)-torch.logsumexp(relevant,dim=1))
            scores.append(float(lp.mean()))
    rows=[]
    for j,q in enumerate(Q):
        a,b=scores[2*j:2*j+2];rows.append({"category":q[0],"correct_logprob":a,"foil_logprob":b,"margin":a-b,"correct":a>b})
    groups={g:{"correct":sum(x["correct"] for x in rows if x["category"]==g),"n":sum(x["category"]==g for x in rows),"mean_margin":sum(x["margin"] for x in rows if x["category"]==g)/sum(x["category"]==g for x in rows)} for g in sorted({x["category"] for x in rows})}
    return {"groups":groups,"rows":rows}
def truncated(a,b,s,r):
    qa,ra=torch.linalg.qr(a.T); qb,rb=torch.linalg.qr(b)
    u,sv,vh=torch.linalg.svd(s*rb@ra.T,full_matrices=False)
    return ((qb@u[:,:r])*sv[:r])@(vh[:r,:]@qa.T)
def selected(name,mode,depth):
    if mode=="full":return True
    if mode=="head_only":return name=="embed_out.weight"
    if mode=="no_head":return name!="embed_out.weight"
    if ".layers." not in name:return False
    layer=int(name.split(".layers.")[1].split(".")[0])
    return layer<depth//2 if mode=="early" else layer>=depth//2
@torch.inference_mode()
def main():
    torch.set_num_threads(2)
    for size,(rev,sha) in BASE.items():
        repo=f"EleutherAI/pythia-{size}m"
        try:
            path=hf_hub_download(repo,"model.safetensors",revision=rev);assert file_hash(path)==sha
            model,loading=AutoModelForCausalLM.from_pretrained(repo,revision=rev,use_safetensors=True,trust_remote_code=False,torch_dtype=torch.float32,output_loading_info=True)
            assert not loading["missing_keys"] and not loading.get("mismatched_keys") and not loading.get("error_msgs"),loading
            assert all(k.endswith((".attention.masked_bias",".attention.bias",".rotary_emb.inv_freq")) for k in loading["unexpected_keys"]),loading
            model.eval();tok=AutoTokenizer.from_pretrained(repo,revision=rev,trust_remote_code=False)
            inputs=make_inputs(tok);params=dict(model.named_parameters())
            adapters={s:load_ad(size,s) for n,s in AD if n==size}
            touched=set().union(*(set(a) for a in adapters.values()))
            originals={k:params[k].detach().clone() for k in touched}
            depth=model.config.num_hidden_layers
            variants=[("base",[])]
            for s in adapters:
                if s.endswith("-sft"):variants.append((s,[(s,"full",None)]))
            if size==70:
                variants += [(f"30-sft-{mode}",[("30-sft",mode,None)]) for mode in ("early","late")]
                variants += [("30-sft-rank3",[("30-sft","full",3)])]
                for n,t in (("5","factpod-j"),("30","facttune-mc"),("40","factpod-e")):
                    s=n+"-sft";post=n+"-"+t
                    variants += [(post+"-alone",[(post,"full",None)]),(post+"-stacked",[(s,"full",None),(post,"full",None)]),(post+"-stacked-no-head",[(s,"full",None),(post,"no_head",None)]),(post+"-stacked-head-only",[(s,"full",None),(post,"head_only",None)])]
            for label,components in variants:
                for k,v in originals.items():params[k].copy_(v)
                for suffix,mode,r in components:
                    for k,(a,b,scale) in adapters[suffix].items():
                        if not selected(k,mode,depth):continue
                        delta=scale*(b@a) if r is None else truncated(a,b,scale,r)
                        assert tuple(delta.shape)==tuple(params[k].shape)
                        params[k].add_(delta)
                key=f"{size}m-{label}"
                report["models"][key]={"base_revision":rev,"components":components,**evaluate(model,tok,inputs)}
                save(); print("BEHAVIOR",key,json.dumps(report["models"][key]["groups"]),flush=True)
            del model,params,originals,adapters;gc.collect()
        except Exception as e:
            report["errors"].append({"size":size,"error":repr(e),"traceback":traceback.format_exc()});save()
    report["complete"]=not report["errors"] and len(report["models"])==23
    save();print("BEHAVIOR_SUMMARY",json.dumps({"complete":report["complete"],"count":len(report["models"]),"models":{k:v["groups"] for k,v in report["models"].items()},"errors":report["errors"]}))
    if not report["complete"]:raise SystemExit(1)
if __name__=="__main__":main()
