import requests
import json
import firebase_admin
from firebase_admin import credentials, firestore

cred = credentials.Certificate("firebase-key.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

url = "https://kite.kagi.com/api/batches/latest/categories?lang=default"
BASE_URL = "https://kite.kagi.com/api/batches/latest/categories"
LIMIT = 12

required_categories = ["World", "Business", "Defense", "Diplomacy", "Economy"]

headers = {
    "Accept": "application/json"
}

response = requests.get(url, headers=headers)
data = response.json()

category_ids = {}

for category in data["categories"]:
    name = category["categoryName"]

    if name in required_categories:
        category_ids[name] = category["id"]

print(category_ids)

all_news = {}

for category, cat_id in category_ids.items():

    url = f"{BASE_URL}/{cat_id}/stories?limit={LIMIT}&lang=default"

    response = requests.get(url, headers=headers)
    data = response.json()

    stories = data.get("stories", [])

    extracted = []

    for story in stories:
        extracted.append({
            "title": story.get("title"),
            "summary": story.get("short_summary"),
            "talking_points": story.get("talking_points"),
            "perspectives": story.get("perspectives"),
            "timeline": story.get("timeline"),
            "category": category,
            "image_url": story.get("primary_image").get("url") if story.get("primary_image") else None,
            "sources": story.get("articles")
        })

    all_news[category] = extracted


print(json.dumps(all_news, indent=2))
db.collection("news").document("latest").set(all_news)
print("News data uploaded to Firestore.")