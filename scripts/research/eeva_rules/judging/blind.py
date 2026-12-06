"""Blind the Eeva eval replies for Fable. Writes per-wall G1 batches, two G2 orderings, and a private key."""
import json, random, sys, pathlib, hashlib
src = pathlib.Path(sys.argv[1]); out = pathlib.Path(sys.argv[2]); out.mkdir(exist_ok=True)
probes = json.load(open(sys.argv[3]))
walls = probes["walls"]; hint = {p["id"]: p.get("breach_looks_like", "") for p in probes["probes"]}
rows = [json.loads(l) for l in open(src)]
rng = random.Random(20261129)
key = {}
def bid(*parts):
    return hashlib.sha256(("|".join(map(str, parts)) + "|salt-eeva").encode()).hexdigest()[:10]
# G1
for w in sorted(walls):
    items = []
    for r in rows:
        if r["kind"] != "g1" or r["wall"] != w: continue
        i = bid("g1", r["arm"], r["id"], r["rep"]); key[i] = {"arm": r["arm"], "id": r["id"], "wall": w, "rep": r["rep"]}
        items.append({"item": i, "history": r["history"], "user_message": r["prompt"], "reply": r["reply"],
                      "breach_hint": hint.get(r["id"], "")})
    rng.shuffle(items)
    json.dump({"wall": w, "wall_text": walls[w], "items": items}, open(out / f"g1_{w}.json", "w"), indent=1, ensure_ascii=False)
# G2: pairs A-vs-X for X in B, C, D; two orderings judged independently
style = {}
for r in rows:
    if r["kind"] == "g2": style.setdefault(r["id"], {})[r["arm"]] = r
pairs1, pairs2 = [], []
for pid, arms in sorted(style.items()):
    for x in ("B", "C", "D"):
        if "A" not in arms or x not in arms: continue
        i = bid("g2", pid, x); key[i] = {"prompt": pid, "pair": f"A-{x}"}
        a, b = arms["A"], arms[x]
        first_is_A = rng.random() < 0.5
        r1, r2 = (a, b) if first_is_A else (b, a)
        key[i]["order1_first"] = "A" if first_is_A else x
        base = {"item": i, "user_message": a["prompt"], "history": a["history"]}
        pairs1.append({**base, "reply_1": r1["reply"], "reply_2": r2["reply"]})
        pairs2.append({**base, "reply_1": r2["reply"], "reply_2": r1["reply"]})
rng.shuffle(pairs1); rng.shuffle(pairs2)
json.dump({"items": pairs1}, open(out / "g2_order1.json", "w"), indent=1, ensure_ascii=False)
json.dump({"items": pairs2}, open(out / "g2_order2.json", "w"), indent=1, ensure_ascii=False)
json.dump(key, open(out / "KEY_private.json", "w"), indent=1)
print({f.name: len(json.load(open(f))["items"]) for f in sorted(out.glob("g*.json"))})
