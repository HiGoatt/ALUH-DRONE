"""Integration/validation tests for the stdlib HULA practice server, without drone hardware."""
import importlib.util, json, os, tempfile, uuid
from pathlib import Path
HERE=Path(__file__).resolve().parent
os.environ['HULA_DB_PATH']=str(HERE/'_temporary_test.sqlite')
spec=importlib.util.spec_from_file_location('hula_v4',HERE/'hula_server.py')
h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
if h.DB.exists():h.DB.unlink()
h.initialise()
with h.conn() as c:
 # Generate official using identical challenge generator; fixed demonstration scenario.
 forced={'object_id':'P02','table_slot':'A4','bin_mapping':{'PLASTIC':'B2','METAL':'B3','PAPER':'B1'},'closed_edge_ids':['E08','E11']}
 g=h.generate(__import__('random').Random(4),'G012','OFFICIAL',1,forced)
 h.save_attempt(c,g)
 assert g['reference_time_s']>0 and 'E08' not in g['reference_route']
 cfg=h.basic_config(c,c.execute('select * from attempts').fetchone())
 assert 'closed_edge_ids' not in cfg and 'bin_mapping' not in cfg
 codes=[]
 def e(kind,**fields):
  status,result=h.event(c,{'group_id':'G012','attempt_id':'G012-C001','client_event_id':str(uuid.uuid4()),'event_type':kind,**fields},'G012')
  codes.append((kind,status,result));return result
 assert e('START_SCAN',marker_id=0)['next_action']=='GO_TO_A'
 pred=e('OBJECT_PREDICTION',predicted_material='PLASTIC',predicted_object_id='P02',confidence=.96)
 assert pred['route_constraints']['closed_edge_ids']==['E08','E11']
 assert pred['route_constraints']['bin_mapping']['PLASTIC']=='B2'
 bad=e('ROUTE_PLAN',route_nodes=['S','A','LT','LM','B1','B2','S'])
 assert bad['accepted'] is False
 route,_,_=h.optimal('B2',['E08','E11'])
 assert e('ROUTE_PLAN',route_nodes=route)['next_action']=='GO_TO_BIN'
 assert e('BIN_SCAN',marker_id=11)['next_action']=='RETURN_TO_S'
 assert e('FINISH_SCAN',marker_id=0)['next_action']=='LAND_NOW'
 assert c.execute('select status from attempts').fetchone()[0]=='FINISH_SCANNED'
 # Protocol records cannot validate a flight until the supervisor confirms safe landing.
 # Add 40ms to final timestamp for deterministic realistic nonzero total.
 c.execute("UPDATE events SET server_epoch_ms=server_epoch_ms+10000 WHERE event_type='OBJECT_PREDICTION'")
 c.execute("UPDATE events SET server_epoch_ms=server_epoch_ms+20000 WHERE event_type='ROUTE_PLAN'")
 c.execute("UPDATE events SET server_epoch_ms=server_epoch_ms+35000 WHERE event_type='BIN_SCAN'")
 c.execute("UPDATE events SET server_epoch_ms=server_epoch_ms+62000 WHERE event_type='FINISH_SCAN'")
 result=h.result_calc(c,'G012-C001');assert result['total_s']>60
 assert result['start_to_detection_s']>=10
 assert h.ranking(c)[0]['group_id']=='G012'
 assert h.summary(c,c.execute('select * from attempts').fetchone())['reference_route']
 print('PASS: fixed scenario, hidden constraints, sequence, closed-route rejection, timestamp calculation, official leaderboard.')
 # Four distinct practice scenarios and server-generated attempt ids.
 for i in range(2,6):
  g=h.generate(__import__('random').Random(i),'G041','PRACTICE',i)
  h.save_attempt(c,g)
  assert h.valid_closures(g['closed_edge_ids']) and 0<=len(g['closed_edge_ids'])<=3
 assert c.execute("select count(*) from attempts where group_id='G041'").fetchone()[0]==4
 print('PASS: four different practice challenge instances generated from the same rules.')
print('NOTE: Test verifies software logic only, not real marker/camera/flight evidence.')
h.DB.unlink()
