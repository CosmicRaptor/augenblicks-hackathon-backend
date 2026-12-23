import json
import firebase_admin
from firebase_admin import credentials, firestore

cred = credentials.Certificate("firebase-key.json")
firebase_admin.initialize_app(cred)

db = firestore.client()


def normalize_coordinates(coords):
    """
    Ensures coordinates are Firestore-safe:
    [
      {"lat":..,"lng":..}
    ]
    """

    normalized = []

    for c in coords:

        # Case 1: already correct format
        if isinstance(c, dict) and "lat" in c and "lng" in c:
            normalized.append(c)

        # Case 2: array format [lat,lng]
        elif isinstance(c, list) and len(c) == 2:
            normalized.append({
                "lat": c[0],
                "lng": c[1]
            })

        else:
            raise ValueError(f"Invalid coordinate format: {c}")

    return normalized


def upload_shipping_routes():

    print("\n📦 Uploading shipping routes...")

    with open("jsons/shipping_routes.json", "r") as f:
        routes = json.load(f)

    for route in routes:

        if "coordinates" in route:
            route["coordinates"] = normalize_coordinates(route["coordinates"])

        doc_id = route["id"]

        db.collection("shipping_routes").document(doc_id).set(route)

        print(f"✅ Uploaded shipping route: {doc_id}")


def upload_trade_chokepoints():

    print("\n📦 Uploading trade chokepoints...")

    with open("jsons/trade_chokepoints.json", "r") as f:
        chokepoints = json.load(f)

    for cp in chokepoints:

        doc_id = cp["id"]

        db.collection("trade_chokepoints").document(doc_id).set(cp)

        print(f"✅ Uploaded chokepoint: {doc_id}")


def upload_logistics_hubs():

    print("\n📦 Uploading logistics hubs...")

    with open("jsons/logistics_hubs.json", "r") as f:
        hubs = json.load(f)

    for hub in hubs:

        doc_id = hub["id"]

        db.collection("logistics_hubs").document(doc_id).set(hub)

        print(f"✅ Uploaded hub: {doc_id}")


def main():

    upload_shipping_routes()
    upload_trade_chokepoints()
    upload_logistics_hubs()

    print("\n🚀 Logistics dataset upload complete")


if __name__ == "__main__":
    main()