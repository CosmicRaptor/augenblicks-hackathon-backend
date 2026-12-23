import json
import os
import re
import time
import requests
import firebase_admin
from firebase_admin import credentials, firestore
from langchain_ollama import ChatOllama
from datetime import datetime

# ---------------- FIREBASE INIT ----------------

cred = credentials.Certificate("firebase-key.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

# ---------------- MODEL ----------------

llm = ChatOllama(
    model="llama3.2",
    temperature=0
)

# ---------------- NEWS FETCHER TOOL ----------------

NEWSAPI_KEY = os.getenv("NEWSAPI_KEY", "")  # https://newsapi.org — set NEWSAPI_KEY env var

def fetch_news(query: str, max_articles: int = 5) -> list[dict]:
    """Fetch news articles from NewsAPI for a given query."""
    print(f"  [news_tool] Searching: '{query}'")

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

        articles = []
        for a in data.get("articles", []):
            articles.append({
                "title": a.get("title", ""),
                "description": a.get("description", ""),
                "content": a.get("content", ""),
                "url": a.get("url", ""),
                "published_at": a.get("publishedAt", ""),
                "source": a.get("source", {}).get("name", ""),
            })

        print(f"  [news_tool] Found {len(articles)} articles")
        return articles

    except Exception as e:
        print(f"  [news_tool] Error: {e}")
        return []


# ---------------- SEARCH QUERY AGENT ----------------

def generate_search_queries(event_name: str, event_description: str) -> list[str]:
    """Ask LLM to generate targeted search queries for the event."""

    prompt = f"""
You are a research assistant. Generate 3 search queries to find news articles about this geopolitical event:

Event: {event_name}
Description: {event_description}

Return ONLY a JSON object like:
{{"queries": ["query 1", "query 2", "query 3"]}}

Make queries specific, varied, and likely to return relevant news.
"""

    response = llm.invoke(prompt)

    try:
        match = re.search(r'\{.*?\}', response.content, re.DOTALL)
        if match:
            data = json.loads(match.group())
            queries = data.get("queries", [])
            print(f"  [query_agent] Generated queries: {queries}")
            return queries
    except Exception as e:
        print(f"  [query_agent] Error: {e}")

    # Fallback
    return [event_name]


# ---------------- SYNTHESIS AGENT ----------------

def synthesize_event_data(event_name: str, event_description: str, articles: list[dict]) -> dict:
    """
    Given collected articles, synthesize structured event data:
    - date_of_event
    - timeline (list of {date, description})
    - impact_overview (string)
    - radar_data (dict of dimension -> score 0-100)
    """

    # Build article context string
    article_context = ""
    for i, a in enumerate(articles):
        article_context += f"""
--- Article {i+1} ---
Source: {a['source']}
Published: {a['published_at']}
Title: {a['title']}
Summary: {a['description']}
Content: {a['content'][:500] if a['content'] else ''}
"""

    prompt = f"""
You are a geopolitical analyst. Based on the following news articles, produce structured data about this event.

EVENT: {event_name}
DESCRIPTION: {event_description}

NEWS ARTICLES:
{article_context}

Produce a JSON object with this exact structure:

{{
  "date_of_event": "YYYY-MM-DD or approximate like '2024-Q3' if exact date unknown",
  "timeline": [
    {{"date": "YYYY-MM-DD", "description": "What happened"}},
    {{"date": "YYYY-MM-DD", "description": "What happened next"}},
    ...
  ],
  "impact_overview": "2-3 paragraph overview of the geopolitical, economic and humanitarian impact of this event",
  "radar_data": {{
    "economic_impact": 0,
    "military_escalation": 0,
    "humanitarian_crisis": 0,
    "energy_security": 0,
    "regional_stability": 0,
    "global_trade_disruption": 0
  }}
}}

radar_data values are integers from 0 to 100 representing severity/impact level.
timeline should have at least 3 entries ordered chronologically.
Return ONLY the JSON object, no explanation.
"""

    response = llm.invoke(prompt)
    print(f"  [synthesis_agent] Raw response length: {len(response.content)}")

    try:
        # Strip markdown fences
        clean = response.content.replace("```json", "").replace("```", "").strip()

        # Extract JSON object
        match = re.search(r'\{.*\}', clean, re.DOTALL)
        if not match:
            print("  [synthesis_agent] No JSON found")
            return {}

        data = json.loads(match.group())
        print(f"  [synthesis_agent] Synthesized: date={data.get('date_of_event')}, timeline_entries={len(data.get('timeline', []))}")
        return data

    except Exception as e:
        print(f"  [synthesis_agent] Parse error: {e}")
        print(f"  [synthesis_agent] Raw: {response.content[:300]}")
        return {}


# ---------------- VALIDATION AGENT ----------------

def validate_and_fill(event_name: str, data: dict) -> dict:
    """Light validation — fill missing fields with sensible defaults."""

    if "date_of_event" not in data or not data["date_of_event"]:
        data["date_of_event"] = "unknown"

    if "timeline" not in data or not isinstance(data["timeline"], list):
        data["timeline"] = []

    if "impact_overview" not in data or not data["impact_overview"]:
        data["impact_overview"] = f"No impact overview available for {event_name}."

    # Validate radar data keys and clamp values to 0-100
    radar_keys = [
        "economic_impact",
        "military_escalation",
        "humanitarian_crisis",
        "energy_security",
        "regional_stability",
        "global_trade_disruption",
    ]
    if "radar_data" not in data or not isinstance(data["radar_data"], dict):
        data["radar_data"] = {k: 0 for k in radar_keys}
    else:
        for k in radar_keys:
            val = data["radar_data"].get(k, 0)
            try:
                data["radar_data"][k] = max(0, min(100, int(val)))
            except:
                data["radar_data"][k] = 0

    # Validate timeline entries
    clean_timeline = []
    for entry in data["timeline"]:
        if isinstance(entry, dict) and "date" in entry and "description" in entry:
            clean_timeline.append({
                "date": str(entry["date"]),
                "description": str(entry["description"]),
            })
    data["timeline"] = clean_timeline

    return data


# ---------------- MAIN AGENT ORCHESTRATOR ----------------

def enrich_event(event_id: str, event_doc: dict) -> bool:
    """
    Full pipeline for a single geopolitical event:
    1. Generate search queries
    2. Fetch news articles
    3. Synthesize structured data
    4. Validate
    5. Upload to Firestore
    """

    event_name = event_doc.get("name", event_id)
    event_description = event_doc.get("description", "")

    print(f"\n{'='*60}")
    print(f"Enriching event: {event_name}")
    print(f"{'='*60}")

    # Step 1: Generate search queries
    queries = generate_search_queries(event_name, event_description)

    # Step 2: Fetch news for each query, deduplicate by URL
    all_articles = []
    seen_urls = set()

    for query in queries:
        articles = fetch_news(query, max_articles=5)
        for a in articles:
            if a["url"] not in seen_urls:
                seen_urls.add(a["url"])
                all_articles.append(a)
        time.sleep(0.3)  # be polite to the API

    print(f"  Total unique articles collected: {len(all_articles)}")

    if not all_articles:
        print("  No articles found, skipping event")
        return False

    # Step 3: Synthesize
    data = synthesize_event_data(event_name, event_description, all_articles)

    if not data:
        print("  Synthesis failed, skipping event")
        return False

    # Step 4: Validate
    data = validate_and_fill(event_name, data)

    # Step 5: Upload to Firestore
    update_payload = {
        "date_of_event": data["date_of_event"],
        "timeline": data["timeline"],
        "impact_overview": data["impact_overview"],
        "radar_data": data["radar_data"],
        "enriched_at": datetime.utcnow().isoformat(),
        "source_articles": [
            {"title": a["title"], "url": a["url"], "source": a["source"]}
            for a in all_articles[:10]  # store refs, not full content
        ],
    }

    db.collection("geopolitical_events").document(event_id).update(update_payload)
    print(f"  Uploaded to Firestore: {event_id}")
    print(f"  date_of_event: {data['date_of_event']}")
    print(f"  timeline entries: {len(data['timeline'])}")
    print(f"  radar_data: {data['radar_data']}")

    return True


# ---------------- RUNNER ----------------

def enrich_all_events(force_re_enrich: bool = False):
    """
    Fetch all geopolitical_events from Firestore and enrich any
    that haven't been enriched yet (or all if force_re_enrich=True).
    """

    print("Loading geopolitical events...")
    events = list(db.collection("geopolitical_events").stream())
    print(f"Found {len(events)} events")

    enriched = 0
    skipped = 0
    failed = 0

    for doc in events:
        data = doc.to_dict()

        # Skip already enriched unless forced
        if not force_re_enrich and "enriched_at" in data:
            print(f"Skipping already enriched: {data.get('name', doc.id)}")
            skipped += 1
            continue

        success = enrich_event(doc.id, data)

        if success:
            enriched += 1
        else:
            failed += 1

        # Avoid hammering NewsAPI rate limits (100 req/day on free tier)
        time.sleep(1)

    print(f"\n{'='*60}")
    print(f"Done. Enriched: {enriched} | Skipped: {skipped} | Failed: {failed}")


# ---------------- ENTRY POINT ----------------

if __name__ == "__main__":
    # Set force_re_enrich=True to re-process already enriched events
    enrich_all_events(force_re_enrich=False)