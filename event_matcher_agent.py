import json
import firebase_admin
from firebase_admin import credentials, firestore
from langchain_ollama import ChatOllama

cred = credentials.Certificate("firebase-key.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

llm = ChatOllama(model="llama3.2", temperature=0)


def get_event_list():

    docs = db.collection("geopolitical_events").stream()

    events = []

    for d in docs:
        data = d.to_dict()
        events.append({
            "id": data["id"],
            "name": data["name"]
        })

    return events


def match_event(news_text):

    events = get_event_list()

    event_list = "\n".join(
        f"{e['id']} : {e['name']}" for e in events
    )

    prompt = f"""
Determine which geopolitical event this news belongs to.

Events:

{event_list}

Return JSON:

{{
"event_id":""
}}

News:
{news_text}
"""

    res = llm.invoke(prompt)

    try:
        return json.loads(res.content)["event_id"]
    except:
        return None


def process_events():

    news_docs = db.collection("news").stream()

    for doc in news_docs:

        news = doc.to_dict()

        text = news.get("title","") + " " + news.get("summary","")

        event_id = match_event(text)

        if not event_id:
            continue

        db.collection("event_updates").add({
            "event_id": event_id,
            "news_id": doc.id,
            "title": news.get("title"),
            "timestamp": firestore.SERVER_TIMESTAMP
        })

        print("Matched event:", event_id)


if __name__ == "__main__":
    process_events()