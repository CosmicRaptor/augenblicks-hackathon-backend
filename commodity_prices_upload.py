import pandas as pd
import re
import firebase_admin
from firebase_admin import credentials, firestore

import re

def make_safe_id(text):
    text = text.lower()
    text = re.sub(r"[^\w]+", "_", text)   # replace all non-alphanumeric
    return text.strip("_")

# ---------- FIREBASE INIT ----------

cred = credentials.Certificate("firebase-key.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

# ---------- LOAD CSV ----------

df = pd.read_csv("commodities.csv")

# ---------- FIND MONTHLY COLUMNS ----------

monthly_cols = [c for c in df.columns if re.match(r"\d{4}-M\d{2}", c)]

print("Monthly columns:", monthly_cols)

# ---------- PROCESS ROWS ----------

for _, row in df.iterrows():

    indicator = row["INDICATOR"]
    transformation = row["DATA_TRANSFORMATION"]
    frequency = row["FREQUENCY"]

    # skip rows without monthly data
    monthly_values = row[monthly_cols]

    if monthly_values.isnull().all():
        continue

    # create indicator document id
    indicator_id = make_safe_id(
    f"{indicator}_{transformation}_{frequency}"
    )

    indicator_ref = db.collection("commodity_prices").document(indicator_id)

    indicator_ref.set({
        "indicator": indicator,
        "transformation": transformation,
        "frequency": frequency
    }, merge=True)

    for col in monthly_cols:

        value = row[col]
        if pd.isna(value):
            continue

        year, month = col.split("-M")

        indicator_ref.collection("prices").document(col).set({
            "year": int(year),
            "month": int(month),
            "value": float(value)
        })

print("Upload complete.")