import json
import re
import firebase_admin
from firebase_admin import credentials, firestore
from langchain_ollama import ChatOllama
from datetime import datetime, date

def firestore_to_json_safe(obj):
    """Recursively convert Firestore-incompatible types for json.dumps."""
    if isinstance(obj, list):
        return [firestore_to_json_safe(i) for i in obj]
    if isinstance(obj, dict):
        return {k: firestore_to_json_safe(v) for k, v in obj.items()}
    if hasattr(obj, 'isoformat'):  # catches DatetimeWithNanoseconds, datetime, date
        return obj.isoformat()
    return obj

# ---------------- FIREBASE INIT ----------------

cred = credentials.Certificate("firebase-key.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

# ---------------- MODEL ----------------

llm = ChatOllama(model="llama3.2", temperature=0)

# ---------------- CACHE ----------------

_cache = {}

def get_collection(name: str) -> list[dict]:
    if name not in _cache:
        docs = list(db.collection(name).stream())
        _cache[name] = [{"id": d.id, **d.to_dict()} for d in docs]
        print(f"  [cache] Loaded {len(_cache[name])} docs from '{name}'")
    return _cache[name]

def summarize_context_for_conflict(context: dict, region: str) -> str:
    """Extract only what matters for conflict spread prediction."""

    # Just the radar scores from relevant events
    event_signals = []
    for e in context.get("geopolitical_events", []):
        radar = e.get("radar_data", {})
        event_signals.append({
            "name": e.get("name"),
            "region": e.get("region"),
            "military_escalation": radar.get("military_escalation"),
            "regional_stability": radar.get("regional_stability"),
            "status": e.get("status"),
        })

    # Just risk scores from industry
    industry_signals = []
    for r in context.get("industry_risk", []):
        industry_signals.append({
            "industry": r.get("industry"),
            "overall_risk": r.get("overall_risk"),
            "political_risk": r.get("risk_dimensions", {}).get("political_risk"),
            "supply_risk": r.get("risk_dimensions", {}).get("supply_risk"),
        })

    # Just chokepoint statuses
    chokepoint_signals = [
        {"name": c.get("name"), "status": c.get("status"), "risk_score": c.get("risk_score")}
        for c in context.get("trade_chokepoints", [])
    ]

    return json.dumps({
        "events": event_signals,
        "industry": industry_signals,
        "chokepoints": chokepoint_signals,
    }, indent=2)


def summarize_context_for_economics(context: dict) -> str:
    """Extract only what matters for economic forecasting."""

    industry_signals = []
    for r in context.get("industry_risk", []):
        industry_signals.append({
            "industry": r.get("industry"),
            "overall_risk": r.get("overall_risk"),
            "price_volatility": r.get("price_volatility"),
            "supply_chain_risk": r.get("supply_chain_risk"),
            "demand_impact": r.get("demand_impact"),
        })

    sc = context.get("supply_chain_metrics", [{}])[0]
    supply_chain_signals = {
        "delay_days": sc.get("estimated_delay_days"),
        "container_price_index": sc.get("container_price_index"),
        "rerouted_vessels": sc.get("rerouted_vessels"),
    }

    disruption_signals = [
        {"route": d.get("route_id"), "delay_days": d.get("delay_days"),
         "economic_impact_usd": d.get("economic_impact_usd"), "status": d.get("status")}
        for d in context.get("route_disruptions", [])
    ]

    energy_trend = [
        {"year": e.get("year"), "month": e.get("month"), "value": e.get("value")}
        for e in context.get("energy_price_trend", [])
    ]

    return json.dumps({
        "industry": industry_signals,
        "supply_chain": supply_chain_signals,
        "disruptions": disruption_signals,
        "energy_price_trend": energy_trend,
    }, indent=2)

# ---------------- CONTEXT BUILDER ----------------
# Pulls relevant data from Firestore to ground the LLM simulation

def build_context(region: str, industry: str, escalation_pct: int) -> dict:
    """
    Gather relevant Firestore data to inform the simulation:
    - geopolitical_events in the region
    - industry_risk for the industry
    - supply_chain_metrics
    - route_disruptions
    - trade_chokepoints
    - commodity prices (energy-related)
    """

    context = {}

    # Geopolitical events in region
    events = get_collection("geopolitical_events")
    region_lower = region.lower()
    relevant_events = [
        e for e in events
        if region_lower in str(e.get("region", "")).lower()
        or region_lower in str(e.get("name", "")).lower()
        or region_lower in str(e.get("description", "")).lower()
    ]
    context["geopolitical_events"] = relevant_events[:5]

    # Industry risk
    industry_risks = get_collection("industry_risk")
    industry_lower = industry.lower()
    relevant_risks = [
        r for r in industry_risks
        if industry_lower in str(r.get("industry", "")).lower()
        or industry_lower in str(r.get("name", "")).lower()
        or industry_lower in str(r.get("id", "")).lower()
    ]
    context["industry_risk"] = relevant_risks[:5]

    # Supply chain metrics
    sc_metrics = get_collection("supply_chain_metrics")
    context["supply_chain_metrics"] = sc_metrics[:5]

    # Route disruptions
    disruptions = get_collection("route_disruptions")
    relevant_disruptions = [
        d for d in disruptions
        if region_lower in str(d.get("region", "")).lower()
        or region_lower in str(d.get("route", "")).lower()
    ]
    context["route_disruptions"] = relevant_disruptions[:5] or disruptions[:3]

    # Trade chokepoints
    chokepoints = get_collection("trade_chokepoints")
    context["trade_chokepoints"] = chokepoints[:5]

    # Commodity prices (most recent energy index as baseline)
    try:
        energy_docs = (
            db.collection("commodity_prices")
            .document("energy_index_commodity_price_index_index_2016_100_index_monthly")
            .collection("prices")
            .stream()
        )
        prices = sorted(
            [d.to_dict() for d in energy_docs],
            key=lambda x: (x.get("year", 0), x.get("month", 0))
        )
        context["energy_price_trend"] = prices[-6:] if len(prices) >= 6 else prices
    except Exception as e:
        print(f"  [context] Could not fetch energy prices: {e}")
        context["energy_price_trend"] = []

    return context


# ---------------- SIMULATION AGENT ----------------

def run_simulation_conflict_spread(region, industry, escalation_pct, scenario_description, context):
    context_str = summarize_context_for_conflict(context, region)

    prompt = f"""TASK: Output conflict spread JSON. Nothing else. No explanation. No preamble.

Example of valid output:
{{"epicenter": 75, "adjacent": 48, "regional": 30, "global": 15}}

Now produce the same JSON for this scenario:
- Region: {region}
- Industry: {industry}
- Escalation: {escalation_pct}%
- Description: {scenario_description}

Context:
{context_str}

Output JSON only."""
    response = llm.invoke(prompt)
    raw = response.content.strip().replace("```json","").replace("```","").strip()
    print(f"  [conflict_agent] raw: {repr(raw)}")

    try:
        match = re.search(r'\{.*\}', raw, re.DOTALL)
        data = json.loads(match.group())
        return {k: max(0, min(100, int(data.get(k, 0)))) for k in ["epicenter","adjacent","regional","global"]}
    except:
        return _default_conflict_spread(escalation_pct)


def run_simulation_economics(region, industry, escalation_pct, scenario_description, context):
    context_str = summarize_context_for_economics(context)

    prompt = f"""TASK: Output economic forecast JSON. Nothing else. No explanation. No preamble.

Example of valid output:
{{"economic_forecast": [{{"month": 1, "gdp_index": 98.5, "supply_chain_index": 97.0, "risk_index": 23.0}}], "industry_risk_projections": {{"gdp_impact_pct": -18.0, "gdp_impact_usd_billion": -120.0, "supply_chain_disruption_pct": 28.0, "price_volatility_pct": 35.0}}, "summary": "..."}}

Now produce the full 6-month forecast for:
- Region: {region}
- Industry: {industry}
- Escalation: {escalation_pct}%
- Description: {scenario_description}

Context:
{context_str}

Output JSON only."""
    response = llm.invoke(prompt)
    raw = response.content.strip().replace("```json","").replace("```","").strip()
    print(f"  [economics_agent] raw length: {len(raw)}")
    print(f"  [economics_agent] raw: {repr(raw)}...")

    try:
        match = re.search(r'\{.*\}', raw, re.DOTALL)
        data = json.loads(match.group())
        # Validate forecast length
        if len(data.get("economic_forecast", [])) != 6:
            raise ValueError("Wrong forecast length")
        return data
    except Exception as e:
        print(f"  [economics_agent] parse error: {e}")
        return {
            "economic_forecast": _default_economic_forecast(escalation_pct),
            "industry_risk_projections": _default_risk_projections(escalation_pct),
            "summary": "Fallback estimates shown.",
        }

def run_simulation(
    region: str,
    industry: str,
    escalation_pct: int,
    scenario_description: str,
) -> dict:
    """
    Core simulation agent. Returns:
    {
        "conflict_spread": {
            "epicenter": int,   # 0-100
            "adjacent": int,
            "regional": int,
            "global": int,
        },
        "economic_forecast": [
            {"month": 1, "gdp_index": float, "supply_chain_index": float, "risk_index": float},
            ... x6 months
        ],
        "industry_risk_projections": {
            "gdp_impact_pct": float,          # e.g. -23.0
            "gdp_impact_usd_billion": float,  # e.g. -110
            "supply_chain_disruption_pct": float,
            "price_volatility_pct": float,
        },
        "escalation_label": str,   # "Low" | "Moderate Conflict" | "High Escalation" | "Critical"
        "forecast_period_months": int,
        "summary": str,
    }
    """

    print(f"\n{'='*60}")
    print(f"Running simulation: {region} / {industry} / {escalation_pct}%")
    print(f"Scenario: {scenario_description}")
    print(f"{'='*60}")

    # Step 1: Build grounded context from Firestore
    print("\n[Step 1] Building context from Firestore...")
    context = build_context(region, industry, escalation_pct)

    # Step 2: Escalation label
    if escalation_pct < 25:
        escalation_label = "Low"
    elif escalation_pct < 50:
        escalation_label = "Moderate Conflict"
    elif escalation_pct < 75:
        escalation_label = "High Escalation"
    else:
        escalation_label = "Critical"

    # Step 3: Run LLM simulation
    print("\n[Step 2] Running LLM simulation...")

    print("\n[Step 2a] Conflict spread agent...")
    conflict_spread = run_simulation_conflict_spread(
        region, industry, escalation_pct, scenario_description, context
    )

    print("\n[Step 2b] Economics agent...")
    economics = run_simulation_economics(
        region, industry, escalation_pct, scenario_description, context
    )

    # Step 4: Assemble result
    result = {
        "conflict_spread": conflict_spread,
        "economic_forecast": economics.get("economic_forecast", _default_economic_forecast(escalation_pct)),
        "industry_risk_projections": economics.get("industry_risk_projections", _default_risk_projections(escalation_pct)),
        "summary": economics.get("summary", ""),
    }

    # Step 5: Validate and fill
    result = _validate_result(result, escalation_pct, escalation_label)

    # Step 6: Attach metadata
    result["escalation_label"] = escalation_label
    result["forecast_period_months"] = 6
    result["input"] = {
        "region": region,
        "industry": industry,
        "escalation_pct": escalation_pct,
        "scenario_description": scenario_description,
    }

    print(f"\n  conflict_spread: {result['conflict_spread']}")
    print(f"  gdp_impact: {result['industry_risk_projections']['gdp_impact_pct']}%")
    print(f"  supply_chain_disruption: {result['industry_risk_projections']['supply_chain_disruption_pct']}%")
    print(f"  price_volatility: {result['industry_risk_projections']['price_volatility_pct']}%")

    return result


# ---------------- VALIDATION ----------------

def _validate_result(result: dict, escalation_pct: int, escalation_label: str) -> dict:
    """Clamp values to valid ranges and fill missing fields."""

    # conflict_spread
    if "conflict_spread" not in result or not isinstance(result["conflict_spread"], dict):
        result["conflict_spread"] = _default_conflict_spread(escalation_pct)
    else:
        cs = result["conflict_spread"]
        for k in ["epicenter", "adjacent", "regional", "global"]:
            try:
                cs[k] = max(0, min(100, int(cs.get(k, 0))))
            except:
                cs[k] = 0

    # economic_forecast — must have 6 entries
    if "economic_forecast" not in result or len(result.get("economic_forecast", [])) != 6:
        result["economic_forecast"] = _default_economic_forecast(escalation_pct)
    else:
        for entry in result["economic_forecast"]:
            for key in ["gdp_index", "supply_chain_index", "risk_index"]:
                try:
                    entry[key] = round(float(entry.get(key, 100)), 1)
                except:
                    entry[key] = 100.0

    # industry_risk_projections
    if "industry_risk_projections" not in result:
        result["industry_risk_projections"] = _default_risk_projections(escalation_pct)
    else:
        rp = result["industry_risk_projections"]
        try:
            rp["gdp_impact_pct"] = round(float(rp.get("gdp_impact_pct", 0)), 1)
            rp["gdp_impact_usd_billion"] = round(float(rp.get("gdp_impact_usd_billion", 0)), 1)
            rp["supply_chain_disruption_pct"] = round(float(rp.get("supply_chain_disruption_pct", 0)), 1)
            rp["price_volatility_pct"] = round(float(rp.get("price_volatility_pct", 0)), 1)
        except:
            result["industry_risk_projections"] = _default_risk_projections(escalation_pct)

    if "summary" not in result or not result["summary"]:
        result["summary"] = f"{escalation_label} scenario in the specified region with moderate economic disruption projected over 6 months."

    return result


# ---------------- FALLBACK DEFAULTS ----------------
# Used if LLM completely fails to parse

def _default_conflict_spread(esc: int) -> dict:
    return {
        "epicenter": esc,
        "adjacent": int(esc * 0.7),
        "regional": int(esc * 0.45),
        "global": int(esc * 0.25),
    }

def _default_economic_forecast(esc: int) -> list:
    factor = esc / 100
    return [
        {"month": m, "gdp_index": round(100 - (factor * 5 * m), 1),
         "supply_chain_index": round(100 - (factor * 4 * m), 1),
         "risk_index": round(20 + (factor * 6 * m), 1)}
        for m in range(1, 7)
    ]

def _default_risk_projections(esc: int) -> dict:
    factor = esc / 100
    return {
        "gdp_impact_pct": round(-factor * 30, 1),
        "gdp_impact_usd_billion": round(-factor * 200, 1),
        "supply_chain_disruption_pct": round(factor * 50, 1),
        "price_volatility_pct": round(factor * 60, 1),
    }

def _fallback_simulation(esc: int) -> dict:
    return {
        "conflict_spread": _default_conflict_spread(esc),
        "economic_forecast": _default_economic_forecast(esc),
        "industry_risk_projections": _default_risk_projections(esc),
        "summary": "Simulation could not be fully computed. Fallback estimates shown.",
    }


# ---------------- FIRESTORE SAVE (OPTIONAL) ----------------

def save_simulation(result: dict, simulation_id: str = None) -> str:
    """Save simulation result to Firestore. Returns the document ID."""
    from datetime import datetime

    result["created_at"] = datetime.utcnow().isoformat()

    if simulation_id:
        db.collection("simulations").document(simulation_id).set(result)
        return simulation_id
    else:
        ref = db.collection("simulations").add(result)
        doc_id = ref[1].id
        print(f"  [firestore] Saved simulation as: {doc_id}")
        return doc_id


# ---------------- ENTRY POINT ----------------

if __name__ == "__main__":

    # Example call matching your UI parameters
    result = run_simulation(
        region="Eastern Europe",
        industry="Energy",
        escalation_pct=50,
        scenario_description=(
            "Russia escalates attacks on Ukrainian energy infrastructure. "
            "NATO allies increase military aid. European gas supply disrupted "
            "with pipeline flows reduced by 60%."
        ),
    )

    print("\n--- FINAL RESULT ---")
    print(json.dumps(firestore_to_json_safe(result), indent=2))

    # Optionally save to Firestore
    # doc_id = save_simulation(result)
    # print(f"Saved as: {doc_id}")