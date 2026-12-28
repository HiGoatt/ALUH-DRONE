"""HULA competition protocol v4.0: local PRACTICE server and OFFICIAL-compatible protocol.
Python 3.11+ standard library. This is NOT a physical flight controller or a hardened public server.
Start: python hula_server.py init && python hula_server.py serve
"""
import hashlib, heapq, json, os, random, secrets, sqlite3, sys, time, uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('HULA_DB_PATH',str(ROOT/'hula_practice.sqlite')))
PORT=int(os.environ.get('HULA_PORT','8765'))
HOST=os.environ.get('HULA_HOST','127.0.0.1')
ADMIN_TOKEN=os.environ.get('HULA_ADMIN_TOKEN','LOCAL-DEMO-ADMIN')
V_REF=.50; T_FIXED=8.; T_DETECT=10.
# metres; illustrative arena only
NODES={'S':(.50,2.35),'A':(2.35,2.35),'LT':(2.35,1.0),'LM':(4.2,1.0),'C':(4.2,2.35),'LB':(2.35,3.7),'RB':(4.2,3.7),'B1':(6.3,1.0),'B2':(6.3,2.35),'B3':(6.3,3.7)}
PAIRS=[('E01','S','A'),('E02','A','LT'),('E03','LT','LM'),('E04','LM','B1'),('E05','LM','C'),('E06','A','C'),('E07','C','B2'),('E08','B1','B2'),('E09','B2','B3'),('E10','A','LB'),('E11','LB','RB'),('E12','RB','B3'),('E13','C','RB')]
EDGES={e:(a,b,round(((NODES[a][0]-NODES[b][0])**2+(NODES[a][1]-NODES[b][1])**2)**.5,4)) for e,a,b in PAIRS}
MARKERS={'S':0,'B1':10,'B2':11,'B3':12}; DICTIONARY='DICT_4X4_50'
OBJECTS=[('P01','PLASTIC','Clear round plastic jar','cylinder'),('P02','PLASTIC','Plastic rectangular lunch container','box'),('P03','PLASTIC','Black plastic food tray','tray'),('M01','METAL','Stainless-steel cylindrical canister','cylinder'),('M02','METAL','Stainless-steel rectangular lunchbox','box'),('M03','METAL','Aluminium foil food tray','tray'),('R01','PAPER','Kraft-paper cylindrical tub','cylinder'),('R02','PAPER','Kraft-paper lunch box','box'),('R03','PAPER','Kraft-paper food tray','tray')]
SCHEMA='''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS groups(group_id TEXT PRIMARY KEY, display_name TEXT NOT NULL, member_count INTEGER NOT NULL, token_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS objects(object_id TEXT PRIMARY KEY, material TEXT NOT NULL, object_name TEXT NOT NULL, shape_family TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS stations(station_id TEXT PRIMARY KEY, marker_id INTEGER NOT NULL UNIQUE, marker_dictionary TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS nodes(node_id TEXT PRIMARY KEY, x_m REAL NOT NULL,y_m REAL NOT NULL);
CREATE TABLE IF NOT EXISTS edges(edge_id TEXT PRIMARY KEY,from_node TEXT NOT NULL,to_node TEXT NOT NULL,length_m REAL NOT NULL);
CREATE TABLE IF NOT EXISTS attempts(attempt_id TEXT PRIMARY KEY,group_id TEXT NOT NULL REFERENCES groups(group_id),attempt_no INTEGER NOT NULL,mode TEXT NOT NULL,object_id TEXT NOT NULL REFERENCES objects(object_id),table_slot TEXT NOT NULL,bin_map_json TEXT NOT NULL,closed_edges_json TEXT NOT NULL,reference_route_json TEXT NOT NULL,reference_length_m REAL NOT NULL,reference_time_s REAL NOT NULL,model_version TEXT NOT NULL,status TEXT NOT NULL,created_utc TEXT NOT NULL,UNIQUE(group_id,mode,attempt_no));
CREATE TABLE IF NOT EXISTS events(event_id TEXT PRIMARY KEY,client_event_id TEXT NOT NULL,attempt_id TEXT NOT NULL REFERENCES attempts(attempt_id),event_type TEXT NOT NULL,server_received_at TEXT NOT NULL,server_epoch_ms INTEGER NOT NULL,marker_id INTEGER,predicted_material TEXT,predicted_object_id TEXT,confidence REAL,route_nodes_json TEXT,photo_sha256 TEXT,accepted INTEGER NOT NULL,reason TEXT NOT NULL,raw_json TEXT NOT NULL,UNIQUE(attempt_id,client_event_id));
CREATE TABLE IF NOT EXISTS results(attempt_id TEXT PRIMARY KEY REFERENCES attempts(attempt_id),start_to_detection_s REAL,detect_to_bin_s REAL,bin_to_finish_s REAL,total_s REAL,reference_s REAL,performance_index REAL,passed INTEGER,confirmed_at TEXT);
CREATE INDEX IF NOT EXISTS idx_events_attempt ON events(attempt_id,server_epoch_ms);
'''

def conn():
 c=sqlite3.connect(DB,timeout=5);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA busy_timeout=5000');return c
def utc():return datetime.now(timezone.utc).isoformat(timespec='milliseconds')
def hashed(s):return hashlib.sha256(s.encode('utf-8')).hexdigest()
def get_marks(c):return {r['station_id']:r['marker_id'] for r in c.execute('SELECT station_id,marker_id FROM stations')}
def dijkstra(start,end,closed):
 network={k:[] for k in NODES}
 for eid,(a,b,w) in EDGES.items():
  if eid in closed:continue
  network[a].append((b,w));network[b].append((a,w))
 pq=[(0.,start,[start])];visited=set()
 while pq:
  cost,v,path=heapq.heappop(pq)
  if v in visited:continue
  visited.add(v)
  if v==end:return path,round(cost,4)
  for other,d in network[v]:
   if other not in visited:heapq.heappush(pq,(cost+d,other,path+[other]))
 raise ValueError('Destination unreachable')
def optimal(dest,closed):
 legs=[dijkstra('S','A',closed),dijkstra('A',dest,closed),dijkstra(dest,'S',closed)]
 nodes=legs[0][0]+legs[1][0][1:]+legs[2][0][1:];length=round(sum(d for _,d in legs),4)
 return nodes,length,round(T_FIXED+T_DETECT+length/V_REF,3)
def valid_closures(closed):
 if not isinstance(closed,list) or len(closed)>3 or len(set(closed))!=len(closed) or any(e not in EDGES or e=='E01' for e in closed):return False
 try:
  for destination in ['B1','B2','B3']:optimal(destination,closed)
 except ValueError:return False
 return True
def generate(rng,group,mode,attempt_no,forced=None):
 forced=forced or {};obj=forced.get('object_id') or rng.choice(OBJECTS)[0]
 if obj not in {o[0] for o in OBJECTS}:raise ValueError('Invalid object_id')
 material=next(o[1] for o in OBJECTS if o[0]==obj)
 slot=forced.get('table_slot') or f'A{rng.randint(1,6)}'
 if slot not in [f'A{k}' for k in range(1,7)]:raise ValueError('Invalid table_slot')
 bins=forced.get('bin_mapping')
 if bins is None:
  seq=rng.sample(['B1','B2','B3'],3);bins=dict(zip(['PLASTIC','METAL','PAPER'],seq))
 if set(bins)!={'PLASTIC','METAL','PAPER'} or set(bins.values())!={'B1','B2','B3'}:raise ValueError('Invalid bin_mapping')
 closed=forced.get('closed_edge_ids')
 if closed is None:
  candidates=[e for e in EDGES if e!='E01']
  for _ in range(1000):
   proposed=rng.sample(candidates,rng.randint(0,3))
   if valid_closures(proposed):closed=proposed;break
  if closed is None:raise ValueError('No valid closure configuration')
 if not valid_closures(closed):raise ValueError('Invalid/unreachable closed_edge_ids')
 path,distance,seconds=optimal(bins[material],closed)
 return {'attempt_id':f'{group}-{"P" if mode=="PRACTICE" else "C"}{attempt_no:03d}','group_id':group,'attempt_no':attempt_no,'mode':mode,'object_id':obj,'table_slot':slot,'bin_mapping':bins,'closed_edge_ids':closed,'reference_route':path,'reference_length_m':distance,'reference_time_s':seconds}
def initialise():
 DB.parent.mkdir(parents=True,exist_ok=True)
 with conn() as c:
  c.executescript(SCHEMA)
  c.executemany('INSERT OR IGNORE INTO groups VALUES(?,?,?,?)',[(f'G{i:03d}',f'Group {i:02d}',5 if i<=40 else 6,hashed(f'DEMO-G{i:03d}')) for i in range(1,42)])
  c.executemany('INSERT OR IGNORE INTO objects VALUES(?,?,?,?)',OBJECTS)
  c.executemany('INSERT OR IGNORE INTO stations VALUES(?,?,?)',[(s,n,DICTIONARY) for s,n in MARKERS.items()])
  c.executemany('INSERT OR IGNORE INTO nodes VALUES(?,?,?)',[(n,*xy) for n,xy in NODES.items()])
  c.executemany('INSERT OR IGNORE INTO edges VALUES(?,?,?,?)',[(e,*val) for e,val in EDGES.items()])
 print('Initialised SQLite:',DB)
def save_attempt(c,g):
 c.execute('''INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',(
  g['attempt_id'],g['group_id'],g['attempt_no'],g['mode'],g['object_id'],g['table_slot'],json.dumps(g['bin_mapping']),json.dumps(g['closed_edge_ids']),json.dumps(g['reference_route']),g['reference_length_m'],g['reference_time_s'],'distance-v1','ARMED',utc()))
def authorized(c,group,token):
 row=c.execute('SELECT token_hash FROM groups WHERE group_id=?',(group,)).fetchone()
 return bool(row and token and secrets.compare_digest(row['token_hash'],hashed(token)))
def claim(c,group,mode):
 if mode not in ('PRACTICE','OFFICIAL'):return 400,{'error':'mode must be PRACTICE or OFFICIAL'}
 if mode=='OFFICIAL':
  a=c.execute("SELECT * FROM attempts WHERE group_id=? AND mode='OFFICIAL' AND status IN ('ARMED','RUNNING','DETECTED','ROUTE_APPROVED','DESTINATION_OK','FINISH_SCANNED') ORDER BY attempt_no DESC LIMIT 1",(group,)).fetchone()
  if not a:return 409,{'error':'No official attempt armed for this group. Ask the flight supervisor.'}
 else:
  a=c.execute("SELECT * FROM attempts WHERE group_id=? AND mode='PRACTICE' AND status IN ('ARMED','RUNNING','DETECTED','ROUTE_APPROVED','DESTINATION_OK','FINISH_SCANNED') ORDER BY attempt_no DESC LIMIT 1",(group,)).fetchone()
  if a is None:
   no=c.execute('SELECT COALESCE(MAX(attempt_no),0)+1 FROM attempts WHERE group_id=? AND mode=?',(group,mode)).fetchone()[0]
   g=generate(random.SystemRandom(),group,mode,no);save_attempt(c,g)
   a=c.execute('SELECT * FROM attempts WHERE attempt_id=?',(g['attempt_id'],)).fetchone()
 return 200,{'group_id':group,'attempt_id':a['attempt_id'],'attempt_no':a['attempt_no'],'mode':a['mode'],'state':a['status'],'next_action':'LOAD_CONFIG','configuration_url':f'/api/v1/attempts/{a["attempt_id"]}/config'}
def basic_config(c,a):
 return {'protocol_version':'4.0','group_id':a['group_id'],'attempt_id':a['attempt_id'],'attempt_no':a['attempt_no'],'mode':a['mode'],'state':a['status'],
  'marker_type':'ARUCO','marker_dictionary':DICTIONARY,'station_markers':get_marks(c),
  'map_version':'MAP-V1','waypoints':{k:{'x_m':v[0],'y_m':v[1]} for k,v in NODES.items()},
  'edges':[{'edge_id':e,'from':a1,'to':b1,'distance_m':d} for e,(a1,b1,d) in EDGES.items()],
  'flight_settings':{'target_hover_height_m':0.8,'safe_test_height_min_m':0.6,'safe_test_height_max_m':1.0,'note':'ILLUSTRATIVE until supervised lab verification'},
  'event_endpoint':'/api/v1/events','note':'No hidden object, table slot, bin mapping or closed edges are released at this stage.'}
def event_first(c,aid,event):return c.execute('SELECT * FROM events WHERE attempt_id=? AND event_type=? AND accepted=1 ORDER BY server_epoch_ms LIMIT 1',(aid,event)).fetchone()
def path_valid(nodes,closed,target):
 if not isinstance(nodes,list) or len(nodes)<4 or nodes[0]!='S' or nodes[-1]!='S':return False,'route_nodes must start and finish at S'
 if nodes.count('A')<1 or target not in nodes:return False,'route must include A and predicted destination'
 if nodes.index('A')>nodes.index(target):return False,'Route must visit A before destination'
 for a,b in zip(nodes,nodes[1:]):
  if not any(e not in closed and set((x,y))==set((a,b)) for e,(x,y,w) in EDGES.items()):return False,f'Edge {a}-{b} is invalid or closed'
 return True,'Valid permitted route'
def event(c,p,group):
 aid=p.get('attempt_id');eid_client=p.get('client_event_id');kind=p.get('event_type')
 if p.get('group_id')!=group or not isinstance(aid,str) or not isinstance(eid_client,str) or not isinstance(kind,str):return 400,{'accepted':False,'error':'Required keys: group_id, attempt_id, client_event_id, event_type'}
 try:uuid.UUID(eid_client)
 except ValueError:return 400,{'accepted':False,'error':'client_event_id must be UUID string'}
 a=c.execute('SELECT * FROM attempts WHERE attempt_id=? AND group_id=?',(aid,group)).fetchone()
 if a is None:return 404,{'accepted':False,'error':'Attempt not found for group'}
 old=c.execute('SELECT event_id,accepted,reason,raw_json FROM events WHERE attempt_id=? AND client_event_id=?',(aid,eid_client)).fetchone()
 if old:
  # Reply is saved on the event; do not apply or timestamp a duplicate request twice.
  saved=json.loads(old['raw_json']);return (200 if old['accepted'] else 409),dict(saved,duplicate=True)
 state=a['status'];marks=get_marks(c);mark=p.get('marker_id');pred=p.get('predicted_material');obj=p.get('predicted_object_id');conf=p.get('confidence');route=p.get('route_nodes');next_action='STOP_AND_WAIT';extra={};pass_event=False;reason='Not allowed in the current state'
 if state in ('FAILED','VALID','ABANDONED'):
  reason='Attempt is already finalised'
 elif kind=='START_SCAN':
  if state=='ARMED' and mark==marks['S']:
   pass_event=True;reason='S marker confirmed; permission to move to A';next_action='GO_TO_A';c.execute("UPDATE attempts SET status='RUNNING' WHERE attempt_id=?",(aid,))
  else:reason='START_SCAN requires ARMED state and configured S marker'
 elif kind=='OBJECT_PREDICTION':
  if state=='RUNNING' and pred in ('PLASTIC','METAL','PAPER') and isinstance(conf,(int,float)) and 0<=conf<=1 and (obj is None or obj in {x[0] for x in OBJECTS}):
   pass_event=True;reason='Prediction recorded without revealing whether it is correct';next_action='PLAN_ROUTE';c.execute("UPDATE attempts SET status='DETECTED' WHERE attempt_id=?",(aid,))
   extra={'route_constraints':{'bin_mapping':json.loads(a['bin_map_json']),'closed_edge_ids':json.loads(a['closed_edges_json']),'closed_edges_are_bidirectional':True,'map_version':'MAP-V1'},'prediction_is_correct':None}
  else:reason='OBJECT_PREDICTION requires RUNNING state, material and confidence between 0 and 1'
 elif kind=='ROUTE_PLAN':
  dest=json.loads(a['bin_map_json']).get(event_first(c,aid,'OBJECT_PREDICTION')['predicted_material']) if event_first(c,aid,'OBJECT_PREDICTION') else None
  okay,msg=path_valid(route,json.loads(a['closed_edges_json']),dest) if dest else (False,'No previous prediction')
  if state=='DETECTED' and okay:
   pass_event=True;reason='Route accepted; permission to move to predicted bin';next_action='GO_TO_BIN';c.execute("UPDATE attempts SET status='ROUTE_APPROVED' WHERE attempt_id=?",(aid,))
   extra={'approved_target_from_prediction':dest}
  else:reason=msg if state=='DETECTED' else 'ROUTE_PLAN requires DETECTED state'
 elif kind=='BIN_SCAN':
  if state=='ROUTE_APPROVED' and mark in (marks['B1'],marks['B2'],marks['B3']):
   actual=next(x[1] for x in OBJECTS if x[0]==a['object_id']);target=json.loads(a['bin_map_json'])[actual]
   obs=next(k for k,v in marks.items() if v==mark)
   predicted=event_first(c,aid,'OBJECT_PREDICTION')['predicted_material']
   if obs==target and predicted==actual:
    pass_event=True;reason='Correct material and station confirmed';next_action='RETURN_TO_S';c.execute("UPDATE attempts SET status='DESTINATION_OK' WHERE attempt_id=?",(aid,))
   else:
    pass_event=False;reason='Wrong material prediction or wrong destination: attempt FAILED';next_action='STOP_AND_LAND_SAFELY';c.execute("UPDATE attempts SET status='FAILED' WHERE attempt_id=?",(aid,))
  else:reason='BIN_SCAN requires ROUTE_APPROVED state and a destination marker'
 elif kind=='FINISH_SCAN':
  if state=='DESTINATION_OK' and mark==marks['S']:
   pass_event=True;reason='S marker confirmed; timer stopped; safe landing still required';next_action='LAND_NOW';c.execute("UPDATE attempts SET status='FINISH_SCANNED' WHERE attempt_id=?",(aid,))
  else:reason='FINISH_SCAN requires successful BIN_SCAN and S marker'
 else:reason='Unknown event_type'
 server_time=utc();tms=time.time_ns()//1_000_000
 response={'accepted':pass_event,'group_id':group,'attempt_id':aid,'event_type':kind,'server_received_at':server_time,'state':({'START_SCAN':'RUNNING','OBJECT_PREDICTION':'DETECTED','ROUTE_PLAN':'ROUTE_APPROVED','BIN_SCAN':'DESTINATION_OK','FINISH_SCAN':'FINISH_SCANNED'}.get(kind) if pass_event else 'FAILED' if kind=='BIN_SCAN' and state=='ROUTE_APPROVED' else state),'next_action':next_action,'message':reason}
 response.update(extra)
 c.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(
  str(uuid.uuid4()),eid_client,aid,kind,server_time,tms,mark,pred,obj,conf,json.dumps(route) if route is not None else None,p.get('photo_sha256'),int(pass_event),reason,json.dumps(response)))
 return (200 if pass_event else 409),response

def result_calc(c,aid):
 typ=['START_SCAN','OBJECT_PREDICTION','BIN_SCAN','FINISH_SCAN'];hits=[event_first(c,aid,t) for t in typ]
 if any(x is None for x in hits):raise ValueError('Missing verified checkpoints')
 ms=[h['server_epoch_ms'] for h in hits]
 if ms!=sorted(ms):raise ValueError('Events not in chronological order')
 a=c.execute('SELECT reference_time_s FROM attempts WHERE attempt_id=?',(aid,)).fetchone()
 legs=[round((ms[i+1]-ms[i])/1000.,3) for i in range(3)]
 total=round((ms[-1]-ms[0])/1000.,3)
 if total<=0:raise ValueError('Mission too short / invalid timestamps')
 pi=round(100*a['reference_time_s']/total,3)
 c.execute('INSERT OR REPLACE INTO results VALUES(?,?,?,?,?,?,?,?,?)',(aid,*legs,total,a['reference_time_s'],pi,1,utc()))
 c.execute("UPDATE attempts SET status='VALID' WHERE attempt_id=?",(aid,))
 return {'attempt_id':aid,'state':'VALID','start_to_detection_s':legs[0],'detection_to_bin_s':legs[1],'bin_to_finish_s':legs[2],'total_s':total,'reference_s':a['reference_time_s'],'performance_index':pi}
def summary(c,a):
 rec=c.execute('SELECT * FROM results WHERE attempt_id=?',(a['attempt_id'],)).fetchone()
 es=c.execute('SELECT event_type,accepted,server_received_at,reason,route_nodes_json FROM events WHERE attempt_id=? ORDER BY server_epoch_ms',(a['attempt_id'],)).fetchall()
 chosen=next((json.loads(e['route_nodes_json']) for e in es if e['event_type']=='ROUTE_PLAN' and e['accepted'] and e['route_nodes_json']),None)
 out={'attempt_id':a['attempt_id'],'mode':a['mode'],'state':a['status'],'events':[{'event_type':e['event_type'],'accepted':bool(e['accepted']),'server_received_at':e['server_received_at'],'message':e['reason']} for e in es],'student_planned_route':chosen}
 if a['status'] in ('VALID','FAILED','ABANDONED'):
  out['reference_route']=json.loads(a['reference_route_json']);out['reference_length_m']=a['reference_length_m'];out['reference_time_s']=a['reference_time_s']
 if rec:out['result']={k:rec[k] for k in ('start_to_detection_s','detect_to_bin_s','bin_to_finish_s','total_s','reference_s','performance_index','passed')}
 return out
def ranking(c):
 rs=c.execute('''SELECT g.group_id,COUNT(r.attempt_id) n,ROUND(AVG(r.performance_index),2) pi FROM groups g LEFT JOIN attempts a ON a.group_id=g.group_id AND a.mode='OFFICIAL' LEFT JOIN results r ON r.attempt_id=a.attempt_id AND r.passed=1 GROUP BY g.group_id''').fetchall()
 li=[{'group_id':r['group_id'],'valid_attempts':r['n'],'average_index':r['pi']} for r in rs]
 li.sort(key=lambda x:(-x['valid_attempts'],-(x['average_index'] or -1),x['group_id']))
 for i,r in enumerate(li):r['rank']=i+1;r['prize_top5']=i<5 and r['valid_attempts']>0
 return li
DASH='''<!doctype html><html><head><meta charset="utf-8"><title>HULA Live Competition</title><style>body{font-family:Arial,sans-serif;background:#f2f5f8;color:#1e3549;margin:25px}h1{margin-bottom:5px}main{display:grid;grid-template-columns:1fr 1fr;gap:16px}.card{background:#fff;border-radius:12px;padding:18px;border:1px solid #d8e1e9}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #e5e9ee;text-align:left;padding:8px}.prize{background:#e5f6e9}small{color:#64748b}.stage{display:flex;justify-content:space-between;border-bottom:1px solid #eee;padding:10px 0}svg{max-width:100%;border:1px solid #e5ebf1;border-radius:8px;background:#fafafa}@media(max-width:900px){main{grid-template-columns:1fr}}</style></head><body><h1>HULA Autonomous Drone Challenge</h1><small>Live scoreboard — top 10 groups; top 5 prize positions. Official results only.</small><main><section class="card"><h2>Top 10 leaderboard</h2><table><thead><tr><th>Rank</th><th>Group</th><th>Valid</th><th>Performance index</th></tr></thead><tbody id="ranking"></tbody></table></section><section class="card"><h2 id="active">Active mission</h2><div id="events"></div><h3>Student route vs reference route</h3><svg viewBox="0 0 700 360" id="map"></svg><small>Blue: submitted route; green dashed: reference after completion; red: closed corridor. This is a PLANNED route, not measured trajectory.</small></section></main><script>
const safe=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;');
async function refresh(){const ranks=await(await fetch('/api/v1/leaderboard')).json(),x=await(await fetch('/api/v1/live')).json();document.getElementById('ranking').innerHTML=ranks.top10.map(v=>`<tr class="${v.prize_top5?'prize':''}"><td>${v.rank}</td><td>${safe(v.group_id)}</td><td>${v.valid_attempts}</td><td>${v.average_index??'-'}</td></tr>`).join('');document.getElementById('active').textContent=`${x.attempt_id??'No attempt'} — ${x.state??'READY'}`;document.getElementById('events').innerHTML=(x.events??[]).map(e=>`<div class="stage"><b>${safe(e.event_type)}</b><span>${safe(e.server_received_at)}</span></div>`).join('');const xy=k=>{const p=x.nodes?.[k];return p?{x:40+p[0]*90,y:20+p[1]*75}:null};let s=[];for(const e of x.edges??[]){const a=xy(e.from),b=xy(e.to);if(!a||!b)continue;const blocked=(x.closed_edges??[]).includes(e.edge_id);s.push(`<line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="${blocked?'#dc2626':'#cbd5e1'}" stroke-width="${blocked?6:4}" ${blocked?'stroke-dasharray="9 6"':''}/>`);}for(const [route,col,dash] of [[x.student_planned_route,'#2563eb',false],[x.reference_route,'#059669',true]]){if(!route)continue;const p=route.map(xy).filter(Boolean).map(z=>`${z.x},${z.y}`).join(' ');s.push(`<polyline points="${p}" fill="none" stroke="${col}" stroke-width="5" ${dash?'stroke-dasharray="11 6"':''}/>`)}for(const k of Object.keys(x.nodes??{})){const p=xy(k);s.push(`<circle cx="${p.x}" cy="${p.y}" r="14" fill="#fff" stroke="#334155"/><text x="${p.x}" y="${p.y+5}" text-anchor="middle" font-size="12">${k}</text>`)}document.getElementById('map').innerHTML=s.join('')};refresh();setInterval(refresh,2500);
</script></body></html>'''
class Handler(BaseHTTPRequestHandler):
 def reply(self,status,body,content='application/json'):
  data=(json.dumps(body,default=str) if content=='application/json' else body).encode('utf-8')
  self.send_response(status);self.send_header('Content-Type',content+'; charset=utf-8');self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
 def json_body(self):
  length=int(self.headers.get('Content-Length','0'))
  if length>32768:raise ValueError('Request too large')
  return json.loads(self.rfile.read(length))
 def auth_group(self,c,group):return authorized(c,group,self.headers.get('X-Group-Token',''))
 def auth_admin(self):return secrets.compare_digest(ADMIN_TOKEN,self.headers.get('X-Admin-Token',''))
 def do_GET(self):
  path=urlparse(self.path).path
  try:
   with conn() as c:
    if path=='/':return self.reply(200,DASH,'text/html')
    if path=='/api/v1/leaderboard':return self.reply(200,{'top10':ranking(c)[:10],'top_five_prizes':5})
    if path=='/api/v1/live':
     a=c.execute("SELECT * FROM attempts ORDER BY created_utc DESC LIMIT 1").fetchone()
     if not a:return self.reply(200,{'state':'WAITING','nodes':NODES,'edges':[]})
     s=summary(c,a)
     # Hide configured closures & best route until prediction, or post-completion (no hidden object disclosed).
     visible=a['status'] not in ('ARMED','RUNNING')
     return self.reply(200,{'attempt_id':a['attempt_id'],'state':a['status'],'nodes':NODES,'edges':[{'edge_id':k,'from':v[0],'to':v[1]} for k,v in EDGES.items()], 'closed_edges':json.loads(a['closed_edges_json']) if visible else [], 'events':s['events'],'student_planned_route':s['student_planned_route'],'reference_route':s.get('reference_route')})
    p=path.split('/')
    if len(p)==6 and p[:4]==['','api','v1','attempts'] and p[5] in ('config','summary'):
     aid=p[4];a=c.execute('SELECT * FROM attempts WHERE attempt_id=?',(aid,)).fetchone()
     if not a:return self.reply(404,{'error':'No such attempt'})
     if not self.auth_group(c,a['group_id']):return self.reply(401,{'error':'Invalid token'})
     return self.reply(200,basic_config(c,a) if p[5]=='config' else summary(c,a))
    if len(p)==7 and p[:5]==['','api','v1','practice','attempts'] and p[6]=='scenario':
     aid=p[5];a=c.execute('SELECT * FROM attempts WHERE attempt_id=?',(aid,)).fetchone()
     if not a:return self.reply(404,{'error':'No such attempt'})
     if not self.auth_group(c,a['group_id']):return self.reply(401,{'error':'Invalid token'})
     if a['mode']!='PRACTICE':return self.reply(403,{'error':'Only practice attempts reveal ground truth for simulation'})
     ob=c.execute('SELECT * FROM objects WHERE object_id=?',(a['object_id'],)).fetchone()
     return self.reply(200,{'practice_only':True,'object_id':ob['object_id'],'object_name':ob['object_name'],'material':ob['material'],'table_slot':a['table_slot'],'bin_mapping':json.loads(a['bin_map_json']),'closed_edge_ids':json.loads(a['closed_edges_json']),'reference_route':json.loads(a['reference_route_json'])})
    if len(p)==6 and p[:4]==['','api','v1','admin'] and p[4]=='attempts':
     if not self.auth_admin():return self.reply(401,{'error':'Invalid admin token'})
     aid=p[5];a=c.execute('SELECT * FROM attempts WHERE attempt_id=?',(aid,)).fetchone()
     if not a:return self.reply(404,{'error':'Not found'})
     return self.reply(200,{'attempt_id':aid,'object_id':a['object_id'],'table_slot':a['table_slot'],'bin_mapping':json.loads(a['bin_map_json']),'closed_edge_ids':json.loads(a['closed_edges_json']),'reference_route':json.loads(a['reference_route_json']),'reference_length_m':a['reference_length_m'],'reference_time_s':a['reference_time_s'],'state':a['status']})
  except Exception as e:return self.reply(500,{'error':type(e).__name__,'detail':str(e)})
  return self.reply(404,{'error':'Not found'})
 def do_POST(self):
  path=urlparse(self.path).path
  try:p=self.json_body()
  except Exception as e:return self.reply(400,{'error':'Malformed JSON','detail':str(e)})
  try:
   with conn() as c:
    if path=='/api/v1/attempts/claim':
     group=p.get('group_id');mode=p.get('mode','PRACTICE')
     if not self.auth_group(c,group):return self.reply(401,{'error':'Invalid group token'})
     status,response=claim(c,group,mode);return self.reply(status,response)
    if path=='/api/v1/attempts/abandon':
     gid=p.get('group_id');aid=p.get('attempt_id')
     if not self.auth_group(c,gid):return self.reply(401,{'error':'Invalid group token'})
     a=c.execute('SELECT * FROM attempts WHERE attempt_id=? AND group_id=?',(aid,gid)).fetchone()
     if a is None:return self.reply(404,{'error':'Attempt not found'})
     if a['mode']!='PRACTICE' or a['status'] in ('VALID','FAILED','ABANDONED'):
      return self.reply(409,{'error':'Only an active PRACTICE attempt may be abandoned'})
     c.execute("UPDATE attempts SET status='ABANDONED' WHERE attempt_id=?",(aid,))
     return self.reply(200,{'attempt_id':aid,'state':'ABANDONED','next_action':'CLAIM_NEW_PRACTICE'})
    if path=='/api/v1/events':
     gid=p.get('group_id')
     if not self.auth_group(c,gid):return self.reply(401,{'accepted':False,'error':'Invalid group token'})
     status,response=event(c,p,gid);return self.reply(status,response)
    if path=='/api/v1/admin/arm':
     if not self.auth_admin():return self.reply(401,{'error':'Invalid admin token'})
     group=p.get('group_id');mode=p.get('mode','OFFICIAL')
     if mode!='OFFICIAL' or not c.execute('SELECT 1 FROM groups WHERE group_id=?',(group,)).fetchone():return self.reply(400,{'error':'Use an existing group_id and mode OFFICIAL'})
     active=c.execute("SELECT 1 FROM attempts WHERE group_id=? AND mode='OFFICIAL' AND status NOT IN ('VALID','FAILED')",(group,)).fetchone()
     if active:return self.reply(409,{'error':'Group has an active attempt'})
     num=c.execute("SELECT COALESCE(MAX(attempt_no),0)+1 FROM attempts WHERE group_id=? AND mode='OFFICIAL'",(group,)).fetchone()[0]
     try:g=generate(random.SystemRandom(),group,mode,num,p.get('scenario_overrides'))
     except ValueError as e:return self.reply(400,{'error':str(e)})
     save_attempt(c,g)
     return self.reply(201,{'armed':True,'group_id':group,'attempt_id':g['attempt_id'],'staff_setup_url':f'/api/v1/admin/attempts/{g["attempt_id"]}'})
    if path=='/api/v1/admin/landing':
     if not self.auth_admin():return self.reply(401,{'error':'Invalid admin token'})
     aid=p.get('attempt_id');a=c.execute('SELECT * FROM attempts WHERE attempt_id=?',(aid,)).fetchone()
     if not a or a['status']!='FINISH_SCANNED' or p.get('safe_landing_confirmed') is not True:return self.reply(409,{'error':'FINISH marker and safe-landing confirmation required'})
     try:res=result_calc(c,aid)
     except ValueError as e:return self.reply(409,{'error':str(e)})
     return self.reply(200,res)
  except Exception as e:return self.reply(500,{'error':type(e).__name__,'detail':str(e)})
  return self.reply(404,{'error':'Not found'})
if __name__=='__main__':
 if len(sys.argv)<2:
  print('Usage: python hula_server.py init | serve');sys.exit(2)
 if sys.argv[1]=='init':initialise()
 elif sys.argv[1]=='serve':print('HULA:',f'http://{HOST}:{PORT}');ThreadingHTTPServer((HOST,PORT),Handler).serve_forever()
 else:sys.exit('Unknown command')
