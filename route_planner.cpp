// ============================================================================
// KIG2013 Autonomous Drone Project — Member 2: Route Planning & Optimisation
// Upgraded C++17 Dijkstra planner:
//   1. Reads dynamic waypoint graph from CSV & removes 0-3 closed edges (both ways).
//   2. Computes the SHORTEST feasible round trip: S -> A -> <Bin> -> S.
//   3. Computes an ALTERNATIVE feasible route (by avoiding an edge on A -> Bin).
//   4. Calculates distance (m), reference time (s), energy (Wh), and CO2e (g).
//   5. Prints a single JSON object (100% compatible with student_practice_client.py).
//
// Usage: route_planner.exe practice_edges.csv B2 E08,E11
// ============================================================================

#include <iostream>
#include <fstream>
#include <sstream>
#include <vector>
#include <map>
#include <set>
#include <queue>
#include <algorithm>
#include <iomanip>
#include <limits>
#include <stdexcept>

using namespace std;

// Represents a permitted flight corridor (edge) to a neighbouring node
struct Arc {
    string edge_id;
    string to;
    double weight; // distance in metres
};

using Graph = map<string, vector<Arc>>;
using PathResult = pair<double, vector<string>>; // {total_distance, list_of_nodes}

// ----------------------------------------------------------------------------
// Helper: Engineering & SDG 12/13 Cost Metrics
// Adjust these illustrative assumptions to match your group's report!
// ----------------------------------------------------------------------------
struct RouteMetrics {
    double distance_m = 0.0;
    double ref_time_s = 0.0;
    double energy_wh = 0.0;
    double co2e_g = 0.0;
};

RouteMetrics calculateMetrics(double distance_m) {
    RouteMetrics m;
    m.distance_m = distance_m;

    // Official v4.0 baseline formula: T_ref = 8 + (L / 0.5) + 10
    const double v_ref = 0.5;          // m/s
    const double t_overhead = 8.0;     // s (marker/command overhead)
    const double t_detect = 10.0;      // s (object search/detection allowance)
    double t_fly = distance_m / v_ref;
    m.ref_time_s = t_overhead + t_fly + t_detect;

    // Illustrative power assumptions (label as MODELLED in your report)
    const double P_fly_W = 15.0;       // Watts while flying
    const double P_hover_W = 12.0;     // Watts while hovering/scanning
    const double P_compute_W = 2.0;    // Watts for onboard/laptop compute
    double t_hover = t_overhead + t_detect;
    double t_compute = m.ref_time_s;

    // Energy (Wh) = (P_fly*t_fly + P_hover*t_hover + P_compute*t_compute) / 3600
    m.energy_wh = (P_fly_W * t_fly + P_hover_W * t_hover + P_compute_W * t_compute) / 3600.0;

    // Carbon (g CO2e) = E_kWh * EF_grid * 1000
    // Illustrative grid emission factor: 0.585 kg CO2e / kWh
    const double EF_grid_kg_per_kwh = 0.585;
    double energy_kwh = m.energy_wh / 1000.0;
    m.co2e_g = energy_kwh * EF_grid_kg_per_kwh * 1000.0;

    return m;
}

// ----------------------------------------------------------------------------
// Helper: Dijkstra's Shortest-Path Algorithm
// Optionally skips a single extra edge (extra_skip_edge) to find alternatives.
// ----------------------------------------------------------------------------
PathResult shortest(const Graph& g, const string& start, const string& dest, const string& extra_skip_edge = "") {
    using Item = pair<double, string>;
    priority_queue<Item, vector<Item>, greater<Item>> q;
    map<string, double> dist;
    map<string, string> prev;

    dist[start] = 0.0;
    q.push({0.0, start});

    while (!q.empty()) {
        auto [d, u] = q.top();
        q.pop();

        if (d > dist[u] + 1e-9) continue;
        if (u == dest) break;

        if (!g.count(u)) continue;
        for (const auto& e : g.at(u)) {
            if (!extra_skip_edge.empty() && e.edge_id == extra_skip_edge) continue;
            double nd = d + e.weight;
            if (!dist.count(e.to) || nd < dist[e.to] - 1e-9) {
                dist[e.to] = nd;
                prev[e.to] = u;
                q.push({nd, e.to});
            }
        }
    }

    if (!dist.count(dest)) throw runtime_error("Destination unreachable");

    vector<string> path;
    for (string u = dest;; u = prev.at(u)) {
        path.push_back(u);
        if (u == start) break;
    }
    reverse(path.begin(), path.end());
    return {dist[dest], path};
}

// Helper: Finds the edge_id connecting two adjacent nodes u and v
string findEdgeId(const Graph& g, const string& u, const string& v) {
    if (!g.count(u)) return "";
    for (const auto& e : g.at(u)) {
        if (e.to == v) return e.edge_id;
    }
    return "";
}

// Helper: Prints a vector of strings as a JSON array ["S","A",...]
void printJsonArray(const vector<string>& nodes) {
    cout << "[";
    for (size_t i = 0; i < nodes.size(); ++i) {
        cout << (i ? "," : "") << "\"" << nodes[i] << "\"";
    }
    cout << "]";
}

// ----------------------------------------------------------------------------
// Main Program
// ----------------------------------------------------------------------------
int main(int argc, char** argv) {
    try {
        // 1. Check command-line inputs
        if (argc != 4) {
            throw runtime_error("Usage: route_planner edges.csv B1|B2|B3 CLOSED_EDGE_IDS_OR_NONE");
        }
        string destination = argv[2];
        if (destination != "B1" && destination != "B2" && destination != "B3") {
            throw runtime_error("Bad destination (must be B1, B2, or B3)");
        }

        // 2. Parse comma-separated closed edge IDs
        set<string> blocked;
        string token;
        stringstream cl(argv[3]);
        while (getline(cl, token, ',')) {
            if (token != "NONE" && !token.empty()) {
                blocked.insert(token);
            }
        }

        // 3. Read CSV graph and remove closed edges in BOTH directions
        Graph g;
        ifstream in(argv[1]);
        if (!in) throw runtime_error("Cannot open edges CSV");

        string line;
        while (getline(in, line)) {
            if (line.empty() || line.rfind("edge_id", 0) == 0) continue;
            string id, a, b, weight;
            stringstream ss(line);
            if (!getline(ss, id, ',') || !getline(ss, a, ',') || !getline(ss, b, ',') || !getline(ss, weight, ',')) {
                throw runtime_error("Malformed edge row");
            }
            if (blocked.count(id)) continue; // Ignore closed edge bidirectionally
            double w = stod(weight);
            if (w <= 0) throw runtime_error("Invalid edge length");

            g[a].push_back({id, b, w});
            g[b].push_back({id, a, w});
        }

        // 4. Verify required nodes exist
        for (const auto& name : {"S", "A", "B1", "B2", "B3"}) {
            if (!g.count(name)) throw runtime_error(string("Isolated node: ") + name);
        }

        // 5. Compute SHORTEST route: S -> A -> destination -> S
        auto sa = shortest(g, "S", "A");
        auto ab = shortest(g, "A", destination);
        auto bs = shortest(g, destination, "S");

        vector<string> best_route = {"S", "A"};
        best_route.insert(best_route.end(), ab.second.begin() + 1, ab.second.end());
        best_route.insert(best_route.end(), bs.second.begin() + 1, bs.second.end());
        double best_length = sa.first + ab.first + bs.first;
        RouteMetrics best_metrics = calculateMetrics(best_length);

        // 6. Compute an ALTERNATIVE feasible route by temporarily avoiding an edge on A -> destination
        bool has_alt = false;
        vector<string> alt_route;
        RouteMetrics alt_metrics;
        double best_alt_length = numeric_limits<double>::infinity();

        for (size_t i = 0; i + 1 < ab.second.size(); ++i) {
            string skip_id = findEdgeId(g, ab.second[i], ab.second[i + 1]);
            if (skip_id.empty()) continue;
            try {
                auto alt_ab = shortest(g, "A", destination, skip_id);
                auto alt_bs = shortest(g, destination, "S", skip_id);
                double cand_len = sa.first + alt_ab.first + alt_bs.first;

                vector<string> cand_route = {"S", "A"};
                cand_route.insert(cand_route.end(), alt_ab.second.begin() + 1, alt_ab.second.end());
                cand_route.insert(cand_route.end(), alt_bs.second.begin() + 1, alt_bs.second.end());

                if (cand_route != best_route && cand_len < best_alt_length) {
                    best_alt_length = cand_len;
                    alt_route = cand_route;
                    alt_metrics = calculateMetrics(cand_len);
                    has_alt = true;
                }
            } catch (...) {
                // Skipping this edge disconnected the graph; try the next edge
                continue;
            }
        }

        // 7. Output JSON (keeps "route_nodes" and "path_length_m" at top level for compatibility)
        cout << fixed << setprecision(4);
        cout << "{\"route_nodes\":";
        printJsonArray(best_route);
        cout << ",\"path_length_m\":" << best_metrics.distance_m;
        cout << ",\"ref_time_s\":" << best_metrics.ref_time_s;
        cout << ",\"energy_wh\":" << best_metrics.energy_wh;
        cout << ",\"co2e_g\":" << best_metrics.co2e_g;

        if (has_alt) {
            cout << ",\"alternative_route\":{";
            cout << "\"route_nodes\":";
            printJsonArray(alt_route);
            cout << ",\"path_length_m\":" << alt_metrics.distance_m;
            cout << ",\"ref_time_s\":" << alt_metrics.ref_time_s;
            cout << ",\"energy_wh\":" << alt_metrics.energy_wh;
            cout << ",\"co2e_g\":" << alt_metrics.co2e_g;
            cout << "}";
        }
        cout << "}\n";

    } catch (const exception& e) {
        cerr << "ERROR: " << e.what() << "\n";
        return 2;
    }
    return 0;
}