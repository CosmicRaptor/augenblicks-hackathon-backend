import firebase_admin
from firebase_admin import credentials, firestore

cred = credentials.Certificate("firebase-key.json")
firebase_admin.initialize_app(cred)

db = firestore.client()

events = [

{
"id":"russia_ukraine_war",
"name":"Russia–Ukraine War",
"region":"Eastern Europe",
"countries":["Russia","Ukraine"],
"status":"active",
"affected_systems":["wheat_supply","energy_supply","shipping_routes"]
},

{
"id":"israel_hamas_war",
"name":"Israel–Hamas War",
"region":"Middle East",
"countries":["Israel","Palestine"],
"status":"active",
"affected_systems":["oil_supply","shipping_routes"]
},

{
"id":"red_sea_shipping_crisis",
"name":"Red Sea Shipping Crisis",
"region":"Middle East",
"countries":["Yemen","Saudi Arabia"],
"status":"active",
"affected_systems":["shipping_routes","oil_supply"]
},

{
"id":"south_china_sea_dispute",
"name":"South China Sea Territorial Dispute",
"region":"Asia Pacific",
"countries":["China","Philippines","Vietnam"],
"status":"active",
"affected_systems":["shipping_routes","trade_routes"]
},

{
"id":"taiwan_strait_tensions",
"name":"Taiwan Strait Tensions",
"region":"Asia Pacific",
"countries":["China","Taiwan"],
"status":"active",
"affected_systems":["semiconductor_supply","shipping_routes"]
},

{
"id":"north_korea_nuclear_crisis",
"name":"North Korea Nuclear Crisis",
"region":"East Asia",
"countries":["North Korea","South Korea"],
"status":"active",
"affected_systems":["regional_security"]
},

{
"id":"iran_us_tensions",
"name":"Iran–US Strategic Tensions",
"region":"Middle East",
"countries":["Iran","United States"],
"status":"active",
"affected_systems":["oil_supply","shipping_routes"]
},

{
"id":"india_china_border",
"name":"India–China Border Dispute",
"region":"Asia",
"countries":["India","China"],
"status":"active",
"affected_systems":["regional_security"]
},

{
"id":"armenia_azerbaijan_conflict",
"name":"Armenia–Azerbaijan Conflict",
"region":"Caucasus",
"countries":["Armenia","Azerbaijan"],
"status":"active",
"affected_systems":["energy_supply"]
},

{
"id":"serbia_kosovo_tensions",
"name":"Serbia–Kosovo Tensions",
"region":"Balkans",
"countries":["Serbia","Kosovo"],
"status":"active",
"affected_systems":["regional_security"]
},

{
"id":"ethiopia_tigray_conflict",
"name":"Ethiopia–Tigray Conflict",
"region":"Africa",
"countries":["Ethiopia"],
"status":"active",
"affected_systems":["food_supply"]
},

{
"id":"sudan_civil_war",
"name":"Sudan Civil War",
"region":"Africa",
"countries":["Sudan"],
"status":"active",
"affected_systems":["food_supply"]
},

{
"id":"sahel_insurgency",
"name":"Sahel Insurgency",
"region":"Africa",
"countries":["Mali","Burkina Faso","Niger"],
"status":"active",
"affected_systems":["regional_security"]
},

{
"id":"us_china_trade_war",
"name":"US–China Trade War",
"region":"Global",
"countries":["United States","China"],
"status":"active",
"affected_systems":["trade_routes","technology_supply"]
},

{
"id":"global_semiconductor_crisis",
"name":"Global Semiconductor Supply Crisis",
"region":"Global",
"countries":["Taiwan","South Korea"],
"status":"active",
"affected_systems":["semiconductor_supply"]
},

{
"id":"opec_oil_policy_conflicts",
"name":"OPEC Oil Production Disputes",
"region":"Middle East",
"countries":["Saudi Arabia","OPEC members"],
"status":"active",
"affected_systems":["oil_supply"]
},

{
"id":"venezuela_sanctions_crisis",
"name":"Venezuela Sanctions Crisis",
"region":"South America",
"countries":["Venezuela"],
"status":"active",
"affected_systems":["oil_supply"]
},

{
"id":"myanmar_civil_conflict",
"name":"Myanmar Civil Conflict",
"region":"Asia",
"countries":["Myanmar"],
"status":"active",
"affected_systems":["regional_security"]
},

{
"id":"haiti_political_crisis",
"name":"Haiti Political Crisis",
"region":"Caribbean",
"countries":["Haiti"],
"status":"active",
"affected_systems":["regional_security"]
},

{
"id":"global_food_security_crisis",
"name":"Global Food Security Crisis",
"region":"Global",
"countries":["Multiple"],
"status":"active",
"affected_systems":["wheat_supply","food_prices"]
}

]

for e in events:
    db.collection("geopolitical_events").document(e["id"]).set(e)

print("Seeded geopolitical events.")