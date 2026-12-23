import json
import requests
import firebase_admin
from firebase_admin import credentials, firestore
from datetime import datetime

from langchain_ollama import ChatOllama

# ---------------- FIREBASE INIT ----------------

cred = credentials.Certificate("firebase-key.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

# ---------------- OLLAMA MODEL ----------------

llm = ChatOllama(
    model="llama3.2",
    temperature=0
)

# ---------------- SUBREDDITS ----------------

SUBREDDITS = [
    "worldnews",
    "geopolitics",
    "economics",
    "energy",
    "supplychain",
    "stocks"
]

# ---------------- HELPERS ----------------

def extract_json(text: str):

    clean = (
        text.strip()
        .removeprefix("```json")
        .removeprefix("```")
        .removesuffix("```")
        .strip()
    )

    return json.loads(clean)


def fetch_reddit_posts(subreddit):

    url = f"https://www.reddit.com/r/{subreddit}/hot/.json"

    headers = {
        "User-Agent": "conflict-intelligence"
    }

    r = requests.get(url, headers=headers)

    posts = []

    if r.status_code != 200:
        print(f"Failed to fetch r/{subreddit}")
        return posts

    data = r.json()

    for child in data["data"]["children"]:

        post = child["data"]

        posts.append({
            "title": post["title"],
            "text": post.get("selftext", ""),
            "score": post["ups"],
            "subreddit": subreddit,
            "url": "https://reddit.com" + post["permalink"]
        })

    return posts


def fetch_all_posts():

    all_posts = []

    for sub in SUBREDDITS:

        print(f"Fetching r/{sub}")

        posts = fetch_reddit_posts(sub)

        all_posts.extend(posts)

    return all_posts


def get_geopolitical_events():

    docs = db.collection("geopolitical_events").stream()

    events = []

    for d in docs:

        data = d.to_dict()

        events.append({
            "id": data["id"],
            "name": data["name"]
        })

    return events


def extract_narrative(post_text, events):

    event_list = "\n".join(
        f"{e['id']} : {e['name']}" for e in events
    )

    prompt = f"""
Analyze the following Reddit discussion.

Identify the dominant geopolitical narrative claim.

Map it to ONE of the following geopolitical events.

Events:

{event_list}

Return ONLY JSON.

Format:

{{
  "event_id": "",
  "narrative": "",
  "topic": "",
  "sentiment": "fear|neutral|optimism"
}}

Post:

{post_text}
"""

    response = llm.invoke(prompt)

    try:

        return extract_json(response.content)

    except Exception as e:

        print("Failed to parse narrative:", e)
        return None


# ---------------- MAIN PIPELINE ----------------

def process_narratives():

    print("Loading geopolitical events...")

    events = get_geopolitical_events()

    print(f"{len(events)} events loaded")

    print("Fetching Reddit posts...")

    posts = fetch_all_posts()

    print(f"{len(posts)} posts collected")

    for post in posts:

        text = post["title"] + " " + post["text"]

        print("\nProcessing:", post["title"])

        narrative = extract_narrative(text, events)

        if not narrative:
            continue

        # prevent duplicates

        existing = (
            db.collection("narratives")
            .where("narrative", "==", narrative["narrative"])
            .limit(1)
            .stream()
        )

        if list(existing):
            print("Duplicate narrative skipped")
            continue

        db.collection("narratives").add({

            "event_id": narrative["event_id"],
            "narrative": narrative["narrative"],
            "topic": narrative["topic"],
            "sentiment": narrative["sentiment"],

            "source": "reddit",
            "subreddit": post["subreddit"],
            "score": post["score"],
            "url": post["url"],

            "timestamp": firestore.SERVER_TIMESTAMP
        })

        print("Stored narrative:", narrative["narrative"])


# ---------------- RUN ----------------

if __name__ == "__main__":
    process_narratives()