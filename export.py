import json, firebase_admin
from firebase_admin import credentials, firestore

firebase_admin.initialize_app(credentials.Certificate("key.json"))
db = firestore.client()

for name in ["orders", "products", "categories"]:
    rows = []
    for d in db.collection(name).stream():
        r = d.to_dict(); r["id"] = d.id
        rows.append(r)
    with open(f"{name}.json", "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, default=str, indent=2)
    print(name, len(rows))