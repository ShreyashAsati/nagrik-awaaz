import json, os, time, uuid, math, boto3
from decimal import Decimal

T = boto3.resource("dynamodb").Table(os.environ["TABLE"])
TR = boto3.client("translate")
ADMIN = os.environ.get("ADMIN_KEY", "")
HTML = open(os.path.join(os.path.dirname(__file__), "index.html"), encoding="utf-8").read()

# category: (department, keywords in English/Hindi/Hinglish, base urgency)
CATS = {
    "Water Supply": ("Jal Board / Water Dept", ["water", "pani", "paani", "पानी", "नल", "tap", "pipeline", "tanker", "supply"], 3),
    "Road & Potholes": ("Public Works Dept (PWD)", ["pothole", "road", "sadak", "सड़क", "गड्ढ", "gaddha", "footpath", "crack"], 2),
    "Garbage": ("Sanitation Dept", ["garbage", "kachra", "कचरा", "कूड़ा", "waste", "dustbin", "dump", "smell"], 2),
    "Drainage & Sewage": ("Sewerage Dept", ["drain", "sewage", "sewer", "naali", "नाली", "गटर", "overflow", "waterlogging", "flood", "जलभराव"], 3),
    "Streetlight": ("Electricity / Streetlight Cell", ["streetlight", "light", "बत्ती", "लाइट", "अंधेरा", "andhera", "dark", "lamp"], 1),
    "Other": ("Municipal Helpdesk", [], 1),
}
URGENT = ["child", "bachche", "बच्चे", "school", "hospital", "अस्पताल", "accident", "dengue", "disease", "बीमार", "days", "दिन", "week", "elderly", "danger"]


def analyse(text):
    en, lang = text, "en"
    try:
        r = TR.translate_text(Text=text[:1500], SourceLanguageCode="auto", TargetLanguageCode="en")
        en, lang = r["TranslatedText"], r["SourceLanguageCode"]
    except Exception:
        pass  # keyword rules still work on the original text
    s = (text + " " + en).lower()
    sc = {c: sum(k in s for k in v[1]) for c, v in CATS.items()}
    cat = max(sc, key=sc.get) if max(sc.values()) > 0 else "Other"
    urg = min(5, CATS[cat][2] + sum(k in s for k in URGENT))
    return cat, CATS[cat][0], urg, en, lang


def dist(a, b, c, d):
    p = math.radians
    x = math.sin(p(c - a) / 2) ** 2 + math.cos(p(a)) * math.cos(p(c)) * math.sin(p(d - b) / 2) ** 2
    return 12742000 * math.asin(math.sqrt(x))


def num(o):
    if isinstance(o, Decimal):
        return int(o) if o == int(o) else float(o)
    raise TypeError


def resp(code, body, ct="application/json"):
    return {"statusCode": code, "headers": {"content-type": ct + "; charset=utf-8"},
            "body": body if isinstance(body, str) else json.dumps(body, default=num)}


def put(cat, dept, urg, en, lang, text, lat, lng, sup=1, age=0):
    i = {"id": uuid.uuid4().hex[:8], "category": cat, "department": dept, "urgency": urg, "english": en, "lang": lang,
         "original": text, "lat": Decimal(str(lat)), "lng": Decimal(str(lng)), "supporters": sup,
         "status": "open", "created": int(time.time()) - age * 86400}
    T.put_item(Item=i)
    return i


def handler(event, ctx):
    m = event["requestContext"]["http"]["method"]
    path = event["rawPath"]
    q = event.get("queryStringParameters") or {}
    b = json.loads(event["body"]) if event.get("body") else {}

    if path == "/":
        return resp(200, HTML, "text/html")

    if path == "/api/reports":
        items = T.scan()["Items"]
        now = time.time()
        for i in items:
            days = (now - float(i["created"])) / 86400
            i["priority"] = int(i["urgency"]) * 10 + int(i["supporters"]) * 4 + min(days, 10) * 2
        items.sort(key=lambda i: -i["priority"])
        return resp(200, items)

    if path == "/api/report" and m == "POST":
        text = str(b.get("text", ""))[:1000]
        lat, lng = float(b.get("lat", 28.6139)), float(b.get("lng", 77.209))
        cat, dept, urg, en, lang = analyse(text)
        for i in T.scan()["Items"]:  # duplicate = same category within 150 m and still open
            if i["status"] != "resolved" and i["category"] == cat and dist(lat, lng, float(i["lat"]), float(i["lng"])) < 150:
                T.update_item(Key={"id": i["id"]}, UpdateExpression="ADD supporters :o", ExpressionAttributeValues={":o": 1})
                return resp(200, {"duplicate": True, "supporters": int(i["supporters"]) + 1, "category": cat, "department": dept, "english": en, "lang": lang})
        put(cat, dept, urg, en, lang, text, lat, lng)
        return resp(200, {"duplicate": False, "supporters": 1, "category": cat, "department": dept, "english": en, "lang": lang})

    if path == "/api/support" and m == "POST":
        T.update_item(Key={"id": b["id"]}, UpdateExpression="ADD supporters :o", ExpressionAttributeValues={":o": 1})
        return resp(200, {"ok": True})

    if path == "/api/resolve" and m == "POST":
        if not ADMIN or b.get("key") != ADMIN:
            return resp(403, {"error": "forbidden"})
        T.update_item(Key={"id": b["id"]}, UpdateExpression="SET #s = :r", ExpressionAttributeNames={"#s": "status"}, ExpressionAttributeValues={":r": "resolved"})
        return resp(200, {"ok": True})

    if path == "/api/seed" and ADMIN and q.get("key") == ADMIN:  # demo data around a point
        la, ln = float(q.get("lat", 28.6139)), float(q.get("lng", 77.209))
        S = [("Water Supply", "हमारे इलाके में 3 दिन से पानी नहीं आ रहा", .004, .003, 14, 3), ("Road & Potholes", "Huge pothole near school gate, accident risk", -.005, .006, 9, 5),
             ("Drainage & Sewage", "Sewage overflowing on main lane, children falling sick", .007, -.004, 21, 6), ("Garbage", "कचरा 1 हफ्ते से नहीं उठा, बदबू फैल रही है", -.003, -.007, 6, 2),
             ("Streetlight", "Streetlight dead for 2 weeks, lane is dark at night", .002, .009, 4, 8), ("Water Supply", "Tanker never arrives, elderly residents struggling", -.008, .001, 11, 4)]
        for c, t, dy, dx, s, a in S:
            put(c, CATS[c][0], CATS[c][2] + 1, t, "seed", t, la + dy, ln + dx, s, a)
        return resp(200, {"seeded": len(S)})

    return resp(404, {"error": "not found"})
