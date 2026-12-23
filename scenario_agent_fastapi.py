import json
import os
import re
import firebase_admin
from firebase_admin import credentials, firestore
from langchain_ollama import ChatOllama
from datetime import datetime
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent
from langchain_core.messages import HumanMessage, AIMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import requests

# ---------------- FIREBASE & MODEL INIT ----------------

cred = credentials.Certificate("firebase-key.json")
if not firebase_admin._apps:
    firebase_admin.initialize_app(cred)

db = firestore.client()
llm = ChatOllama(model="mistral-nemo", temperature=0)

app = FastAPI()

# Allow frontend to connect
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], 
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------- PYDANTIC MODELS ----------------

class SimulationRequest(BaseModel):
    region: str
    industry: str
    escalation_pct: int
    scenario_description: str

# ---------------- UTILITIES (Your Existing Logic) ----------------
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

# ---------------- API ENDPOINT ----------------

@app.post("/api/simulate")
async def run_simulation_endpoint(req: SimulationRequest):
    """
    Streams the simulation thinking process and returns the final Firebase Document ID.
    Uses Server-Sent Events (SSE).
    """
    
    async def event_generator():
        # Helper to format SSE strings
        def make_event(step: str, data: dict):
            payload = {"step": step, **data}
            return f"data: {json.dumps(payload)}\n\n"

        yield make_event("status", {"message": "Initializing simulation..."})
        
        # 1. Build Context
        yield make_event("status", {"message": f"Fetching Firestore context for {req.region} / {req.industry}..."})
        context = build_context(req.region, req.industry, req.escalation_pct)
        
        escalation_label = "Low" if req.escalation_pct < 25 else "Moderate Conflict" if req.escalation_pct < 50 else "High Escalation" if req.escalation_pct < 75 else "Critical"

        # 2. Run Conflict Simulation
        yield make_event("status", {"message": "Running Conflict Spread Analysis..."})
        conflict_raw = run_simulation_conflict_spread(
            req.region, req.industry, req.escalation_pct, req.scenario_description, context
        )
        conflict_data = conflict_raw if isinstance(conflict_raw, dict) else _default_conflict_spread(req.escalation_pct)
        yield make_event("stream_conflict", {"data": conflict_data})

        # 3. Run Economic Forecast
        yield make_event("status", {"message": "Running Economic Forecast Analysis..."})
        econ_raw = run_simulation_economics(
            req.region, req.industry, req.escalation_pct, req.scenario_description, context
        )
        yield make_event("stream_economics", {"data": econ_raw})
            
        econ_data = econ_raw if isinstance(econ_raw, dict) else {
            "economic_forecast": _default_economic_forecast(req.escalation_pct),
            "industry_risk_projections": _default_risk_projections(req.escalation_pct),
            "summary": "Fallback estimates shown.",
        }

        # 4. Assemble and Save
        yield make_event("status", {"message": "Assembling results and saving to Firestore..."})
        
        final_result = {
            "conflict_spread": conflict_data,
            "economic_forecast": econ_data.get("economic_forecast", _default_economic_forecast(req.escalation_pct)),
            "industry_risk_projections": econ_data.get("industry_risk_projections", _default_risk_projections(req.escalation_pct)),
            "summary": econ_data.get("summary", ""),
            "escalation_label": escalation_label,
            "forecast_period_months": 6,
            "input": req.dict(),
            "created_at": datetime.utcnow().isoformat()
        }

        # Save to Firebase
        ref = db.collection("simulations").add(final_result)
        doc_id = ref[1].id
        
        # 5. Send final completion event with the ID
        yield make_event("complete", {"message": "Simulation finished.", "doc_id": doc_id})

    return StreamingResponse(event_generator(), media_type="text/event-stream")

# Run with: uvicorn main:app --reload

@tool
def search_latest_news(category: str = None) -> str:
    """
    ALWAYS call this for: news, current events, stock markets, business updates,
    economy questions, or anything the user asks about 'what is happening lately'.
    Category examples: 'Business', 'Politics', 'Markets', 'Technology'.
    """
    print(f"  [tool] search_latest_news called with category: {category}")
    doc = db.collection("news").document("latest").get()
    
    if not doc.exists:
        return "No news currently available."
    
    data = doc.to_dict()
    results = []
    
    for cat, items in data.items():
        if category and cat.lower() not in category.lower():
            continue
            
        if isinstance(items, list):
            for item in items:
                summary = item.get("summary", "No summary provided.")
                results.append(f"Category: {cat}\nSummary: {summary}\n")
                
    return "\n---\n".join(results) if results else "No matching news found."

@tool
def get_geopolitical_events(region: str = "") -> str:
    """
    Call this for: wars, military conflicts, sanctions, territorial disputes,
    or risk analysis tied to a specific region like 'Middle East' or 'Eastern Europe'.
    Do NOT use this for general news or market questions.
    """
    print(f"  [tool] get_geopolitical_events called with region: {region}")
    events = get_collection("geopolitical_events")
    
    if region:
        events = [e for e in events if region.lower() in str(e).lower()]
        
    if not events:
        return "No geopolitical events found for this region."
        
    results = []
    for e in events[:5]: # Limit to top 5
        results.append(f"Event: {e.get('name')}\nStatus: {e.get('status')}\nDescription: {e.get('description')}")
        
    return "\n\n".join(results)

@tool
def search_world_news(query: str, max_articles: int = 5) -> str:
    """
    ALWAYS call this for: current news, recent events, what is happening right now,
    stock markets, business updates, commodity prices, shipping news, or any question
    about recent developments. Pass a specific search query like 'Strait of Hormuz LNG 2024'.
    """
    print(f"  [tool] search_world_news called with query: {query}")
    
    NEWSAPI_KEY = os.getenv("NEWSAPI_KEY", "")
    url = "https://newsapi.org/v2/everything"
    params = {
        "q": query,
        "sortBy": "relevancy",
        "pageSize": max_articles,
        "language": "en",
        "apiKey": NEWSAPI_KEY,
    }

    try:
        r = requests.get(url, params=params, timeout=10)
        r.raise_for_status()
        data = r.json()

        articles = data.get("articles", [])
        if not articles:
            return "No news articles found for this query."

        results = []
        for a in articles:
            results.append(
                f"Source: {a.get('source', {}).get('name', 'Unknown')}\n"
                f"Published: {a.get('publishedAt', '')}\n"
                f"Title: {a.get('title', '')}\n"
                f"Summary: {a.get('description', '')}\n"
                f"URL: {a.get('url', '')}"
            )

        return "\n\n---\n\n".join(results)

    except Exception as e:
        print(f"  [tool] search_world_news error: {e}")
        return f"Failed to fetch news: {str(e)}"

class ChatMessage(BaseModel):
    role: str # "user" or "assistant"
    content: str

class ChatRequest(BaseModel):
    message: str
    history: list[ChatMessage] = []

@app.post("/api/chat")
async def chat_endpoint(req: ChatRequest):
    """
    Conversational chatbot endpoint using LangGraph.
    """
    tools = [search_world_news, search_latest_news, get_geopolitical_events]
    
    system_prompt = (
        "You are an advanced geopolitical and economic risk analysis AI. "
        "ALWAYS use tools before answering. Follow these rules strictly:\n\n"
        "- For ANY question about current events, news, markets, or recent developments: "
        "call search_world_news with a specific search query.\n"
        "- For questions about ongoing conflicts, wars, or military escalations tied to a region: "
        "call get_geopolitical_events.\n"
        "- For categorized news summaries from the internal database: "
        "call search_latest_news.\n"
        "- You may call multiple tools if the question spans several topics.\n"
        "- NEVER answer factual questions from memory. Always verify with tools first.\n"
        "- Always cite the source name and URL when referencing news articles."
    )
    
    llm_with_tools = llm.bind_tools(tools)
    agent_executor = create_react_agent(llm_with_tools, tools, prompt=system_prompt)

    # 2. Format History
    chat_history = []
    for msg in req.history:
        if msg.role == "user":
            chat_history.append(HumanMessage(content=msg.content))
        else:
            chat_history.append(AIMessage(content=msg.content))
            
    # Append the new user message
    chat_history.append(HumanMessage(content=req.message))

    # 3. Stream Generator
    async def chat_generator():
        def make_event(step: str, data: dict):
            return f"data: {json.dumps({'step': step, **data})}\n\n"

        yield make_event("status", {"message": "Agent is thinking..."})
        routing_hint = HumanMessage(
        content=f"[SYSTEM REMINDER] For this message, decide which tool to call first: "
            f"search_latest_news (for news/markets) or get_geopolitical_events (for conflicts/regions). "
            f"Then answer: {req.message}"
)
        effective_history = chat_history[:-1] + [routing_hint]

        # LangGraph expects the input state to be a dictionary with a "messages" key
        async for event in agent_executor.astream_events(
            {"messages": effective_history},
            version="v2"
        ):
            kind = event["event"]

            if kind == "on_tool_start":
                tool_name = event["name"]
                yield make_event("tool_call", {"message": f"Querying database: {tool_name}..."})
            
            elif kind == "on_tool_end":
                yield make_event("tool_result", {"message": "Finished querying database."})
            
            elif kind == "on_chat_model_stream":
                chunk = event["data"]["chunk"]
                if not chunk.tool_calls and chunk.content:
                    print(f"  [chat_agent] Streaming chunk: {repr(chunk.content)}")
                    yield make_event("stream_text", {"text": chunk.content})

        yield make_event("complete", {"message": "Done"})

    return StreamingResponse(chat_generator(), media_type="text/event-stream")