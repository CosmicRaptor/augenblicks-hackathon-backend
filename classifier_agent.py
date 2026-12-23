import json
import firebase_admin
from firebase_admin import credentials, firestore

# ---------------- FIREBASE INIT ----------------
cred = credentials.Certificate("firebase-key.json")
firebase_admin.initialize_app(cred)
db = firestore.client()

# ---------------- LANGCHAIN TOOLS ----------------
from langchain_core.tools import tool

@tool
def fetch_dependencies(system_id: str) -> list:
    """Return downstream dependencies of a system by its ID."""
    docs = db.collection("dependencies").where("from", "==", system_id).stream()
    return [d.to_dict()["to"] for d in docs]

# ---------------- OLLAMA MODEL ----------------
from langchain_ollama import ChatOllama

llm = ChatOllama(model="llama3.2", temperature=0)

# ---------------- HELPERS ----------------
def extract_json(text: str) -> dict:
    clean = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    return json.loads(clean)

def build_news_text(article: dict) -> str:
    parts = [
        article.get("title", ""),
        article.get("summary", ""),
        " ".join(article.get("talking_points", [])),
    ]
    return " ".join(p for p in parts if p)

def get_all_system_ids() -> list[str]:
    docs = db.collection("systems").stream()
    return [d.to_dict()["id"] for d in docs]

def get_all_geopolitical_events() -> dict[str, str]:
    """Returns {id: name} for all geopolitical_events docs."""
    docs = db.collection("geopolitical_events").stream()
    return {d.id: d.to_dict().get("name", d.id) for d in docs}

# ---------------- PROCESS NEWS ----------------
CATEGORIES = ["World", "Business", "Defense", "Diplomacy", "Economy"]

def process_news():
    valid_systems = get_all_system_ids()
    geopolitical_events = get_all_geopolitical_events()

    systems_list_str = "\n".join(f"- {s}" for s in valid_systems)
    conflicts_list_str = "\n".join(f"- {id} ({name})" for id, name in geopolitical_events.items())

    from langgraph.prebuilt import create_react_agent

    SYSTEM_PROMPT = f"""
You are a geopolitical intelligence analyst.
Extract ONE structured geopolitical event from the news.

You may use the fetch_dependencies tool to explore how systems relate to each other.

IMPORTANT: The "affected_systems" field MUST only contain IDs from this exact list:
{systems_list_str}

IMPORTANT: The "related_conflict_id" field MUST be the ID of the most relevant conflict
from the list below, or null if none are a clear match:
{conflicts_list_str}

Do NOT invent system names or conflict IDs. Only use values exactly as they appear above.

Return ONLY valid JSON with no extra text, no markdown, no backticks.
Format:
{{
  "title": "",
  "event_type": "",
  "countries": [],
  "affected_systems": [],
  "industries": [],
  "risk_level": "low|medium|high|critical",
  "related_conflict_id": null
}}
"""

    agent = create_react_agent(
        model=llm,
        tools=[fetch_dependencies],
        prompt=SYSTEM_PROMPT,
    )

    doc = db.collection("news").document("latest").get()
    if not doc.exists:
        print("No 'latest' document found in news collection.")
        return

    news_doc_id = doc.id
    data = doc.to_dict()

    for category in CATEGORIES:
        articles = data.get(category, [])
        if not articles:
            print(f"No articles found for category: {category}")
            continue

        for i, article in enumerate(articles):
            title = article.get("title", "(untitled)")
            print(f"\nProcessing [{category}]: {title}")

            news_text = build_news_text(article)

            try:
                result = agent.invoke({
                    "messages": [("human", news_text)]
                })
                raw_output = result["messages"][-1].content
                print("Agent raw output:", raw_output)
                event = extract_json(raw_output)

            except Exception as e:
                print("Agent failed to parse event:", e)
                continue

            # Validate affected_systems
            event["affected_systems"] = [
                s for s in event.get("affected_systems", [])
                if s in valid_systems
            ]

            # Validate related_conflict_id
            conflict_id = event.get("related_conflict_id")
            if conflict_id and conflict_id not in geopolitical_events:
                print(f"Invalid conflict ID '{conflict_id}' — setting to null")
                event["related_conflict_id"] = None

            # Prevent duplicates
            existing = (
                db.collection("events")
                .where("title", "==", event["title"])
                .limit(1)
                .stream()
            )
            if list(existing):
                print("Duplicate event skipped")
                continue

            event["source_news_id"] = news_doc_id
            event["source_category"] = category
            event["source_article_index"] = i
            event["source_title"] = title

            db.collection("events").add(event)
            print("Event stored:", event["title"], "| conflict:", event.get("related_conflict_id"))

# ---------------- RUN ----------------
if __name__ == "__main__":
    process_news()