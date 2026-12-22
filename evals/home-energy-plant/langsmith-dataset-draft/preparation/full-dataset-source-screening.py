import json,gzip,gc
from pathlib import Path
from datetime import datetime
p=Path('evals/home-energy-plant/langsmith-dataset-draft');profiles=json.loads((p/'preparation/profiles.json').read_text());examples=[json.loads(x) for x in (p/'examples.jsonl').read_text().splitlines()];cases={}
for e in examples:
 case=e['metadata']['case_id']
 if case=='S01':continue
 env=json.loads(Path(e['inputs']['environment_ref']).read_text());cases.setdefault(env['fixture_profile'],[]).append(case)
results=[]
for name,env in profiles.items():
 path=Path(env['scenario_path']);assert path.is_relative_to(Path.cwd())
 raw=json.loads(gzip.decompress(path.read_bytes()));history=raw['given'].get('history',[]);counts={'power_balance':0,'idle_soc_jump':0,'soc_direction':0};samples=[];points=0
 for series in history:
  prev=None
  for point in series.get('points',[]):
   points+=1;v=point['values'];required=['pvPower','loadPower','batteryChargePower','batteryDischargePower','gridImportPower','gridExportPower']
   if all(k in v for k in required):
    balance=v['pvPower']+v['batteryDischargePower']+v['gridImportPower']-v['loadPower']-v['batteryChargePower']-v['gridExportPower']
    if abs(balance)>1e-6:
     counts['power_balance']+=1
     if len(samples)<3:samples.append({'issue':'power_balance','timestamp':point['timestamp'],'residual_kw':balance})
   if prev and 'batterySoc' in prev['values'] and 'batterySoc' in v:
    before=prev['values'];dt=(datetime.fromisoformat(point['timestamp'])-datetime.fromisoformat(prev['timestamp'])).total_seconds();delta=v['batterySoc']-before['batterySoc'];charge=before.get('batteryChargePower');discharge=before.get('batteryDischargePower')
    issue=None
    if dt==60 and charge is not None and discharge is not None:
     if abs(charge)<1e-8 and abs(discharge)<1e-8 and abs(delta)>.1:issue='idle_soc_jump'
     elif charge>1e-8 and discharge<1e-8 and delta<-.1:issue='soc_direction'
     elif discharge>1e-8 and charge<1e-8 and delta>.1:issue='soc_direction'
    if issue:
     counts[issue]+=1
     if len(samples)<3:samples.append({'issue':issue,'timestamp':point['timestamp'],'soc_delta_pp':delta,'prior_charge_kw':charge,'prior_discharge_kw':discharge})
   prev=point
 results.append({'profile':name,'cases':cases.get(name,[]),'minute_points_checked':points,'finding_counts':counts,'finding_samples':samples,'source_screen_status':'needs_resolution' if any(counts.values()) else 'no_issue_detected_by_limited_checks','scope':'Source screening only; not full case/scenario or MCP readiness verification.'});print('AUDITED',name,counts,flush=True);del raw,history;gc.collect()
out=p/'preparation/full-dataset-source-screening.json';out.write_text(json.dumps({'status':'source_screening_only','threshold':'Conservative 0.1 percentage-point SOC tolerance for adjacent minute points; no efficiency assumption on legacy profiles.','profiles':results,'S01':'separate independently compiled fixture; not screened by this ledger checker','policy':'Do not run full LLM regression before resolving flagged profiles and verifying case-specific preconditions and MCP results.'},ensure_ascii=False,indent=2)+'\n');print('AUDIT_SAVED',out,flush=True)
