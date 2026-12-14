"""Restore ONLY a quality report matching the exact HF address database version."""
import json,os,shutil
from pathlib import Path
from huggingface_hub import HfApi,hf_hub_download
def main():
    root=Path("data")
    raw=root/"quality-report.json"
    raw.unlink(missing_ok=True)
    repo=os.environ.get("HF_DATASET_REPO") or "hub-google/Address"
    token=os.environ.get("HF_TOKEN") or False
    rev=os.environ.get("HF_REVISION") or HfApi(token=token).repo_info(repo_id=repo,repo_type="dataset").sha
    if not rev:raise RuntimeError("HF revision missing")
    db=json.loads((root/"real-report.json").read_text(encoding="utf-8"))
    try:
        p=hf_hub_download(repo_id=repo,repo_type="dataset",filename="Address/quality-report.json",revision=rev,token=token)
    except Exception as e:
        print("::warning::HF該版本尚無座標品質報告: "+str(e)[:150],flush=True)
        return
    q=json.loads(Path(p).read_text(encoding="utf-8"))
    official=q.get("sources",{}).get("district_boundaries",{})
    valid=(q.get("generated_at")==db.get("generated_at")
        and q.get("total_unique_doors")==db.get("total_distinct")
        and official.get("status")=="verified" and official.get("entries",0)>=368
        and isinstance(q.get("outside_district_points"),list)
        and sum(c.get("unassessed_coordinate_rows",0) for c in q.get("cities",{}).values())==0)
    if not valid:
        print("::warning::HF品質報告版本或驗證範圍與正式資料庫不相符，不當成已確認",flush=True)
        return
    shutil.copyfile(p,raw)
    print("HF_BOUNDARY_FLAGS_RESTORED "+str(len(q["outside_district_points"]))+" verified points at "+rev,flush=True)
if __name__=="__main__":main()
