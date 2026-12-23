import firebase_admin
from firebase_admin import firestore, credentials
import random
import datetime

cred = credentials.Certificate("firebase-key.json")
firebase_admin.initialize_app(cred)

db = firestore.client()


def load_collection(name):
    docs = db.collection(name).stream()
    return [d.to_dict() for d in docs]


def simulate():

    routes = load_collection("shipping_routes")
    chokepoints = load_collection("trade_chokepoints")
    hubs = load_collection("logistics_hubs")
    events = load_collection("events")

    chokepoint_risk = {}

    for cp in chokepoints:
        chokepoint_risk[cp["id"]] = cp.get("risk_score", 30)

    route_disruptions = []

    total_delay = 0
    affected_routes = 0
    total_cargo_loss = 0
    total_rerouted = 0

    for route in routes:

        risk = 0

        for cp in route.get("chokepoints", []):
            risk += chokepoint_risk.get(cp, 0)

        risk = risk / max(1, len(route.get("chokepoints", [])))

        if risk > 60:

            delay = random.randint(7, 18)

            rerouted = random.randint(50, 400)

            cargo_loss = int(route["cargo_volume_teu"] * random.uniform(0.03, 0.12))

            economic_impact = cargo_loss * random.randint(900, 2000)

            disruption = {

                "route_id": route["id"],
                "status": "disrupted",
                "delay_days": delay,
                "rerouted_vessels": rerouted,
                "cargo_loss_teu": cargo_loss,
                "economic_impact_usd": economic_impact,
                "timestamp": datetime.datetime.utcnow()
            }

            db.collection("route_disruptions").document(route["id"]).set(disruption)

            route_disruptions.append(disruption)

            total_delay += delay
            total_cargo_loss += cargo_loss
            total_rerouted += rerouted
            affected_routes += 1

    if affected_routes == 0:
        avg_delay = 0
    else:
        avg_delay = total_delay / affected_routes

    container_price_index = int(100 + avg_delay * 3 + affected_routes * 1.5)

    metrics = {

        "affected_routes": affected_routes,
        "estimated_delay_days": round(avg_delay,2),
        "container_price_index": container_price_index,
        "cargo_loss_teu": total_cargo_loss,
        "rerouted_vessels": total_rerouted,
        "last_updated": datetime.datetime.utcnow()
    }

    db.collection("supply_chain_metrics").document("global").set(metrics)

    simulate_port_congestion(total_rerouted, hubs)


def simulate_port_congestion(rerouted, hubs):

    for hub in hubs:

        base = hub.get("utilization",0.7)

        congestion = base + random.uniform(0.02,0.1)

        if rerouted > 500:
            congestion += 0.05

        congestion = min(1.0, congestion)

        doc = {

            "hub_id": hub["id"],
            "utilization": congestion,
            "status": "congested" if congestion > 0.85 else "operational",
            "timestamp": datetime.datetime.utcnow()
        }

        db.collection("port_congestion").document(hub["id"]).set(doc)


if __name__ == "__main__":

    print("Running supply chain simulation...")

    simulate()

    print("Simulation complete.")