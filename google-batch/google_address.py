"""Experimental local Google Maps address lookup; no API key.
The undocumented response schema can change. Never retry access denials.
Usage: python google_address.py "address"
       python google_address.py --input input.xlsx --output output.xlsx
"""
import argparse
import csv
import json
import math
import re
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from collections import Counter

FIELDS = ["地址", "正規化後地址", "緯度", "經度"]
ALIASES = ("地址", "原始地址", "輸入地址", "address", "original_address", "raw_address", "input_address", "input")
class Blocked(Exception):
    pass

def normalize(s):
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFKC", s).casefold().replace("臺", "台"), flags=re.UNICODE).replace("_", "")

def parse(raw):
    raw = raw.lstrip()
    if raw.startswith(")]}'"):
        raw = raw[4:].lstrip()
    if not raw.startswith("["):
        raise ValueError("Not a Maps JSON response")
    data = json.loads(raw)
    found = {}
    def visit(p):
        if not isinstance(p, list):
            return
        # Address and marker coordinates must come from the same structured place.
        if len(p) > 39 and isinstance(p[39], str) and isinstance(p[9], list) and len(p[9]) > 3:
            addr, lat, lng = p[39], p[9][2], p[9][3]
            if addr.strip() and type(lat) in (int,float) and type(lng) in (int,float) and math.isfinite(lat) and math.isfinite(lng) and abs(lat)<=90 and abs(lng)<=180 and (lat or lng):
                found[(addr,lat,lng)] = (addr,lat,lng)
        for item in p:
            if isinstance(item,list):
                visit(item)
    visit(data)
    return list(found.values())

# Only convert numeric address components, never arbitrary street-name characters.
_TW_PREFIX = re.compile(r"^(?:(?:台灣|臺灣)\s*)?(?:\d{3,6}\s*)?[\u4e00-\u9fff]{2,3}[縣市]")
_NUMBER = r"[0-9零〇一二兩三四五六七八九十百千]+"
_CJK_DIGITS = dict(zip("零〇一二兩三四五六七八九", [0,0,1,2,2,3,4,5,6,7,8,9]))
def number_text(value):
    if value.isascii() and value.isdigit():
        return value
    if all(c.isdigit() or c in _CJK_DIGITS for c in value):
        return "".join(str(_CJK_DIGITS[c]) if c in _CJK_DIGITS else c for c in value)
    if not all(c in _CJK_DIGITS or c in "十百千" for c in value):
        return value
    total=0
    pending=None
    last_unit=10000
    for c in value:
        if c in _CJK_DIGITS:
            if pending not in (None,0):
                return value
            pending=_CJK_DIGITS[c]
        else:
            unit={"十":10,"百":100,"千":1000}[c]
            if unit>=last_unit:
                return value
            total+=(1 if pending is None else pending)*unit
            pending=None
            last_unit=unit
    return str(total+(pending or 0))

def taiwan_components(address):
    text=unicodedata.normalize("NFKC",address).strip()
    if not _TW_PREFIX.match(text):
        return text,""
    # Parse floors only after a complete numbered doorway. Keep the floor as
    # user-provided text; map coordinates establish the door, not the floor.
    m=re.fullmatch(r"(.+?號(?:之"+_NUMBER+r")?)\s*(地下|B)?\s*("+_NUMBER+r")\s*(?:樓|[fF])(?:\s*之\s*("+_NUMBER+r"))?",text)
    floor=""
    if m:
        text=m[1]
        floor=("地下" if m[2] else "")+number_text(m[3])+"樓"+("之"+number_text(m[4]) if m[4] else "")
    text=re.sub(r"("+_NUMBER+r")(?=[段巷弄號])",lambda m:number_text(m[1]),text)
    text=re.sub(r"(?<=號之)("+_NUMBER+r")$",lambda m:number_text(m[1]),text)
    # Normalize explicitly written subnumber before or after the door marker.
    text=re.sub(r"("+_NUMBER+r")之("+_NUMBER+r")號$",lambda m:number_text(m[1])+"號之"+number_text(m[2]),text)
    return text,floor


def lookup_once(address, lang="zh-TW", region=None):
    row=[address,None,None,None]
    if not address.strip():
        return row,"empty",[]
    query=address
    params={"tbm":"map","hl":lang,"q":query}
    if region:
        params["gl"]=region
    url="https://www.google.com/search?"+urlencode(params)
    try:
        with urlopen(Request(url,headers={"User-Agent":"Address-local-experiment/1.0","Accept":"application/json"}),timeout=20) as response:
            if "google.com/sorry" in response.geturl() or "consent.google" in response.geturl():
                raise Blocked("Consent or access restriction")
            raw=response.read(8_000_000).decode("utf-8")
    except HTTPError as e:
        if e.code in (401,403,429,451):
            raise Blocked("HTTP "+str(e.code)) from e
        if e.code == 400:
            # A bad request is not by itself evidence of a rate limit.
            # Inspect only for explicit access restriction indicators; never retry.
            body=e.read(16384).decode("utf-8",errors="replace").lower()
            if any(t in body for t in ("unusual traffic","/sorry/","automated queries","recaptcha","access denied","too many requests")):
                raise Blocked("HTTP 400 with access restriction") from e
            return row,"http_400",[]
        return row,"http_"+str(e.code),[]
    except (URLError,TimeoutError,OSError):
        return row,"network_error",[]
    try:
        candidates=parse(raw)
    except (ValueError,RecursionError):
        raise Blocked("Unexpected response; stop rather than retry")
    # Google supplies the result order. Do not compare, rewrite or reject
    # returned addresses based on the user's input. Keep all candidates.
    if candidates:
        row[1:]=candidates[0]
        return row,"matched",candidates
    return row,"not_found",[]


def fallback_queries(address):
    """Alternative search strings only; never change Google output or door digits."""
    text=unicodedata.normalize("NFKC",address).strip()
    if not _TW_PREFIX.match(text):
        return []
    # Remove only trailing annotation after a numbered doorway, not street names.
    note=re.fullmatch(r"(.+?號(?:之"+_NUMBER+r")?)(?:\s*[^()]*樓[^()]*)?\s*(?:\([^()]*\)\s*)+",text)
    cleaned=text
    floor_number=r"[0-9零〇一二兩三四五六七八九十百千壹貳參肆伍陸柒捌玖拾佰仟]+" 
    if note:
        cleaned=re.sub(r"(?:\s*\([^()]*\))+\s*$","",text).strip()
    # Remove a floor/unit suffix after a complete door, keeping the actual door.
    # Do not choose one of several separate door numbers.
    door=re.fullmatch(r"(.+?號(?:之"+_NUMBER+r")?)\s*(?:地下|B)?\s*"+floor_number+r"(?:\s*[、,及與至~-]\s*"+floor_number+r")*\s*(?:樓|[fF])(?:\s*(?:之|-)\s*"+floor_number+r")?(?:\s*"+floor_number+r"室)?",cleaned)
    if door:
        cleaned=door[1]
    # Strip a duplicated county/city prefix or an intervening postal code only
    # when the identical named administrative prefix is repeated.
    cleaned=re.sub(r"^([\u4e00-\u9fff]{2,3}[縣市][\u4e00-\u9fff]{1,4}?[區鄉鎮市])(?:\d{3,6}\s*)?\1",r"\1",cleaned)
    cleaned=re.sub(r"^([\u4e00-\u9fff]{2,3}[縣市])([\u4e00-\u9fff]{1,4}?[區鄉鎮市])\d{3,6}\s*\2",r"\1\2",cleaned)
    # The fallback is a less specific building search, not a correction.
    # Keep compound door numbers intact.
    variants=[cleaned]
    variants.append(re.sub(r"(?<=[0-9])-(?=[0-9]+號)", "之", cleaned))
    return list(dict.fromkeys(q for q in variants if q and q!=address))

def lookup(address, lang="zh-TW", region=None, details=None):
    row,status,candidates=lookup_once(address,lang,region)
    if details is not None:
        details.update(search_query=address, attempts=1)
    if status!="not_found":
        return row,status,candidates
    # Only a successfully decoded empty response permits a different search.
    # Never repeat HTTP 400 or any access denial; preserve existing safeguards.
    for query in fallback_queries(address)[:2]:
        time.sleep(2)
        if details is not None:
            details.update(search_query=query, attempts=details["attempts"]+1)
        alt,alt_status,candidates=lookup_once(query,lang,region)
        if candidates:
            return [address,*alt[1:]],"matched",candidates
        if alt_status!="not_found":
            return row,alt_status,[]
    return row,"not_found",[]

def read_rows(path):
    if path.suffix.lower()==".xlsx":
        from openpyxl import load_workbook
        wb=load_workbook(path,read_only=True,data_only=True)
        try:
            rows=list(wb.active.values)
        finally:
            wb.close()
    else:
        with path.open(encoding="utf-8-sig",newline="") as f:
            rows=list(csv.reader(f))
    if not rows:
        return []
    header=[str(x or "").strip().casefold() for x in rows[0]]
    idx=next((header.index(x) for x in ALIASES if x in header),None)
    if idx is None:
        if len(header)==1:
            idx=0
            # Unknown single-column header: preserve rather than silently discard.
        else:
            raise ValueError("Address column not found: "+str(header))
        start=0
    else:
        start=1
    return [str(r[idx] or "") if idx<len(r) else "" for r in rows[start:] if any(x is not None and x!="" for x in r)]

def write_rows(path, rows):
    if path.suffix.lower()==".xlsx":
        from openpyxl import Workbook
        wb=Workbook()
        ws=wb.active
        ws.append(FIELDS)
        for row in rows:
            ws.append(row)
            for cell in ws[ws.max_row][:2]:
                if cell.value is not None:
                    cell.data_type="s"
        wb.save(path)
    else:
        with path.open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.writer(f)
            w.writerow(FIELDS)
            for row in rows:
                w.writerow([("'"+x if isinstance(x,str) and x.startswith(("=","+","-","@","\t","\r")) else x) for x in row])

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("address",nargs="?")
    ap.add_argument("--input",type=Path)
    ap.add_argument("--output",type=Path,default=Path("address-output.xlsx"))
    ap.add_argument("--report",type=Path,default=Path("address-report.json"))
    ap.add_argument("--lang",default="zh-TW")
    ap.add_argument("--delay",type=float,default=2.0)
    ap.add_argument("--region",default=None,help="Optional country bias, e.g. tw")
    args=ap.parse_args()
    if not args.input:
        query=args.address or input("地址：")
        row,status,candidates=lookup(query,args.lang,args.region)
        print(json.dumps(dict(zip(FIELDS,row)),ensure_ascii=False))
        print("Status:",status,file=sys.stderr)
        if len(candidates)>1:
            print("Google candidates:",json.dumps(candidates,ensure_ascii=False),file=sys.stderr)
        return
    addresses=read_rows(args.input)
    counts=Counter()
    rows=[]
    report=[]
    stop=None
    consecutive_errors=0
    def checkpoint():
        summary={"total":len(addresses),"processed":len(rows),"counts":dict(counts),"stop":stop,"with_google_candidates":sum(r["candidate_count"]>0 for r in report),"with_address_and_coordinates":counts["matched"]}
        tmp=args.report.with_suffix(".tmp.json")
        tmp.write_text(json.dumps({"summary":summary,"rows":report},ensure_ascii=False,indent=2),encoding="utf-8")
        tmp.replace(args.report)
        return summary
    for i,address in enumerate(addresses):
        if stop:
            row,status,candidates=[address,None,None,None],"not_attempted",[]
        else:
            try:
                row,status,candidates=lookup(address,args.lang,args.region)
                consecutive_errors=consecutive_errors+1 if status=="network_error" or status.startswith("http_5") else 0
                if consecutive_errors>=3:
                    stop="3 consecutive network/server errors"
            except Blocked as e:
                stop=str(e)
                row,status,candidates=[address,None,None,None],"blocked",[]
            if not stop and i+1<len(addresses):
                time.sleep(max(1.0,args.delay))
        counts[status]+=1
        rows.append(row)
        report.append({"row":i+1,"status":status,"candidate_count":len(candidates),"google_candidates":candidates,"output":row})
        checkpoint()
        if (i+1)%10==0:
            print("PROGRESS",i+1,dict(counts),flush=True)
            write_rows(args.output,rows)
    write_rows(args.output,rows)
    summary=checkpoint()
    print("SUMMARY",json.dumps(summary,ensure_ascii=False),flush=True)

if __name__=="__main__":
    main()
