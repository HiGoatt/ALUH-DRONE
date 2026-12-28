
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
