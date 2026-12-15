"""GitHub-only encrypted address batch pipeline. No plaintext artifacts or logs."""
import base64
import gzip
import io
import json
import os
import re
import sys
import time
from pathlib import Path
from collections import Counter
from datetime import datetime, timezone
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from google_address import lookup, Blocked

def decode(s): return base64.b64decode(s,validate=True)
def encode(b): return base64.b64encode(b).decode("ascii")
def stamp(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def aad(id): return ("address-batch:"+id).encode()
def seal(key,id,data):
    iv=os.urandom(12)
    return {"iv":encode(iv),"data":encode(AESGCM(key).encrypt(iv,gzip.compress(json.dumps(data,ensure_ascii=False).encode()),aad(id)))}
def open_seal(key,id,env):
    raw=AESGCM(key).decrypt(decode(env["iv"]),decode(env["data"]),aad(id))
    if len(raw)>2_000_000: raise ValueError("Payload too large")
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
        plain=f.read(2_000_001)
    if len(plain)>2_000_000: raise ValueError("Decompressed payload too large")
    return json.loads(plain)
def load():
    id=os.environ["JOB_ID"]
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",id): raise ValueError("Invalid ID")
    env=json.loads(os.environ["BATCH_ENVELOPE"])
    if len(os.environ["BATCH_ENVELOPE"])>60000: raise ValueError("Envelope too large")
    pem=os.environ["ADDRESS_BATCH_PRIVATE_KEY"].encode()
    private=serialization.load_pem_private_key(pem,password=None)
    key=private.decrypt(decode(env["key"]),padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()),algorithm=hashes.SHA256(),label=None))
    data=open_seal(key,id,env)
    rows=data["addresses"]
    if data["id"]!=id or not isinstance(rows,list) or not 1<=len(rows)<=1000 or any(not isinstance(s,str) or not s.strip() or len(s)>300 for s in rows): raise ValueError("Invalid address list")
    return id,key,rows
def prepare():
    id,key,rows=load()
    n=min(15,len(rows))
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:
        print("matrix="+json.dumps([{"worker":i,"start":len(rows)*i//n,"end":len(rows)*(i+1)//n} for i in range(n)]),file=f)
        print("workers="+str(n),file=f)
    print("PREPARED",len(rows),"rows;",n,"workers")
def query():
    id,key,rows=load()
    n=int(os.environ["WORKERS"]); i=int(os.environ["SHARD"])
    start=int(os.environ["START"]); end=int(os.environ["END"])
    if not 0<=i<n or (start,end)!=(len(rows)*i//n,len(rows)*(i+1)//n): raise ValueError("Invalid assigned range")
    results=[]; stop=None; errors=0; outcomes=Counter()
    started=stamp(); events=[]
    for j in range(start,end):
        if stop: break
        details={}
        try:
            row,status,candidates=lookup(rows[j],details=details)
            candidate_count=len(candidates)
            errors=errors+1 if status=="network_error" or status.startswith("http_5") else 0
            if errors>=3: stop="network"
        except Blocked as e:
            row,status=[rows[j],None,None,None],"blocked"
            candidates=[]
            candidate_count=0
            stop="schema" if "Unexpected response" in str(e) else "access"
        outcomes[status]+=1
        results.append({"idx":j,"row":row,"status":status,"candidate_count":candidate_count,"candidates":candidates,"search_query":details.get("search_query",rows[j]),"attempts":details.get("attempts",1)})
        if len(results)%10==0 or j+1==end or stop:
            event={"at":stamp(),"processed":len(results),"total":end-start,"outcomes":dict(outcomes)}
            events.append(event)
            print("PROGRESS",json.dumps(event,ensure_ascii=True),flush=True)
        Path("shard.json").write_text(json.dumps(seal(key,id,{"id":id,"shard":i,"results":results,"stop":stop,"started":started,"events":events})))
        if stop: break
        if j+1<end: time.sleep(2)
    print("PROCESSED",len(results),"of",end-start,"stop:",stop)
    if stop: Path("stop.txt").write_text(stop)
def merge():
    id,key,addresses=load()
    rows=[[x,None,None,None] for x in addresses]; seen=set(); matched=0; stopped=False
    diagnostics=[{"status":"not_attempted","candidate_count":0,"candidates":[]} for _ in addresses]
    worker_logs=[]
    for path in sorted(Path("shards").glob("**/shard.json")):
        data=open_seal(key,id,json.loads(path.read_text()))
        if data["id"]!=id: raise ValueError("Wrong job")
        stopped=stopped or bool(data["stop"])
        worker_logs.append({"worker":data["shard"],"started":data.get("started"),"events":data.get("events",[]),"stop":data["stop"]})
        for r in data["results"]:
            i=r["idx"]
            if i in seen or not 0<=i<len(rows) or r["row"][0]!=addresses[i] or len(r["row"])!=4: raise ValueError("Invalid shard")
            seen.add(i); rows[i]=r["row"]; matched+=r["status"]=="matched"
            diagnostics[i]={"status":r["status"],"candidate_count":r.get("candidate_count",0),"candidates":r.get("candidates",[]),"search_query":r.get("search_query",addresses[i]),"attempts":r.get("attempts",1)}
    result={"id":id,"total":len(rows),"finished":len(seen),"matched":matched,"stop":stopped,"rows":rows,"diagnostics":diagnostics,"worker_logs":worker_logs,"merged_at":stamp()}
    content=json.dumps(seal(key,id,result),separators=(",",":")).encode()
    Path("merged.json").write_bytes(content)
    print("SUMMARY",json.dumps({k:v for k,v in result.items() if k not in ("rows","diagnostics","worker_logs")}))
def fixture():
    """Test only: fixed public landmarks, never real user inputs or production keys."""
    from cryptography.hazmat.primitives.asymmetric import rsa
    import hashlib, uuid
    id=str(uuid.uuid5(uuid.NAMESPACE_URL,"address-public-test:"+os.environ["GITHUB_RUN_ID"]))
    id=id[:14]+"4"+id[15:]
    key=hashlib.sha256(("address-public-test:"+os.environ["GITHUB_RUN_ID"]).encode()).digest()
    rows=["臺北市信義區信義路五段7號","臺北市中正區忠孝西路一段49號"]
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    envelope=seal(key,id,{"id":id,"addresses":rows})
    envelope["key"]=encode(private.public_key().encrypt(key,padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()),algorithm=hashes.SHA256(),label=None)))
    os.environ.update(JOB_ID=id,BATCH_ENVELOPE=json.dumps(envelope),ADDRESS_BATCH_PRIVATE_KEY=private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode())
    return id,key,rows,private.public_key()
def selftest():
    from cryptography.hazmat.primitives.asymmetric import rsa
    from unittest.mock import patch
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    pem=private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode()
    id="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"; key=os.urandom(32); rows=["臺北市信義區市府路1號","Tokyo"]
    env=seal(key,id,{"id":id,"addresses":rows})
    env["key"]=encode(private.public_key().encrypt(key,padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()),algorithm=hashes.SHA256(),label=None)))
    with patch.dict(os.environ,{"JOB_ID":id,"ADDRESS_BATCH_PRIVATE_KEY":pem,"BATCH_ENVELOPE":json.dumps(env)}):
        assert load()==(id,key,rows)
    assert open_seal(key,id,seal(key,id,{"rows":rows}))=={"rows":rows}
    print("Encryption roundtrip passed")
if __name__=="__main__":
    try:
        if len(sys.argv)>2 and sys.argv[2]=="--public-fixture": fixture()
        {"prepare":prepare,"query":query,"merge":merge,"selftest":selftest}[sys.argv[1]]()
    except Exception as e:
        print("Pipeline failed:",type(e).__name__,file=sys.stderr)
        sys.exit(1)
