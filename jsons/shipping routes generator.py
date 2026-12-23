import json
import random

ports = [
"shanghai","singapore","rotterdam","hamburg","losangeles",
"longbeach","busan","dubai","mumbai","colombo","durban",
"vancouver","newyork","santos","balboa","manzanillo"
]

routes = []

for i in range(60):

    a,b = random.sample(ports,2)

    routes.append({
        "id":f"route_{i}",
        "name":f"{a}-{b} shipping route",
        "from_port":a,
        "to_port":b,
        "distance_km":random.randint(3000,20000),
        "avg_transit_days":random.randint(5,35),
        "cargo_volume_teu":random.randint(1000000,25000000),
        "risk_level":"operational",
        "delay_days":0,
        "coordinates":[
            {"lat":random.uniform(-60,60),"lng":random.uniform(-180,180)},
            {"lat":random.uniform(-60,60),"lng":random.uniform(-180,180)}
        ]
    })

with open("shipping_routes.json","w") as f:
    json.dump(routes,f,indent=2)

print("Generated 60 shipping routes")