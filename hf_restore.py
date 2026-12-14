"""Restore published HF SQLite + report as one pinned revision; keep old DB on failure."""
import json, os, shutil, sqlite3
from pathlib import Path
from huggingface_hub import HfApi, hf_hub_download

def main():
    token=os.environ.get("HF_TOKEN") or False
    repo=os.environ.get("HF_DATASET_REPO") or "hub-google/Address"
    api=HfApi(token=token)
    revision=os.environ.get("HF_REVISION") or api.repo_info(repo_id=repo,repo_type="dataset").sha
    if not revision: raise RuntimeError("HF revision unavailable")
    opts=dict(repo_id=repo,repo_type="dataset",revision=revision,token=token)
    report=Path(hf_hub_download(filename="Address/report.json",**opts))
    expected=json.loads(report.read_text(encoding="utf-8"))
    if expected.get("total_distinct",0)<=0: raise RuntimeError("HF has no verified doorplates")
    root=Path("data"); root.mkdir(exist_ok=True)
    tmp=root/"address.restore.sqlite"
    try:
        shutil.copyfile(hf_hub_download(filename="Address/DB/address.sqlite",**opts),tmp)
        with sqlite3.connect(tmp.as_uri() if tmp.is_absolute() else tmp.resolve().as_uri()+"?mode=ro",uri=True) as c:
            if c.execute("PRAGMA integrity_check").fetchone()[0]!="ok": raise RuntimeError("SQLite integrity failed")
            actual=dict(c.execute("SELECT city,COUNT(DISTINCT normalized) FROM address GROUP BY city"))
            if sum(actual.values())!=expected["total_distinct"] or any(actual.get(k,0)!=v for k,v in expected["cities"].items()): raise RuntimeError("DB/report mismatch")
        os.replace(tmp,root/"address.sqlite")
        shutil.copyfile(report,root/"real-report.json")
        print("Restored "+str(sum(actual.values()))+" verified addresses at "+revision)
    finally:
        tmp.unlink(missing_ok=True)
if __name__=="__main__": main()
