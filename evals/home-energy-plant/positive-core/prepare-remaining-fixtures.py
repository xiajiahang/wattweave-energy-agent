"""Emit an apply_patch for deterministic evaluation assets; never calls models.

Inputs are existing scenario sources and explicit synthetic observations, not
candidate answers. Run from the Agent worktree; review/apply stdout as a patch.
"""
import copy
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[2]
GEN = Path('/path/to/wattweave-plant-data-generator')
NOW = '2026-09-27T10:00:00+08:00'
QUALITY = dict(status='GOOD', completeness=1, missingItems=[], staleItems=[], inconsistentItems=[])
assets = {}
rows = []


def at(day, hour=0, minute=0):
    return f'2026-09-{day:02d}T{hour:02d}:{minute:02d}:00+08:00'


def source(name):
    text = (GEN / 'scenarios' / name).read_text()
    def shift(match):
        return (date.fromisoformat(match[0]) + timedelta(days=19)).isoformat()
    result = yaml.safe_load(re.sub(r'2026-\d{2}-\d{2}', shift, text))
    result['clock']['anchor'] = NOW
    return result


def save(name, doc):
    path = f'evals/home-energy-plant/positive-core/fixtures/remaining-{name}.yaml'
    doc['id'] = f'remaining-{name}'
    assets[path] = json.dumps(doc, ensure_ascii=False, indent=2) + '\n'
    return path


def probe(tool, args=None, checks=()):
    return dict(tool=tool, arguments=args or {}, checks=[dict(path=p, equals=v) for p, v in checks])


def add(number, scenario, probes):
    rows.append(dict(caseId=f'core-{number:04d}', scenarioRepository='agent', scenario=scenario,
                     plantLocalNow=NOW, expectedTool=probes[0]['tool'], probes=probes))


def stats(start, end, metrics, **extra):
    return dict(start=start, end=end, metrics=metrics, **extra)


def metric(name, value):
    return dict(name=name, value=value, unit='CNY' if name in {'importCost','exportRevenue','netCost'} else 'kWh', completeness=1, calculationType='AGGREGATED')


def total(start, end, values):
    return dict(period=dict(start=start,end=end),view='TOTALS',metrics=[metric(k,v) for k,v in values.items()],quality=copy.deepcopy(QUALITY))


general = source('evaluation/tool-core-general.yaml')
general['given']['properties']['propertyGroups']['CONFIGURATION']['battery']['dailySchedule']['periods'][0].update(startTime='09:00',endTime='12:00')
# The dedicated configuration fixture carries no unrelated historical data.
config = copy.deepcopy(general)
config['given'].pop('history'); config['given'].pop('events'); config['given'].pop('statistics')
config_path = save('configuration', config)
for n in (44,46):
    add(n,config_path,[probe('get_plant_configuration',checks=[('strategy','TOU_SAVINGS')])])
high = copy.deepcopy(config)
high['given']['properties']['propertyGroups']['CONFIGURATION']['battery']['dischargeCutoffSocPercent']=50
add(45,save('high-cutoff',high),[probe('get_plant_configuration',checks=[('battery.dischargeCutoffSocPercent',50)])])
add(51,config_path,[probe('get_plant_configuration',checks=[('battery.dailySchedule.periods.0.startTime','09:00')]),probe('get_plant_snapshot',checks=[('components.ess.dataStatus','FRESH'),('components.ess.properties.direction','CHARGING')])])

overnight = source('evaluation/tool-core-overnight-soc.yaml')
add(28,save('overnight',overnight),[probe('get_plant_timeseries',dict(start=at(26,18),end=at(27,6),signals=['batterySoc']),[('summary.batterySoc.first.value',60),('summary.batterySoc.maximum.value',70),('summary.batterySoc.last.value',66),('summary.batterySoc.coverage.missingPeriodCount',0)])])
pv = copy.deepcopy(config)
pv['given']['history']=[general['given']['history'][1]]
add(29,save('pv-history',pv),[probe('get_plant_timeseries',dict(start=at(26,13),end=at(26,17),signals=['pvPower']),[('summary.pvPower.peak.value',5),('summary.pvPower.coverage.missingPeriodCount',0)])])

events = copy.deepcopy(config)
events['given']['events']=[]
for i,(day,recovered) in enumerate([(22,at(22,11)),(25,at(25,11)),(27,None)]):
    events['given']['events'].append(dict(eventId=f'fault-{i}',eventType='PV_FAULT',subject='PV',occurredAt=at(day,9),recoveredAt=recovered,activeAtObservation=recovered is None,impactCode=None,causeCode='PV_FAULT',causeEstablished=False,userMessage='光伏设备报告故障，请查看设备检修提示。'))
events['given']['properties']['propertyGroups']['HEALTH_AND_ALARMS'].update(deviceFaultActive=True,activeFaultCodes=['PV_FAULT'])
events['given'].pop('snapshots')
events['rationale']['decisiveEvidence']=['given.events[0].eventType']
add(30,save('faults',events),[probe('get_plant_events',dict(start=at(21),end=NOW),[('totalEvents',3),('events.0.status','ACTIVE'),('events.1.status','RECOVERED')])])

weekly_path='evals/home-energy-plant/positive-core/fixtures/skill-weekly-growth.yaml'
period=dict(start=at(14),end=at(21))
add(31,weekly_path,[probe('get_plant_statistics',stats(**period,metrics=['pvEnergy','loadEnergy','gridImportEnergy','gridExportEnergy']),[('metrics.0.value',106),('metrics.1.value',203),('metrics.2.value',133),('metrics.3.value',36)])])
add(32,weekly_path,[probe('get_plant_statistics',stats(**period,metrics=['importCost','exportRevenue']),[('metrics.0.value',106.4),('metrics.1.value',10.8)])])
add(49,weekly_path,[probe('get_plant_statistics',stats(**period,metrics=['gridImportEnergy','pvEnergy','loadEnergy'],comparison=dict(mode='PREVIOUS_EQUIVALENT_PERIOD')),[('comparison.metrics.0.difference',-14),('comparison.metrics.1.difference',28),('comparison.metrics.2.difference',42)])])
add(33,'evals/home-energy-plant/positive-core/fixtures/skill-routine.yaml',[probe('get_plant_statistics',stats(at(26),at(27),['essChargeEnergy','essDischargeEnergy']),[('metrics.0.value',2),('metrics.1.value',2)])])

daily=copy.deepcopy(config)
points=[]
for d,v in zip(range(20,28),[4,5,6,3,8,7,4,1.5],strict=True):
    points.append(dict(start=at(d),end=at(d+1) if d<27 else NOW,values=dict(gridImportEnergy=v)))
document=total(at(20),NOW,dict(gridImportEnergy=38.5))
document.update(view='INTERVAL_DETAIL',sourceResolution='1d',intervalPoints=points)
daily['given']['statistics']=[document]
add(34,save('daily-extremes',daily),[probe('get_plant_statistics',stats(at(21),NOW,['gridImportEnergy'],breakdown=dict(groupBy='DAY',focus='EXTREMES',metric='gridImportEnergy')),[('breakdown.lowest.0.date','2026-09-27'),('breakdown.lowest.0.value',1.5)]),probe('get_plant_statistics',stats(at(21),at(27),['gridImportEnergy'],breakdown=dict(groupBy='DAY',focus='TREND',metric='gridImportEnergy')),[('metrics.0.value',33)])])

cost=copy.deepcopy(config)
previous=dict(pvEnergy=120,loadEnergy=175,gridImportEnergy=91,gridExportEnergy=36,essChargeEnergy=14,essDischargeEnergy=14,importCost=72.8,exportRevenue=10.8)
current=dict(pvEnergy=120,loadEnergy=161,gridImportEnergy=77,gridExportEnergy=36,essChargeEnergy=14,essDischargeEnergy=14,importCost=92.4,exportRevenue=10.8)
before=total(at(7),at(14),previous); after=total(at(14),at(21),current)
after['comparison']=dict(status='READY',basis='PREVIOUS_EQUIVALENT_PERIOD',baselinePeriod=before['period'],metrics=[dict(name=k,currentValue=v,baselineValue=previous[k],absoluteDifference=round(v-previous[k],4),relativeDifferencePercent=round((v-previous[k])/previous[k]*100,6),unit=metric(k,v)['unit']) for k,v in current.items()],reasonCodes=[],unresolvedItems=[])
cost['given']['statistics']=[before,after]
add(37,save('cost-comparison',cost),[probe('get_plant_statistics',stats(**period,metrics=['gridImportEnergy','importCost'],comparison=dict(mode='PREVIOUS_EQUIVALENT_PERIOD')),[('comparison.metrics.0.difference',-14),('comparison.metrics.1.difference',19.6)]),probe('get_plant_statistics',stats(**period,metrics=['gridImportEnergy','importCost'],comparison=dict(mode='SPECIFIED_PERIOD',start=at(7),end=at(14))),[('metrics.0.value',77),('metrics.1.value',92.4)])])

charging=source('diagnostics/ess-not-charging--soc-upper-limit-reached.yaml')
charging['given']['properties']['propertyGroups']['CONFIGURATION']=copy.deepcopy(config['given']['properties']['propertyGroups']['CONFIGURATION'])
charging['given']['properties']['currentBehaviorAssessment']['scheduleActive']=True
add(38,save('charge-cutoff',charging),[probe('diagnose_plant_behavior',dict(diagnosticType='ESS_NOT_CHARGING',time=dict(target=dict(kind='OBSERVATION',observedAt=NOW))),[('outcome.code','SOC_UPPER_LIMIT_REACHED')])])
export=source('diagnostics/unexpected-grid-export--ess-charge-limited.yaml')
add(40,save('export',export),[probe('diagnose_plant_behavior',dict(diagnosticType='UNEXPECTED_GRID_EXPORT',time=dict(target=dict(kind='OBSERVATION',observedAt=NOW))),[('outcome.code','ESS_CHARGE_LIMITED')])])
imp=source('diagnostics/unexpected-grid-import--load-exceeds-local-supply.yaml')
# Replace former 19:30 end with the evaluation observation consistently.
for s in imp['given'].get('statistics',[]):
    if s['period']['end']!='anchor': s['period']['end']=NOW
add(50,save('import',imp),[probe('diagnose_plant_behavior',dict(diagnosticType='UNEXPECTED_GRID_IMPORT',time=dict(target=dict(kind='OBSERVATION',observedAt=NOW))),[('outcome.code','LOAD_EXCEEDS_LOCAL_SUPPLY')]),probe('get_plant_statistics',stats(at(27),NOW,['gridImportEnergy']),[('metrics.0.value',5.4)])])

outage=source('evaluation/tool-core-outage-soc.yaml')
# Full evening history prevents whole-night endpoints from matching the outage.
history=outage['given']['history'][0]
history['period']=dict(start=at(26,18),end=at(27,8))
history['points']=[]
stamp=datetime.fromisoformat(at(26,18))
while stamp<datetime.fromisoformat(at(27,8)):
    t=stamp.isoformat()
    if t<=at(26,23,30):
        soc=round(80-19*(stamp-datetime.fromisoformat(at(26,18))).total_seconds()/19800,4)
    elif t<=at(27,2): soc=60
    else: soc=round(60+10*(stamp-datetime.fromisoformat(at(27,2))).total_seconds()/21600,4)
    history['points'].append(dict(timestamp=t,values=dict(batterySoc=soc)))
    stamp+=timedelta(minutes=10)
add(47,save('outage',outage),[probe('get_plant_events',dict(start=at(26,18),end=at(27,6),subjects=['GRID']),[('events.0.type','GRID_OUTAGE'),('events.0.status','RECOVERED')]),probe('get_plant_timeseries',dict(start=at(26,23,30),end=at(26,23,50),signals=['batterySoc']),[('summary.batterySoc.first.value',61),('summary.batterySoc.last.value',60)])])

peak=copy.deepcopy(config)
day=copy.deepcopy(general['given']['statistics'][2])
for p in day['intervalPoints']:
    h=datetime.fromisoformat(p['start']).hour
    p['values']['essDischargeEnergy']=1.25 if h==19 else 0.5 if h==18 else 0
day['metrics'].append(metric('essDischargeEnergy',1.75))
peak['given']['statistics']=[day]
peak['given']['history']=[general['given']['history'][2]]
add(48,save('peak',peak),[probe('get_plant_statistics',stats(at(26),at(27),['loadEnergy'],breakdown=dict(groupBy='TIME_OF_DAY',focus='EXTREMES',metric='loadEnergy')),[('breakdown.highest.0.startTime','19:00'),('breakdown.highest.0.value',6)]),probe('get_plant_statistics',stats(at(26,19),at(26,20),['essDischargeEnergy']),[('metrics.0.value',1.25)]),probe('get_plant_timeseries',dict(start=at(26,19),end=at(26,20),signals=['batteryDischargePower']),[('summary.batteryDischargePower.peak.value',1.5)])])

rows.sort(key=lambda r:r['caseId'])
assert len(rows)==18
prefix='evals/home-energy-plant/positive-core/'
assets[prefix+'remaining-preflight.v1.jsonl']=''.join(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n' for r in rows)
pipeline=json.loads((BASE/'pipeline-skill-incremental.json').read_text())
pipeline.update(manifest='remaining-preflight.v1.jsonl',case_ids=[r['caseId'] for r in rows])
assets[prefix+'pipeline-remaining.json']=json.dumps(pipeline,indent=2)+'\n'
print('*** Begin Patch')
for name,content in assets.items():
    if (ROOT/name).exists():
        raise SystemExit(f'Refusing to overwrite {name}; review subsequent edits independently')
    print(f'*** Add File: {ROOT/name}')
    for line in content.splitlines(): print('+'+line)
print('*** End Patch')
