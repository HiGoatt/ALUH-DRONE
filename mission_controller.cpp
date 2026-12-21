// ============================================================================
// KIG2013 Autonomous Drone Project — Member 1: C++17 Mission Controller
// Implements:
//   1. The 6 official mission states:
//      ARMED -> RUNNING -> DETECTED -> ROUTE_APPROVED -> DESTINATION_OK -> FINISH_SCANNED
//   2. Strict green-light enforcement (accepted == true AND matching next_action).
//   3. Failure & recovery logic:
//      - Low confidence at A -> stay in RUNNING and RESCAN.
//      - HTTP 409 on ROUTE_PLAN -> stay in DETECTED and RECOMPUTE with new UUID.
//      - HTTP 409 on BIN_SCAN (STOP_AND_LAND_SAFELY) -> abort to SAFE_LAND.
//      - Network timeout -> retry with the SAME UUID.
//   4. Built-in unit tests proving valid & invalid transitions work properly.
// ============================================================================

#include <iostream>
#include <string>
#include <vector>
#include <cassert>

using namespace std;

// Official mission states from the Project Brief
enum class MissionState {
    ARMED,            // 1. At S, waiting to scan S marker
    RUNNING,          // 2. Going to A / searching & classifying object
    DETECTED,         // 3. Object reported; waiting for valid ROUTE_PLAN
    ROUTE_APPROVED,   // 4. Flying to bin B1/B2/B3; waiting for BIN_SCAN
    DESTINATION_OK,   // 5. Returning to S; waiting for FINISH_SCAN
    FINISH_SCANNED,   // 6. Timer stopped; must land safely (staff finalises VALID)
    SAFE_LAND_ABORT   // Emergency / failed run safe landing
};

// Convert state enum to readable text for logs
string stateToString(MissionState s) {
    switch (s) {
        case MissionState::ARMED:           return "ARMED";
        case MissionState::RUNNING:         return "RUNNING";
        case MissionState::DETECTED:        return "DETECTED";
        case MissionState::ROUTE_APPROVED:  return "ROUTE_APPROVED";
        case MissionState::DESTINATION_OK:  return "DESTINATION_OK";
        case MissionState::FINISH_SCANNED:  return "FINISH_SCANNED";
        case MissionState::SAFE_LAND_ABORT: return "SAFE_LAND_ABORT";
    }
    return "UNKNOWN";
}

// Represents the server's reply to an event
struct ServerReply {
    int http_status;      // 200 = OK, 409 = Conflict/Rejected, 0 = Network Timeout
    bool accepted;
    string next_action;
};

class MissionController {
public:
    MissionState current_state = MissionState::ARMED;
    int last_uuid_counter = 1;
    string active_uuid = "uuid-001";
    vector<string> mission_log;

    // Generate a brand-new UUID for a genuinely new event
    string newEventUUID() {
        last_uuid_counter++;
        active_uuid = "uuid-" + to_string(last_uuid_counter);
        return active_uuid;
    }

    // Log helper
    void log(const string& msg) {
        string entry = "[" + stateToString(current_state) + "] " + msg;
        mission_log.push_back(entry);
        cout << entry << "\n";
    }

    // Rule 1: Low-confidence object prediction at Station A
    string handleObjectConfidence(double confidence, double threshold = 0.70) {
        if (current_state != MissionState::RUNNING) {
            log("ERROR: Cannot evaluate object confidence outside RUNNING state.");
            return "IGNORE";
        }
        if (confidence < threshold) {
            log("Low confidence (" + to_string(confidence) + "). Stay in RUNNING -> RESCAN.");
            return "RESCAN";
        }
        log("Confidence OK (" + to_string(confidence) + "). Ready to send OBJECT_PREDICTION.");
        return "SEND_PREDICTION";
    }

    // Rule 2: Process server reply and enforce strict green-light transitions
    string processServerReply(const string& event_type, const ServerReply& reply) {
        // Network timeout -> retry using the SAME UUID
        if (reply.http_status == 0) {
            log("TIMEOUT on " + event_type + ". Retry SAME payload with SAME UUID: " + active_uuid);
            return "RETRY_SAME_UUID";
        }

        // Strict green-light check for each state
        if (event_type == "START_SCAN" && current_state == MissionState::ARMED) {
            if (reply.http_status == 200 && reply.accepted && reply.next_action == "GO_TO_A") {
                current_state = MissionState::RUNNING;
                newEventUUID();
                log("Green light GO_TO_A received -> Transitioned to RUNNING.");
                return "GO_TO_A";
            }
            log("START_SCAN rejected. Stay at S in ARMED state.");
            return "STOP_AND_WAIT";
        }

        if (event_type == "OBJECT_PREDICTION" && current_state == MissionState::RUNNING) {
            if (reply.http_status == 200 && reply.accepted && reply.next_action == "PLAN_ROUTE") {
                current_state = MissionState::DETECTED;
                newEventUUID();
                log("Green light PLAN_ROUTE received -> Transitioned to DETECTED.");
                return "PLAN_ROUTE";
            }
            log("OBJECT_PREDICTION rejected. Stay in RUNNING.");
            return "RESCAN";
        }

        if (event_type == "ROUTE_PLAN" && current_state == MissionState::DETECTED) {
            if (reply.http_status == 200 && reply.accepted && reply.next_action == "GO_TO_BIN") {
                current_state = MissionState::ROUTE_APPROVED;
                newEventUUID();
                log("Green light GO_TO_BIN received -> Transitioned to ROUTE_APPROVED.");
                return "GO_TO_BIN";
            }
            if (reply.http_status == 409) {
                newEventUUID();
                log("HTTP 409: ROUTE_PLAN rejected. Stay in DETECTED, recompute with NEW UUID: " + active_uuid);
                return "RECOMPUTE_ROUTE";
            }
            return "STOP_AND_WAIT";
        }

        if (event_type == "BIN_SCAN" && current_state == MissionState::ROUTE_APPROVED) {
            if (reply.http_status == 200 && reply.accepted && reply.next_action == "RETURN_TO_S") {
                current_state = MissionState::DESTINATION_OK;
                newEventUUID();
                log("Green light RETURN_TO_S received -> Transitioned to DESTINATION_OK.");
                return "RETURN_TO_S";
            }
            if (reply.http_status == 409 || reply.next_action == "STOP_AND_LAND_SAFELY") {
                current_state = MissionState::SAFE_LAND_ABORT;
                log("HTTP 409: Wrong material/bin! Aborting -> SAFE_LAND_ABORT.");
                return "STOP_AND_LAND_SAFELY";
            }
            return "STOP_AND_WAIT";
        }

        if (event_type == "FINISH_SCAN" && current_state == MissionState::DESTINATION_OK) {
            if (reply.http_status == 200 && reply.accepted && reply.next_action == "LAND_NOW") {
                current_state = MissionState::FINISH_SCANNED;
                log("Green light LAND_NOW received -> FINISH_SCANNED (timer stopped; land safely).");
                return "LAND_NOW";
            }
            return "STOP_AND_WAIT";
        }

        // Block any out-of-order transition
        log("BLOCKED illegal transition: event=" + event_type + " in state=" + stateToString(current_state));
        return "ILLEGAL_TRANSITION";
    }
};

// ============================================================================
// Built-in Unit Tests (evidence for Member 1 in your report & oral defence)
// ============================================================================
int main() {
    cout << "=== TEST 1: Normal Full Mission Flow ===\n";
    MissionController mc;
    assert(mc.current_state == MissionState::ARMED);
    assert(mc.processServerReply("START_SCAN", {200, true, "GO_TO_A"}) == "GO_TO_A");
    assert(mc.current_state == MissionState::RUNNING);

    // Low confidence must trigger RESCAN
    assert(mc.handleObjectConfidence(0.45) == "RESCAN");
    assert(mc.handleObjectConfidence(0.92) == "SEND_PREDICTION");

    assert(mc.processServerReply("OBJECT_PREDICTION", {200, true, "PLAN_ROUTE"}) == "PLAN_ROUTE");
    assert(mc.processServerReply("ROUTE_PLAN", {200, true, "GO_TO_BIN"}) == "GO_TO_BIN");
    assert(mc.processServerReply("BIN_SCAN", {200, true, "RETURN_TO_S"}) == "RETURN_TO_S");
    assert(mc.processServerReply("FINISH_SCAN", {200, true, "LAND_NOW"}) == "LAND_NOW");
    assert(mc.current_state == MissionState::FINISH_SCANNED);

    cout << "\n=== TEST 2: Failure & Recovery Paths ===\n";
    MissionController fail_mc;
    // Illegal out-of-order transition (trying to fly to bin while still ARMED)
    assert(fail_mc.processServerReply("BIN_SCAN", {200, true, "RETURN_TO_S"}) == "ILLEGAL_TRANSITION");
    assert(fail_mc.current_state == MissionState::ARMED);

    // Network timeout must keep the SAME UUID
    string before_timeout_uuid = fail_mc.active_uuid;
    assert(fail_mc.processServerReply("START_SCAN", {0, false, ""}) == "RETRY_SAME_UUID");
    assert(fail_mc.active_uuid == before_timeout_uuid);

    // Route rejection (HTTP 409) must stay in DETECTED and issue a NEW UUID
    fail_mc.processServerReply("START_SCAN", {200, true, "GO_TO_A"});
    fail_mc.processServerReply("OBJECT_PREDICTION", {200, true, "PLAN_ROUTE"});
    string before_409_uuid = fail_mc.active_uuid;
    assert(fail_mc.processServerReply("ROUTE_PLAN", {409, false, "FIX_ROUTE"}) == "RECOMPUTE_ROUTE");
    assert(fail_mc.current_state == MissionState::DETECTED);
    assert(fail_mc.active_uuid != before_409_uuid);

    // Wrong bin (HTTP 409 on BIN_SCAN) must abort safely
    fail_mc.processServerReply("ROUTE_PLAN", {200, true, "GO_TO_BIN"});
    assert(fail_mc.processServerReply("BIN_SCAN", {409, false, "STOP_AND_LAND_SAFELY"}) == "STOP_AND_LAND_SAFELY");
    assert(fail_mc.current_state == MissionState::SAFE_LAND_ABORT);

    cout << "\nALL MEMBER 1 UNIT TESTS PASSED!\n";
    return 0;
}