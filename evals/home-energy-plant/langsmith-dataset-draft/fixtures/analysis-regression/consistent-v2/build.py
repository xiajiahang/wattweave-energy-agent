import sys,json,gzip,hashlib,copy
from pathlib import Path
sys.path.insert(0,'/path/to/wattweave-plant-data-generator/src')
from sqlalchemy import create_engine
from wattweave_plant_data.compiler import compile_scenario
from wattweave_plant_data.contracts import ContractCatalog
from wattweave_plant_data.models import ScenarioDefinition
from wattweave_plant_data.storage import Base,SqlAlchemyFixtureRepository
p=Path('evals/home-energy-plant/langsmith-dataset-draft');out=p/'fixtures/analysis-regression/consistent-v2';out.mkdir(parents=True,exist_ok=True);db=Path('/tmp/wattweave-analysis-regression-consistent-v2-20261015.sqlite3');assert not db.exists()
raw=json.loads(gzip.decompress((p/'fixtures/D07/consistent-v1/scenario.json.gz').read_bytes()));g=raw['given'];raw['id']='eval-analysis-regression-consistent-v2';g['context']['plantId']='plant-eval-analysis-regression-v2'
point=g['history'][0]['points'][-1];v=point['values'];assert v['batteryDischargePower']>0 and v['pvPower']==0 and v['gridImportPower']==0
props=g['properties'];props['asOf']=point['timestamp'];props['propertyGroups']['STRATEGY_AND_PLAN']['effectiveDispatch']='DISCHARGE_TO_LOAD'
a=props['currentBehaviorAssessment'];a.update(observationTime=point['timestamp'],effectiveAction='DISCHARGE_TO_LOAD',expectedEssDirection='DISCHARGING',behaviorConsistency='CONSISTENT',energyContext={'householdDeficitKw':v['loadPower']-v['pvPower'],'pvSurplusKw':0,'eligibleLocalSupplyKw':v['batteryDischargePower'],'eligibleEssChargePowerKw':0},bindingReasons=[{'code':'LOAD_EXCEEDS_LOCAL_SUPPLY','subject':'ESS','category':'ENERGY_CONDITION','userMessage':'Battery supplies the household deficit.'}],decisiveConditions=['LOAD_EXCEEDS_LOCAL_SUPPLY'])
scenario=ScenarioDefinition.model_validate(raw);generator=Path('/path/to/wattweave-plant-data-generator');catalog=ContractCatalog.load(generator/'contracts/home-energy-plant');bundle=compile_scenario(scenario,catalog=catalog,templates_directory=generator/'scenarios/templates');engine=create_engine('sqlite:///'+str(db));Base.metadata.create_all(engine);repo=SqlAlchemyFixtureRepository(engine);repo.register_plant(g['context']['plantId'],'TEST');repo.apply(bundle,scenario,catalog);engine.dispose()
payload=json.dumps(raw,ensure_ascii=False,separators=(',',':')).encode()
with gzip.GzipFile(filename=str(out/'scenario.json.gz'),mode='wb',mtime=0) as f:f.write(payload)
env={'database_path':str(db),'plant_id':g['context']['plantId'],'clock':raw['clock']['anchor'],'scenario_path':str((out/'scenario.json.gz').resolve()),'scenario_sha256':hashlib.sha256(payload).hexdigest()};(out/'environment.json').write_text(json.dumps(env,ensure_ascii=False,indent=2)+'\n')
(out/'data-revision.json').write_text(json.dumps({'base_fixture':'D07/consistent-v1','base_preserved':True,'changes':'Align current strategy dispatch, expected direction and energy context to the already-correct last history point and snapshot.','prior_assessment':'NO_ACTION / IDLE, deficit 1.0 kW','corrected_assessment':{'effectiveAction':a['effectiveAction'],'direction':a['expectedEssDirection'],'householdDeficitKw':a['energyContext']['householdDeficitKw']},'historical_ledger_unchanged':True,'statistics_events_unchanged':True,'compiled':True,'platform_dataset_modified':False},ensure_ascii=False,indent=2)+'\n');print('COMPILED',out,flush=True)
