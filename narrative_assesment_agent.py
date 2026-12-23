import json
import firebase_admin
from firebase_admin import credentials, firestore
from langchain_ollama import ChatOllama

# ---------------- FIREBASE INIT ----------------

cred = credentials.Certificate("firebase-key.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

# ---------------- MODEL ----------------

llm = ChatOllama(
    model="llama3.2",
    temperature=0
)

# ---------------- SYSTEM HELPERS ----------------

_systems = None
_indicators = None

def get_systems():
    global _systems
    if _systems is None:
        docs = db.collection("systems").stream()
        _systems = [d.to_dict()["id"] for d in docs]
        print(f"Loaded {len(_systems)} systems")
    return _systems

def get_all_indicators():
    global _indicators
    if _indicators is None:
        docs = db.collection("commodity_prices").stream()
        _indicators = [d.id for d in docs]
        print(f"Loaded {len(_indicators)} indicators")
    return _indicators


_dependencies = None

def get_dependencies(system_id):
    global _dependencies
    if _dependencies is None:
        docs = db.collection("dependencies").stream()
        _dependencies = {}
        for d in docs:
            data = d.to_dict()
            src = data["from"]
            if src not in _dependencies:
                _dependencies[src] = []
            _dependencies[src].append(data["to"])
        print(f"Loaded dependencies for {len(_dependencies)} systems")
    return _dependencies.get(system_id, [])

def get_latest_price(indicator_id):

    prices = []

    docs = (
        db.collection("commodity_prices")
        .document(indicator_id)
        .collection("prices")
        .stream()
    )

    for d in docs:
        prices.append(d.to_dict())

    prices.sort(key=lambda x: (x["year"], x["month"]))

    if len(prices) < 2:
        return None

    latest = prices[-1]
    previous = prices[-2]

    change = ((latest["value"] - previous["value"]) / previous["value"]) * 100
    print(f"Price change for {indicator_id}: {change:.2f}%")

    return {
        "latest": latest["value"],
        "previous": previous["value"],
        "change": change
    }


# ---------------- SYSTEM SELECTION ----------------

import re

def detect_systems(narrative):
    systems = get_systems()

    prompt = f"""
A geopolitical narrative claim exists:

"{narrative}"

Select which of these global systems are affected:
{systems}

Respond with ONLY a JSON object like this example:
{{"systems": ["oil_supply", "energy_prices"]}}

If none are affected, respond with:
{{"systems": []}}

Do not explain. Do not add text. Only output the JSON object.
"""

    response = llm.invoke(prompt)

    print("--- LLM RAW RESPONSE ---")
    print(repr(response.content))
    print("--- END RESPONSE ---")

    try:
        content = response.content.strip()

        # Handle if model returns a bare list instead of object
        if content.startswith("["):
            parsed = json.loads(content)
            return parsed if isinstance(parsed, list) else []

        # Normal object path
        match = re.search(r'\{.*?\}', content, re.DOTALL)
        if not match:
            print("No JSON found in response:", content)
            return []

        data = json.loads(match.group())
        result = data.get("systems", [])
        print("Detected systems:", result)
        return result

    except Exception as e:
        print("JSON parse error:", e)
        print("Raw response:", response.content)
        return []


# ---------------- INDICATOR MATCH ----------------

# Keyword map from system names to indicator keywords
SYSTEM_INDICATOR_KEYWORDS = {
    "oil_supply": ["crude", "oil", "brent", "wti", "dubai"],
    "energy_prices": ["energy", "crude", "oil", "gas", "coal"],
    "gas_pipeline_network": ["natural_gas", "lng"],
    "lng_supply": ["lng", "natural_gas"],
    "wheat_supply": ["wheat"],
    "corn_supply": ["corn"],
    "rice_supply": ["rice"],
    "fertilizer_production": ["fertilizer", "urea", "diammonium", "potassium"],
    "semiconductor_supply": ["silicon"],
    "rare_earth_supply": ["rare_earth"],
    "steel_production": ["iron_ore"],
    "battery_supply": ["lithium", "cobalt", "nickel"],
    "food_prices": ["food", "cereal", "agriculture"],
    "commodity_prices": ["all_index", "non_fuel"],
    "inflation": ["all_index", "food_index"],
    "public_sentiment": ["all_index"],
    "media_narratives": ["all_index"],
    "defense_spending": ["all_index"],
    "trade_routes": ["all_index"],
    "shipping_routes": ["all_index"],
    "container_shipping": ["all_index"],
}

def filter_indicators_for_chain(system_chain, indicators):
    keywords = set()
    for system in system_chain:
        for kw in SYSTEM_INDICATOR_KEYWORDS.get(system, []):
            keywords.add(kw)

    if not keywords:
        return indicators[:30]  # fallback: just limit the list

    filtered = [i for i in indicators if any(kw in i for kw in keywords)]
    print("Filtered indicators:", filtered)
    return filtered if filtered else indicators[:30]


def choose_indicator(system_chain):
    indicators = get_all_indicators()
    filtered = filter_indicators_for_chain(system_chain, indicators)

    prompt = f"""
Given this system impact chain:
{system_chain}

Choose the single most relevant economic indicator from this list:
{filtered}

Example response: apsp_crude_oil_bbl_us_dollars_per_barrel_unit_prices_2016_100_us_dollars_monthly

Return ONLY the indicator ID exactly as it appears in the list. No explanation. No extra text.
"""

    response = llm.invoke(prompt)
    raw = response.content.strip()

    print("--- INDICATOR RAW RESPONSE ---")
    print(repr(raw))
    print("--- END RESPONSE ---")

    if raw in indicators:
        print("Indicator (exact match):", raw)
        return raw

    for indicator in filtered:
        if indicator in raw:
            print("Indicator (substring match):", indicator)
            return indicator

    words = re.split(r'[\s\n,]+', raw)
    for word in words:
        word = word.strip()
        if len(word) > 10:
            for indicator in filtered:
                if word in indicator or indicator.startswith(word):
                    print("Indicator (fuzzy match):", indicator)
                    return indicator

    print("No indicator matched. Raw response was:", repr(raw))
    return None

# ---------------- MAIN ENGINE ----------------

def assess_narratives():

    narratives = db.collection("narratives").stream()

    for n in narratives:

        doc = n.to_dict()

        if "reality_assessment" in doc:
            continue

        narrative = doc["narrative"]

        print("\nAnalyzing narrative:", narrative)

        # Step 1: detect affected systems

        systems = detect_systems(narrative)

        if not systems:
            print("No systems detected")
            continue

        # Step 2: follow dependencies

        system_chain = []

        for s in systems:

            system_chain.append(s)

            deps = get_dependencies(s)

            system_chain.extend(deps)

        print("System chain:", system_chain)

        # Step 3: choose indicator

        indicator = choose_indicator(system_chain)

        if not indicator:
            print("No indicator chosen")
            continue

        # Step 4: fetch price data

        price_data = get_latest_price(indicator)

        if not price_data:
            continue

        change = price_data["change"]

        if abs(change) < 1:
            assessment = "not_supported"
        elif abs(change) < 5:
            assessment = "partially_supported"
        else:
            assessment = "supported"

        # Step 5: update narrative document

        db.collection("narratives").document(n.id).update({

            "affected_systems": systems,
            "system_chain": system_chain,

            "reality_indicator": indicator,
            "indicator_latest": price_data["latest"],
            "indicator_previous": price_data["previous"],
            "indicator_change_percent": change,

            "reality_assessment": assessment

        })

        print("Assessment:", assessment)


# ---------------- RUN ----------------

if __name__ == "__main__":

    assess_narratives()