import firebase_admin
from firebase_admin import credentials, firestore
import numpy as np
from collections import defaultdict
import datetime
import json

# ----------------------------
# SIMPLE PRETTY LOGGER
# ----------------------------

def log(title, obj=None):
    print("\n" + "=" * 60)
    print(f"🔎 {title}")
    print("=" * 60)

    if obj is not None:
        print(json.dumps(obj, indent=2, default=str))


def step(msg):
    print(f"\n➡️  {msg}")


def success(msg):
    print(f"✅ {msg}")


def warn(msg):
    print(f"⚠️  {msg}")


# ----------------------------
# FIREBASE INIT
# ----------------------------

step("Initializing Firebase")

cred = credentials.Certificate("firebase-key.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

success("Firebase connected")


# ----------------------------
# CONFIG
# ----------------------------

INDUSTRIES = [
    "energy",
    "automotive",
    "food",
    "technology",
    "semiconductors",
    "transportation",
    "tourism",
    "shipping",
]

REGIONS = [
    "Europe",
    "Middle East",
    "Asia Pacific",
    "Americas",
    "Africa"
]


# ----------------------------
# LOAD DATA
# ----------------------------

def load_collection(name):

    step(f"Loading collection: {name}")

    docs = db.collection(name).stream()
    data = [d.to_dict() for d in docs]

    success(f"{len(data)} documents loaded from {name}")

    return data


events = load_collection("events")
dependencies = load_collection("dependencies")
systems = load_collection("systems")


# ----------------------------
# BUILD IMPACT GRAPH
# ----------------------------

step("Building dependency graph")

graph = defaultdict(list)

for dep in dependencies:

    src = dep.get("from")
    dst = dep.get("to")
    weight = dep.get("weight", 0.5)

    graph[src].append((dst, weight))

success(f"Graph built with {len(graph)} nodes")

log("Sample Graph Nodes", dict(list(graph.items())[:3]))


# ----------------------------
# EVENT → INITIAL SHOCK
# ----------------------------

def event_shock(event):

    risk = event.get("risk_level", "medium")

    score = {
        "low": 30,
        "medium": 60,
        "high": 85,
        "critical": 100
    }.get(risk, 60)

    affected = event.get("affected_systems", [])
    industries = event.get("industries", [])
    countries = event.get("countries", [])

    shock = {
        "score": score,
        "systems": affected,
        "industries": industries,
        "countries": countries
    }

    log("Event Shock Computed", shock)

    return shock


# ----------------------------
# PROPAGATE SHOCK
# ----------------------------

def propagate_shock(start_nodes, base_score):

    step(f"Propagating shock from systems: {start_nodes}")

    visited = set()
    queue = [(node, base_score) for node in start_nodes]

    impact_scores = defaultdict(float)

    while queue:

        node, score = queue.pop(0)

        if node in visited:
            continue

        visited.add(node)
        impact_scores[node] += score

        print(f"   ↳ {node} impacted with score {round(score,2)}")

        for neighbor, weight in graph[node]:

            new_score = score * weight * 0.7

            if new_score > 5:

                print(
                    f"      └ propagation → {neighbor} "
                    f"(weight={weight}) → score={round(new_score,2)}"
                )

                queue.append((neighbor, new_score))

    log("Propagation Result", impact_scores)

    return impact_scores


# ----------------------------
# INDUSTRY RISK CALCULATION
# ----------------------------

step("Starting industry risk calculations")

industry_scores = defaultdict(list)
region_scores = defaultdict(float)

for event in events:

    log("Processing Event", {
        "title": event.get("title"),
        "risk_level": event.get("risk_level"),
        "systems": event.get("affected_systems"),
        "industries": event.get("industries")
    })

    shock = event_shock(event)

    propagation = propagate_shock(
        shock["systems"],
        shock["score"]
    )

    for ind in shock["industries"]:
        industry_scores[ind].append(shock["score"])

    for node, score in propagation.items():

        if node in INDUSTRIES:
            industry_scores[node].append(score)

    for c in shock["countries"]:
        region_scores[c] += shock["score"]


log("Industry Score Buckets", industry_scores)


# ----------------------------
# METRIC BUILDERS
# ----------------------------

def compute_metrics(scores):

    if not scores:
        return 0

    return min(100, round(np.mean(scores)))


def generate_price_trend(base):

    trend = []
    price = 70

    months = ["Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"]

    for m in months:
        price += base * np.random.uniform(0.2, 0.5)

        trend.append({
            "month": m,
            "price": round(price, 2)
        })

    return trend


def generate_disruption_trend(base):

    trend = []

    for w in range(1, 8):

        val = base * (w / 7) + np.random.uniform(-3, 3)

        trend.append({
            "week": f"W{w}",
            "level": max(0, round(val))
        })

    return trend


def radar_dimensions(base):

    return {
        "supply_risk": min(100, base + np.random.randint(5, 15)),
        "price_risk": min(100, base + np.random.randint(0, 10)),
        "demand_risk": min(100, base - np.random.randint(0, 10)),
        "logistics_risk": min(100, base + np.random.randint(3, 12)),
        "political_risk": min(100, base + np.random.randint(8, 18)),
    }


# ----------------------------
# BUILD INDUSTRY DASHBOARD
# ----------------------------

step("Building industry dashboard metrics")

for industry, scores in industry_scores.items():

    step(f"Computing metrics for industry: {industry}")

    overall = compute_metrics(scores)

    supply = min(100, overall + 5)
    price = min(100, overall - 10)
    demand = min(100, overall - 20)

    geo = {}

    for r in REGIONS:
        geo[r] = int(np.random.uniform(30, overall))

    highest = max(geo, key=geo.get)

    doc = {

        "industry": industry,

        "overall_risk": overall,

        "supply_chain_risk": supply,

        "price_volatility": price,

        "demand_impact": demand,

        "price_trend": generate_price_trend(overall),

        "disruption_trend": generate_disruption_trend(overall),

        "risk_dimensions": radar_dimensions(overall),

        "geographic_risk": geo,

        "highest_risk_region": {
            "region": highest,
            "severity": geo[highest],
            "reason": "Conflict-driven supply disruption"
        },

        "last_updated": datetime.datetime.utcnow()
    }

    log(f"Generated Dashboard Data ({industry})", doc)

    db.collection("industry_risk").document(industry).set(doc)

    success(f"Saved dashboard for {industry}")


print("\n🚀 Industry risk dashboard successfully updated\n")