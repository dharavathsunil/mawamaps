import json, os, io, math, heapq
import boto3, numpy as np

s3 = boto3.client("s3")
BUCKET = os.environ["BUCKET"]
PREFIX = "data/tiles/"
POWER = 2
OPTIONS = [("fastest", 0.0), ("balanced", 3.0), ("shadiest", 10.0)]
HOT, GREEN = 44.95, 0.223       # urban thresholds from the analysis
MAX_SPEED = 39.0                # m/s (~140 km/h) keeps the A* heuristic admissible
HDRS = {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"}

_meta, _cache = None, {}

def resp(code, body):
    return {"statusCode": code, "headers": HDRS, "body": json.dumps(body)}

def meta():
    global _meta
    if _meta is None:
        _meta = json.loads(s3.get_object(Bucket=BUCKET, Key=PREFIX + "meta.json")["Body"].read())
    return _meta

def tile(tx, ty):
    if (tx, ty) not in _cache:
        if len(_cache) > 30:
            _cache.clear()
        body = s3.get_object(Bucket=BUCKET, Key=f"{PREFIX}{tx}_{ty}.npz")["Body"].read()
        z = np.load(io.BytesIO(body))
        _cache[(tx, ty)] = {k: z[k] for k in z.files}
    return _cache[(tx, ty)]

def parse(s):
    a, b = s.split(",")
    return float(a), float(b)      # lat, lon

def km_between(lat1, lon1, lat2, lon2):
    kx = 111.32 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot((lon1 - lon2) * kx, (lat1 - lat2) * 110.54)

def build(keys):
    T = [tile(*k) for k in keys]
    cat = lambda name: np.concatenate([t[name] for t in T])
    gid, lon, lat = cat("node_gid"), cat("node_lon"), cat("node_lat")
    o = np.argsort(gid)
    gid, lon, lat = gid[o], lon[o], lat[o]
    ui, vi = cat("ui"), cat("vi")
    pu = np.minimum(np.searchsorted(gid, ui), len(gid) - 1)
    pv = np.minimum(np.searchsorted(gid, vi), len(gid) - 1)
    ok = (gid[pu] == ui) & (gid[pv] == vi)       # drop edges leaving the loaded tiles
    e = {k: cat(k)[ok] for k in ("tt", "length", "heat", "lst", "ndvi")}
    u, v = pu[ok], pv[ok]
    o = np.argsort(u, kind="stable")
    u, v = u[o], v[o]
    e = {k: a[o] for k, a in e.items()}
    ptr = np.searchsorted(u, np.arange(len(gid) + 1))
    return lon, lat, u, v, ptr, e

def snap(lon, lat, plon, plat):
    kx = 111320 * math.cos(math.radians(plat))
    d = np.hypot((lon - plon) * kx, (lat - plat) * 110540)
    i = int(d.argmin())
    return i, float(d[i])

def astar(ptr_l, u_l, v_l, cost, h, src, dst):
    n = len(ptr_l) - 1
    g = [math.inf] * n
    prev = [-1] * n
    g[src] = 0.0
    pq = [(h[src], src)]
    while pq:
        f, x = heapq.heappop(pq)
        if x == dst:
            break
        gx = g[x]
        if f - h[x] > gx + 1e-9:
            continue
        for i in range(ptr_l[x], ptr_l[x + 1]):
            y = v_l[i]
            ng = gx + cost[i]
            if ng < g[y]:
                g[y] = ng
                prev[y] = i
                heapq.heappush(pq, (ng + h[y], y))
    if g[dst] == math.inf:
        return None
    path, x = [], dst
    while x != src:
        i = prev[x]
        path.append(i)
        x = u_l[i]
    return path[::-1]

def stats(idx, e):
    idx = np.array(idx)
    L = e["length"][idx]; w = float(L.sum())
    lst = e["lst"][idx]; ndvi = e["ndvi"][idx]
    return {"minutes": round(float(e["tt"][idx].sum()) / 60, 2), "km": round(w / 1000, 2),
            "mean_lst": round(float((lst * L).sum() / w), 2),
            "hot_pct": round(float(100 * L[lst > HOT].sum() / w), 1),
            "shade_pct": round(float(100 * L[ndvi > GREEN].sum() / w), 1)}

def feature(name, idx, u, v, lon, lat, st):
    c = [[float(lon[u[idx[0]]]), float(lat[u[idx[0]]])]] + [[float(lon[v[i]]), float(lat[v[i]])] for i in idx]
    return {"type": "Feature", "properties": {"route": name, **st},
            "geometry": {"type": "LineString", "coordinates": c}}

def lambda_handler(event, context):
    q = event.get("queryStringParameters") or {}
    try:
        o_lat, o_lon = parse(q["from"]); d_lat, d_lon = parse(q["to"])
    except Exception:
        return resp(400, {"error": "Use ?from=lat,lon&to=lat,lon"})
    if km_between(o_lat, o_lon, d_lat, d_lon) > 20:
        return resp(400, {"error": "Trip too long for this demo (max about 20 km straight line)."})

    m = 0.03   # about 3 km margin
    lo, hi = min(o_lon, d_lon) - m, max(o_lon, d_lon) + m
    la, ha = min(o_lat, d_lat) - m, max(o_lat, d_lat) + m
    keys = [(t[0], t[1]) for t in meta()["tiles"]
            if not (t[5] < lo or t[3] > hi or t[6] < la or t[4] > ha)]
    if not keys:
        return resp(400, {"error": "Outside coverage area."})

    lon, lat, u, v, ptr, e = build(keys)
    src, ds = snap(lon, lat, o_lon, o_lat)
    dst, dd = snap(lon, lat, d_lon, d_lat)
    if ds > 500 or dd > 500:
        return resp(400, {"error": "Start or end is too far from a mapped road."})

    kx = 111320 * math.cos(math.radians(d_lat))
    h = (np.hypot((lon - d_lon) * kx, (lat - d_lat) * 110540) / MAX_SPEED).tolist()
    ptr_l, u_l, v_l = ptr.tolist(), u.tolist(), v.tolist()

    paths = {}
    for name, a in OPTIONS:
        cost = e["tt"] if a == 0 else e["tt"] * (1 + a * e["heat"] ** POWER)
        p = astar(ptr_l, u_l, v_l, cost.tolist(), h, src, dst)
        if not p:
            return resp(404, {"error": "No route found within the loaded area."})
        paths[name] = p

    base = stats(paths["fastest"], e)
    feats, opts, seen = [], [], {}
    for name, a in OPTIONS:
        p = paths[name]
        st = stats(p, e)
        dup = seen.get(tuple(p))
        if dup is None:
            seen[tuple(p)] = name
            feats.append(feature(name, p, u, v, lon, lat, st))
        opts.append({"name": name, "same_as": dup, **st,
                     "extra_minutes": round(st["minutes"] - base["minutes"], 2),
                     "extra_km": round(st["km"] - base["km"], 2),
                     "shade_gain_pts": round(st["shade_pct"] - base["shade_pct"], 1),
                     "lst_drop": round(base["mean_lst"] - st["mean_lst"], 2)})
    return resp(200, {"options": opts, "routes": {"type": "FeatureCollection", "features": feats}})