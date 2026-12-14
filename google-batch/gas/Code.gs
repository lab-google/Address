// Stateless, fixed-purpose Address relay. Never store or log user data.
const API='https://api.github.com/repos/lab-google/Address', WF='google-batch-web.yml';
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
function out_(data){return ContentService.createTextOutput(JSON.stringify(data)).setMimeType(ContentService.MimeType.JSON);}
function doGet(){return out_({ok:true,service:'address-direct-v1'});}
function gh_(path,method,payload){
  const token=PropertiesService.getScriptProperties().getProperty('ADDRESS_GITHUB_TOKEN');
  if(!token)throw Error('not_configured');
  const options={method:method||'get',headers:{Authorization:'Bearer '+token,Accept:'application/vnd.github+json','X-GitHub-Api-Version':'2026-03-10'},muteHttpExceptions:true,followRedirects:false};
  if(payload){options.contentType='application/json';options.payload=JSON.stringify(payload);}
  return UrlFetchApp.fetch(API+path,options);
}
function captcha_(token){
  const secret=PropertiesService.getScriptProperties().getProperty('ADDRESS_CAPTCHA_SECRET');
  if(!secret||typeof token!=='string'||!token||token.length>4096)throw Error('captcha_required');
  const r=JSON.parse(UrlFetchApp.fetch('https://www.google.com/recaptcha/api/siteverify',{method:'post',payload:{secret:secret,response:token},muteHttpExceptions:true}).getContentText());
  if(!r.success||r.hostname!=='lab-google.github.io')throw Error('captcha_invalid');
}
function limit_(){
  const lock=LockService.getScriptLock();if(!lock.tryLock(3000))throw Error('busy');
  try{
    const p=PropertiesService.getScriptProperties(),day=Utilities.formatDate(new Date(),'Asia/Taipei','yyyy-MM-dd'),minute=Math.floor(Date.now()/60000),old=JSON.parse(p.getProperty('ADDRESS_RATE')||'{}');
    const daily=old.day===day?old.daily||0:0,count=old.minute===minute?old.count||0:0,max=Math.max(1,Math.min(100,Number(p.getProperty('ADDRESS_DAILY_LIMIT'))||20));
    if(daily>=max||count>=2)throw Error('rate_limit');
    p.setProperty('ADDRESS_RATE',JSON.stringify({day:day,daily:daily+1,minute:minute,count:count+1}));
  }finally{lock.releaseLock();}
}
function workTicket_(id,hash){
  if(typeof hash!=='string'||!/^[a-f0-9]{64}$/.test(hash))throw Error('invalid_envelope');
  const expiry=Date.now()+300000;
  return {ok:true,expiry,signature:sign_('work:'+id+':'+hash+':'+expiry)};
}
function verifyWork_(d){
  const {expiry,signature,nonce}=d.work||{};
  if(!Number.isSafeInteger(expiry)||expiry<Date.now()||expiry>Date.now()+300000||
     typeof signature!=='string'||!Number.isSafeInteger(nonce)||nonce<0)throw Error('invalid_work');
  const hash=Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256,d.envelope)
    .map(b=>('0'+(b&255).toString(16)).slice(-2)).join('');
  if(signature!==sign_('work:'+d.job_id+':'+hash+':'+expiry))throw Error('invalid_work');
  const digest=Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256,signature+':'+nonce);
  if(digest[0]!==0||digest[1]!==0||(digest[2]&128)!==0)throw Error('invalid_work');
  const cache=CacheService.getScriptCache(),lock=LockService.getScriptLock();
  if(!lock.tryLock(3000))throw Error('busy');
  try{
    if(cache.get('work:'+signature))throw Error('invalid_work');
    cache.put('work:'+signature,'1',360);
  }finally{lock.releaseLock();}
}
// A stateless signed receipt prevents anonymous artifact-proxy abuse.
function sign_(value){
  const secret=PropertiesService.getScriptProperties().getProperty('ADDRESS_GITHUB_TOKEN');
  if(!secret)throw Error('not_configured');
  const key=Utilities.base64Encode(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256,'address-receipt-v1:'+secret));
  return Utilities.base64EncodeWebSafe(Utilities.computeHmacSha256Signature(value,key)).replace(/=+$/,'');
}
function receipt_(id,runId){
  const expiry=String(Date.now()+86400000);
  return expiry+'.'+sign_(id+':'+runId+':'+expiry);
}
function verifyReceipt_(id,runId,receipt){
  if(typeof receipt!=='string'||!/^\d{13}\.[A-Za-z0-9_-]{43}$/.test(receipt))throw Error('invalid_receipt');
  const [expiry,signature]=receipt.split('.');
  if(Number(expiry)<Date.now())throw Error('invalid_receipt');
  const expected=sign_(id+':'+runId+':'+expiry);let mismatch=0;
  for(let i=0;i<expected.length;i++)mismatch|=expected.charCodeAt(i)^signature.charCodeAt(i);
  if(mismatch!==0)throw Error('invalid_receipt');
}
function submit_(d){
  if(typeof d.envelope!=='string'||d.envelope.length>60000)throw Error('invalid_envelope');
  const e=JSON.parse(d.envelope),b=/^[A-Za-z0-9+/]+={0,2}$/;
  if(!e||Object.keys(e).sort().join(',')!=='data,iv,key'||!['data','iv','key'].every(k=>typeof e[k]==='string'&&b.test(e[k]))||e.iv.length!==16||e.key.length<300||e.key.length>700||e.data.length<24)throw Error('invalid_envelope');
  if(PropertiesService.getScriptProperties().getProperty('ADDRESS_CAPTCHA_SECRET'))captcha_(d.captcha);
  else verifyWork_(d);
  limit_();
  const preview=PropertiesService.getScriptProperties().getProperty('ADDRESS_PREVIEW')==='true';
  const r=gh_('/actions/workflows/'+WF+'/dispatches','post',{ref:preview?'address-gas-direct':'main',inputs:{job_id:d.job_id,envelope:d.envelope}});
  const s=r.getResponseCode();if(s!==200)throw Error('dispatch_failed_'+s);
  const id=String(JSON.parse(r.getContentText()).workflow_run_id);
  if(!/^\d{1,20}$/.test(id))throw Error('invalid_run');
  return {ok:true,run_id:id,receipt:receipt_(d.job_id,id)};
}
function result_(d){
  if(!/^\d{1,20}$/.test(String(d.run_id)))throw Error('invalid_run');
  verifyReceipt_(d.job_id,d.run_id,d.receipt);
  const rr=gh_('/actions/runs/'+d.run_id);if(rr.getResponseCode()!==200)throw Error('run_unavailable');
  const r=JSON.parse(rr.getContentText());
  if(r.display_title!=='Address batch '+d.job_id||!['main','address-gas-direct'].includes(r.head_branch)||r.event!=='workflow_dispatch'||String(r.path||'').split('@')[0]!=='.github/workflows/'+WF)throw Error('invalid_run');
  if(r.status!=='completed'){
    const jr=gh_('/actions/runs/'+d.run_id+'/jobs?per_page=100');
    const jobs=jr.getResponseCode()===200?JSON.parse(jr.getContentText()).jobs:[];
    const workers=jobs.filter(j=>j.name.startsWith('Query '));
    return {ok:true,pending:true,finished:workers.filter(j=>j.status==='completed').length};
  }
  const ar=gh_('/actions/runs/'+d.run_id+'/artifacts?per_page=100');if(ar.getResponseCode()!==200)throw Error('artifact_unavailable');
  const a=(JSON.parse(ar.getContentText()).artifacts||[]).find(x=>x.name==='encrypted-result-'+d.job_id&&!x.expired);
  if(!a)throw Error('result_unavailable');if(a.size_in_bytes>2000000)throw Error('result_too_large');
  const z=gh_('/actions/artifacts/'+a.id+'/zip');let blob;
  if(z.getResponseCode()===302){
    const h=z.getAllHeaders(),url=h.Location||h.location;if(typeof url!=='string'||!url.startsWith('https://'))throw Error('download_failed');
    const res=UrlFetchApp.fetch(url,{muteHttpExceptions:true});if(res.getResponseCode()!==200)throw Error('download_failed');blob=res.getBlob();
  }else if(z.getResponseCode()===200)blob=z.getBlob();else throw Error('download_failed');
  const f=Utilities.unzip(blob.setContentType('application/zip')).find(x=>x.getName()==='merged.json');if(!f)throw Error('result_missing');
  const e=JSON.parse(f.getDataAsString());if(typeof e.iv!=='string'||typeof e.data!=='string')throw Error('invalid_result');
  return {ok:true,result:e};
}
function doPost(e){
  try{
    const body=e&&e.postData&&e.postData.contents;if(typeof body!=='string'||body.length>70000)throw Error('invalid_request');
    const d=JSON.parse(body);if(!d||!UUID.test(d.job_id||''))throw Error('invalid_id');
    if(d.action==='challenge')return out_(workTicket_(d.job_id,d.hash));
    if(d.action==='submit')return out_(submit_(d));if(d.action==='result')return out_(result_(d));throw Error('invalid_action');
  }catch(e){const m=String(e.message||'');return out_({ok:false,error:/^(invalid_[a-z]+|not_configured|captcha_required|captcha_invalid|busy|rate_limit|dispatch_failed_\d+|run_unavailable|artifact_unavailable|result_unavailable|result_too_large|download_failed|result_missing)$/.test(m)?m:'request_failed'});}
}
