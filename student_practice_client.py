"""LOCAL SIMULATION demonstration, no real camera and no physical flight.
Shows exact message syntax for API v4.0 and calls a compiled C++17 route planner.
Usage: python student_practice_client.py --group G012 --token DEMO-G012
Prerequisite: python hula_server.py init; python hula_server.py serve
  g++ -std=c++17 -O2 route_planner.cpp -o route_planner
"""
import argparse, json, os, pathlib, subprocess, time, uuid, urllib.error, urllib.request
BASE=os.getenv('HULA_BASE_URL','http://127.0.0.1:8765')
HERE=pathlib.Path(__file__).resolve().parent

def request(method,path,token,body=None):
 headers={'X-Group-Token':token,'Content-Type':'application/json'}
 data=None if body is None else json.dumps(body).encode('utf-8')
 req=urllib.request.Request(BASE+path,data=data,headers=headers,method=method)
 try:
  with urllib.request.urlopen(req,timeout=10) as resp:return json.load(resp)
 except urllib.error.HTTPError as error:
  print('SERVER REJECTED',error.code,error.read().decode());raise

def send(group,attempt,token,kind,**fields):
 payload={'group_id':group,'attempt_id':attempt,'client_event_id':str(uuid.uuid4()),'event_type':kind,**fields}
 result=request('POST','/api/v1/events',token,payload)
 print('\nSENT',kind, json.dumps(payload,indent=2));print('RECEIVED',json.dumps(result,indent=2))
 if not result.get('accepted'):raise RuntimeError('NO GREEN LIGHT: do not move further')
 return result

def route_cpp(edges,destination,closed):
 csv=HERE/'practice_edges.csv'
 with csv.open('w',encoding='utf-8') as f:
  f.write('edge_id,from,to,distance_m\n')
  for e in edges:f.write(f"{e['edge_id']},{e['from']},{e['to']},{e['distance_m']}\n")
 exe=HERE/('route_planner.exe' if os.name=='nt' else 'route_planner')
 if not exe.is_file():raise RuntimeError(f'Compile route_planner.cpp first: expected {exe}')
 run=subprocess.run([str(exe),str(csv),destination,','.join(closed) if closed else 'NONE'],capture_output=True,text=True,check=True)
 return json.loads(run.stdout)['route_nodes']

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--group',default='G012');parser.add_argument('--token',default='DEMO-G012');parser.add_argument('--mode',default='PRACTICE',choices=['PRACTICE','OFFICIAL']);args=parser.parse_args()
 claimed=request('POST','/api/v1/attempts/claim',args.token,{'group_id':args.group,'mode':args.mode})
 aid=claimed['attempt_id'];print('CLAIMED',json.dumps(claimed,indent=2))
 cfg=request('GET',claimed['configuration_url'],args.token);print('CONFIG',json.dumps(cfg,indent=2))
 if args.mode!='PRACTICE':raise RuntimeError('Simulation client cannot submit OFFICIAL events: requires real camera/flight integration.')
 print('\nSIMULATED MARKER SCAN ONLY. NEVER use this script as evidence of physical flight.')
 start=send(args.group,aid,args.token,'START_SCAN',marker_id=cfg['station_markers']['S'])
 assert start['next_action']=='GO_TO_A' # green light; on a real system move only now
 # Practice-only training ground truth simulates what the camera would classify.
 truth=request('GET',f'/api/v1/practice/attempts/{aid}/scenario',args.token)
 print('TRAINING SCENARIO (practice only):',json.dumps(truth,indent=2))
 prediction=send(args.group,aid,args.token,'OBJECT_PREDICTION',predicted_material=truth['material'],predicted_object_id=truth['object_id'],confidence=0.91)
 assert prediction['next_action']=='PLAN_ROUTE'
 constraints=prediction['route_constraints'];dest=constraints['bin_mapping'][truth['material']]
 route=route_cpp(cfg['edges'],dest,constraints['closed_edge_ids'])
 permission=send(args.group,aid,args.token,'ROUTE_PLAN',route_nodes=route)
 assert permission['next_action']=='GO_TO_BIN'
 arrival=send(args.group,aid,args.token,'BIN_SCAN',marker_id=cfg['station_markers'][dest])
 assert arrival['next_action']=='RETURN_TO_S'
 finish=send(args.group,aid,args.token,'FINISH_SCAN',marker_id=cfg['station_markers']['S'])
 assert finish['next_action']=='LAND_NOW'
 # An actual safe landing must be verified by a supervisor using the admin endpoint.
 print('\nFINISH_SCAN accepted. In a physical flight: LAND NOW; supervisor confirms landing separately.')
 print('SUMMARY',json.dumps(request('GET',f'/api/v1/attempts/{aid}/summary',args.token),indent=2))
if __name__=='__main__':main()
