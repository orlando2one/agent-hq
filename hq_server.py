"""Agent HQ: one terminal for every agent, terminal and project.

Serves http://127.0.0.1:8760
  /              the HQ page (static/index.html)
  /api/state     agents, terminals and projects as JSON (read-only on every source)
  POST /api/terminal/<id>/start|stop   starts or stops one of the known terminals below (fixed commands only)
  POST /api/news/alerts {"agent": id, "on": bool}   Windows notifications on/off per bot
  POST /api/news/test                              sends one test notification
  POST /api/terminal/<id>/autostart {"on": bool}   keep it running: start when HQ boots (at Windows logon)
                                                  and restart it if it crashes (not after Stop)

Agent numbers come from agent-tracker.py (same folder), so the Obsidian
note and this page always agree.
"""
import datetime as dt
import importlib.util
import json
import re
import socket
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
# Windows lets two servers share a port when SO_REUSEADDR is on: keep it off so a second copy fails to start.
ThreadingHTTPServer.allow_reuse_address = False
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("tracker", HERE / "agent-tracker.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)

CFG = T.CFG                      # config.json, else config.example.json (demo mode)
PORT = int(CFG.get("port") or 8760)
VAULT = T.VAULT

PY = Path(sys.executable)
PYW = PY.with_name("pythonw.exe") if PY.with_name("pythonw.exe").exists() else PY

# Known terminals, from the config. The start commands are fixed there; the page can only pick one by id.
# In "cmd", {python} and {pythonw} mean the Python that runs HQ (pythonw has no console window).
def _cmd(c):
    return [str(PY) if x == "{python}" else str(PYW) if x == "{pythonw}" else x for x in c]


TERMINALS = [{"id": x["id"], "name": x.get("name", x["id"]), "port": int(x["port"]), "project": x.get("project", ""),
              "icons": x.get("icons", []), "cwd": T.cfg_path_value(x.get("dir")), "cmd": _cmd(x.get("cmd", [])),
              "autostart": bool(x.get("autostart"))} for x in CFG.get("terminals", [])]

BOTS = {"clipper": {"name": "Clipper bot", "project": ""}, "store": {"name": "Ads bot", "project": ""},
        "janitor": {"name": "Janitor bot", "project": ""}}
for _k, _v in (CFG.get("bots") or {}).items():
    if _k in BOTS:
        BOTS[_k].update(_v)
AGENT_PROJECT = {k: v["project"] for k, v in BOTS.items()}
BOT_NAME = {k: v["name"] for k, v in BOTS.items()}
NOTIFY = bool(CFG.get("notifications", True)) and not T.DEMO   # demo data is made up: never pop it as news
AUTO_CLEAN = bool(CFG.get("auto_clean")) and not T.DEMO


def port_up(port):
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def iso(t):
    return t.isoformat(timespec="minutes") if t else None


def level(health):
    return {"🟢": "ok", "🟡": "warn", "🔴": "bad"}.get(health[:1], "idle")


def plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def series(counter):
    return [counter[d] for d in T.day_list]


def days():
    return [d.strftime("%a %d") for d in T.day_list]


# ---------------------------------------------------------------- agents
def clipper_agent():
    c = T.clipper()
    ws = T.jload(T.CLIPS / "watchlist_status.json", {}) or {}
    streamers = [{"name": s.get("name"), "status": s.get("status"), "url": s.get("url")}
                 for s in ws.get("streamers", [])]
    feed, made, seen = [], [], set()
    reads = 0
    act = T.CLIPS / "activity.jsonl"
    lines = act.read_text(encoding="utf-8", errors="replace").splitlines()[-1500:] if act.exists() else []
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except Exception:
            continue
        key = (e.get("streamer"), e.get("text"))
        if key in seen:
            continue
        seen.add(key)
        kind, text = e.get("kind"), e.get("text", "")
        if kind == "read":
            reads += 1
            if reads > 4:
                continue
        t = dt.datetime.fromtimestamp(e.get("t", 0))
        if len(feed) < 40:
            feed.append({"t": iso(t), "who": e.get("streamer"), "kind": kind, "text": text})
        if kind == "clip" and "✓ sync verified" in text and len(made) < 6:
            m = re.search(r"\((\d+)s", text)
            made.append({"t": iso(t), "who": e.get("streamer"), "title": text.split("):", 1)[-1].strip(),
                         "secs": int(m.group(1)) if m else None})
    posted = sorted(((v.get("t", 0), v.get("url")) for v in (T.jload(T.CLIPS / "posted.json", {}) or {}).values()
                     if v.get("state") == "posted"), reverse=True)
    week_made, week_posted = sum(series(c["made"])), sum(series(c["posted"]))
    live = c["live"]
    state = "error" if level(c["health"]) == "bad" else ("working" if live else "watching")
    return {
        "id": "clipper", "name": BOT_NAME["clipper"], "role": "Turns GTA 6 streams into Shorts",
        "health": {"level": level(c["health"]), "label": c["health"][2:]}, "state": state,
        "doing": (f"Recording {', '.join(live)}" if live else f"Waiting for {len(streamers)} streamers to go live"),
        "last": iso(c["last_event"]), "next": None, "cadence": "Always on, checks every few minutes",
        "terminal": "clipper", "project": AGENT_PROJECT["clipper"],
        "input": {"summary": f"{len(streamers)} streamers, {ws.get('max_live', '?')} recording slots",
                  "icons": ["twitch"], "items": [f"{s['name']}: {s['status']}" for s in streamers]},
        "output": {"summary": f"{plural(c['made'][T.today], 'clip')} today, {c['posted'][T.today]} posted",
                   "icons": ["youtube"],
                   "items": [f"{m['who']}: {m['title']}" for m in made],
                   "links": [u for _, u in posted[:5] if u]},
        "stats": [{"label": "Made, 7 d", "value": week_made},
                  {"label": "Posted, 7 d", "value": week_posted},
                  {"label": "Post rate", "value": f"{100 * week_posted // week_made}%" if week_made else "–"},
                  {"label": "Failed renders", "value": sum(series(c["failed"]))}],
        "chart": {"days": days(), "a": {"label": "made", "values": series(c["made"])},
                  "b": {"label": "posted", "values": series(c["posted"])}},
        "feed": feed,
    }


def store_agent():
    l = T.store()
    snap = T.jload(T.STORE_SNAPSHOT, {}) or {}
    ml = snap.get("meta_live", {}) or {}
    rows = ml.get("rows", [])
    lv = level(l["health"])
    blocked = "blocked" in l["health"]
    cut = l["cut"] or 0
    return {
        "id": "store", "name": BOT_NAME["store"], "role": "Daily Meta ads and Shopify orders refresh",
        "health": {"level": lv, "label": l["health"][2:]},
        "state": "error" if lv == "bad" else ("blocked" if blocked else "sleeping"),
        "doing": f"next run {l['next']:%H:%M}" + (" · ads not delivering" if blocked else ""),
        "last": iso(l["last"]), "next": iso(l["next"]), "cadence": "Every day at 08:02 (Claude scheduled task)",
        "terminal": "store", "project": AGENT_PROJECT["store"],
        "input": {"summary": "Meta ad account + Shopify orders", "icons": ["meta", "shopify"],
                  "items": [f"Campaign: {l['campaign'] or 'none'}", ml.get("budget", ""), "Pixel events, last 2 days"]},
        "output": {"summary": f"${l['spend']:.2f} spent · {l['purchases']} sales · {l['orders']} orders",
                   "icons": ["claude"],
                   "items": [f"{r.get('ad')}: ${float(r.get('spend') or 0):.2f}, {r.get('clicks') or 0} clicks, "
                             f"{r.get('purchases') or 0} sales" for r in rows],
                   "note": ml.get("note", ""), "status": l["status"]},
        "stats": [{"label": "Spend", "value": f"${l['spend']:.2f}"},
                  {"label": "Link clicks", "value": l["clicks"]},
                  {"label": "Sales", "value": l["purchases"]},
                  {"label": "To cut line", "value": f"{100 * min(l['spend'], cut) / cut:.0f}%" if cut else "–"}],
        "meter": {"label": f"Spend toward the ${cut} no-sale cut line", "value": l["spend"], "max": cut} if cut else None,
        "feed": [{"t": iso(l["last"]), "kind": "status", "text": l["status"]}] if l["status"] else [],
    }


def janitor_agent():
    j = T.janitor()
    runs = j["runs"]
    last = runs[-1] if runs else None
    lines = []
    if last:
        f = sorted(T.JANITOR_LOGS.glob("run-*.log"))[-1]
        lines = [ln.strip() for ln in f.read_text(encoding="utf-8", errors="replace").splitlines()
                 if ln.startswith("[")]
    lv = level(j["health"])
    label = j["health"][2:]
    free = [j["per_day"][d]["free"] if d in j["per_day"] else None for d in T.day_list]
    now_free = disk_free_gb()
    if now_free < DISK_CRITICAL_GB:
        lv, label = "bad", f"disk almost full: {now_free:.1f} GB free"
    elif now_free < DISK_LOW_GB and lv != "bad":
        lv, label = "warn", f"low disk: {now_free:.1f} GB free"
    return {
        "id": "janitor", "name": BOT_NAME["janitor"], "role": "Keeps drive C: from filling up",
        "health": {"level": lv, "label": label}, "state": "error" if lv == "bad" else "sleeping",
        "doing": f"next run {j['next']:%a %H:%M}" if j["next"] else "Not scheduled",
        "last": iso(j["last"]), "next": iso(j["next"]), "cadence": "Every day at 03:00 (Windows Task Scheduler)",
        "terminal": None, "project": AGENT_PROJECT["janitor"],
        "input": {"summary": "Temp files, old clips, Downloads, Recycle Bin", "icons": ["windows"],
                  "items": ["User + Windows temp: older than 7 days", "Clips and audio: older than 3 days",
                            "Downloads: older than 90 days (to Recycle Bin)", "Recycle Bin: older than 30 days"]},
        "output": {"summary": (f"{last['freed']:.2f} GB freed · {last['free']:.1f} GB free" if last else "No runs yet"),
                   "icons": ["obsidian"], "items": lines},
        "stats": [{"label": f"Free on C: now (warns under {DISK_LOW_GB})", "value": f"{now_free:.1f} GB"},
                  {"label": "Freed, 7 d", "value": f"{j['freed_week']:.2f} GB"},
                  {"label": "Runs logged", "value": len(runs)}],
        "chart": {"days": days(), "a": {"label": "GB free", "values": free}},
        "feed": [{"t": iso(r["t"]), "kind": "status",
                  "text": f"Freed {r['freed']:.2f} GB, {r['free']:.1f} GB free after"} for r in reversed(runs[-10:])],
    }


SETUP_HINT = {"clipper": "set \"clipper_dir\" in config.json to your GTA6-Clips folder",
              "store": "set \"store_snapshot\" in config.json to your store terminal's snapshot.json",
              "janitor": "set \"janitor_logs\" in config.json to the Storage Janitor logs folder"}


def not_set_up(aid):
    return {"id": aid, "name": BOT_NAME[aid], "role": "", "health": {"level": "warn", "label": "not set up"},
            "state": "sleeping", "doing": "Not set up yet: " + SETUP_HINT[aid], "last": None, "next": None,
            "cadence": "", "terminal": None, "project": AGENT_PROJECT[aid],
            "input": {"summary": "Not set up", "items": [SETUP_HINT[aid]]},
            "output": {"summary": "No data yet", "items": []}, "stats": [], "feed": []}


def safe(fn, aid):
    if not T.source_ok(aid):
        return not_set_up(aid)
    try:
        return fn()
    except Exception as e:  # one broken source must not blank the whole page
        return {"id": aid, "name": aid, "role": "", "health": {"level": "bad", "label": f"read error: {e}"},
                "state": "error", "doing": str(e), "input": {"summary": "", "items": []},
                "output": {"summary": "", "items": []}, "stats": [], "feed": []}


# ---------------------------------------------------------------- projects
def projects():
    out = []
    for f in sorted((VAULT / "Projects").glob("*.md")):
        text = f.read_text(encoding="utf-8", errors="replace")
        m = re.match(r"---\n(.*?)\n---", text, re.S)
        if not m or "project:" not in m.group(1):
            continue
        fm = dict(re.findall(r"^(\w+):\s*(.*)$", m.group(1), re.M))
        logs = re.findall(r"^- \*\*(\d{4}-\d{2}-\d{2})[^*]*\*\*:?\s*(.*)$", text, re.M)
        latest = max(logs, key=lambda x: x[0]) if logs else None
        out.append({
            "note": f.stem, "name": fm.get("project", f.stem), "status": fm.get("status", ""),
            "updated": fm.get("updated", ""),
            "latest": {"date": latest[0], "text": re.sub(r"[*`\[\]]", "", latest[1])[:240]} if latest else None,
            "obsidian": f"obsidian://open?vault={VAULT.name.replace(' ', '%20')}&file={('Projects/' + f.stem).replace(' ', '%20').replace('&', '%26')}",
            "agents": [a for a, p in AGENT_PROJECT.items() if p == f.stem],
            "terminals": [t["id"] for t in TERMINALS if t["project"] == f.stem],
        })
    out.sort(key=lambda p: p["updated"], reverse=True)
    return out


# ---------------------------------------------------------------- announcements
# Every bot "announces" what it just did: a new clip, a posted Short, an ad sale, a Shopify order, space freed.
# Most announcements come straight from each bot's own history (so they survive an HQ restart). The Ads bot
# only keeps totals, so HQ compares them with the last totals it saw and logs the difference itself.
# A notifier thread pops a Windows notification for anything new, also while the HQ page is closed.
NEWS_STATE = HERE / "news_state.json"   # {"seen": [...], "ads": {...}, "log": [...], "alerts": {...}}
ALERTS_DEFAULT = {k: True for k in BOTS}
NEWS_EVERY = 30            # seconds between checks
TOAST_MAX_AGE = 2 * 86400  # never pop a notification for something older than 2 days
NEWS_LOCK = threading.Lock()
AUMID = "AgentHQ.Bots"
ICON_PNG = HERE / "static" / "icon-192.png"


def isos(t):
    return t.isoformat(timespec="seconds")


def gb_text(gb):
    return f"{gb:.2f} GB" if gb >= 1 else f"{gb * 1024:.0f} MB"


def load_news():
    try:
        return json.loads(NEWS_STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_news(st):
    NEWS_STATE.write_text(json.dumps(st, indent=1), encoding="utf-8")


def history_events():
    ev = []
    act = T.CLIPS / "activity.jsonl"
    lines = act.read_text(encoding="utf-8", errors="replace").splitlines()[-4000:] if act.exists() else []
    seen = set()
    for line in lines:
        try:
            e = json.loads(line)
        except Exception:
            continue
        text = e.get("text", "")
        if e.get("kind") != "clip" or "✓ sync verified" not in text:
            continue
        who, title = e.get("streamer") or "?", text.split("):", 1)[-1].strip()
        if (who, title) in seen:
            continue
        seen.add((who, title))
        m = re.search(r"\((\d+)s", text)
        ev.append({"id": f"clip:{who}:{title}", "agent": "clipper", "kind": "clip", "tone": "accent",
                   "t": isos(dt.datetime.fromtimestamp(e.get("t", 0))), "title": f"New clip from {who}",
                   "text": title + (f" · {m.group(1)} s" if m else "")})
    # posted.json only keeps the file name (a cut slug of the title): find the full title again
    slugs = [(re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-"), t) for _, t in seen]
    for path, v in (T.jload(T.CLIPS / "posted.json", {}) or {}).items():
        if v.get("state") != "posted":
            continue
        slug = re.sub(r"^clip_\d+_", "", Path(path).stem)
        name = next((t for s_, t in slugs if s_.startswith(slug)), slug.replace("-", " "))
        ev.append({"id": f"post:{path}", "agent": "clipper", "kind": "posted", "tone": "ok",
                   "t": isos(dt.datetime.fromtimestamp(v.get("t", 0))), "title": "Short posted to YouTube",
                   "text": name[:1].upper() + name[1:], "url": v.get("url")})
    for r in T.janitor()["runs"]:
        if r["freed"] < 0.01:        # under 10 MB: nothing worth announcing
            continue
        ev.append({"id": f"janitor:{r['t']:%Y%m%d%H%M%S}", "agent": "janitor", "kind": "cleaned", "tone": "ok",
                   "t": isos(r["t"]), "title": f"Freed {gb_text(r['freed'])} on C:",
                   "text": f"{r['free']:.1f} GB free now" if r.get("free") else "Cleanup run finished"})
    snap = T.jload(T.STORE_SNAPSHOT, {}) or {}
    live_names = {e.get("order") for e in (load_news().get("log") or []) if e.get("order")}
    for o in snap.get("orders", []) or []:
        if o.get("id") in live_names:
            continue
        ev.append({"id": f"order:{o.get('id')}", "agent": "store", "kind": "sale", "tone": "ok",
                   "t": f"{o.get('date')}T12:00:00", "title": f"Shopify sale {o.get('id')}: ${float(o.get('total') or 0):.2f}",
                   "text": f"Order {str(o.get('status') or '').lower()}".strip()})
    return ev


def ads_diff(st):
    """Compare the Ads bot's latest totals with the last ones HQ saw; log sales and status changes."""
    ml = (T.jload(T.STORE_SNAPSHOT, {}) or {}).get("meta_live", {}) or {}
    upd = ml.get("updated")
    if not upd:
        return
    rows = ml.get("rows", [])
    cur = {"campaign": ml.get("campaign_id"), "updated": upd, "status": ml.get("status", ""),
           "purchases": {r.get("ad"): r.get("purchases") or 0 for r in rows},
           "orders": sum((r.get("shopify_orders") or 0) for r in rows),
           "revenue": sum((r.get("shopify_revenue") or 0) for r in rows)}
    prev = st.get("ads")
    st["ads"] = cur
    if not prev or prev.get("updated") == upd:
        return
    t = upd.replace(" ", "T") + ":00"
    log = st.setdefault("log", [])
    if prev.get("campaign") == cur["campaign"]:
        won = {ad: n - prev["purchases"].get(ad, 0) for ad, n in cur["purchases"].items()
               if n > prev["purchases"].get(ad, 0)}
        new_orders = cur["orders"] - prev.get("orders", 0)
        sales = max(sum(won.values()), new_orders)
        if sales > 0:
            money = cur["revenue"] - prev.get("revenue", 0)
            log.append({"id": f"adsale:{upd}", "agent": "store", "kind": "sale", "tone": "ok", "t": t,
                        "title": f"An ad turned into {plural(sales, 'sale')}" + (f": ${money:.2f}" if money > 0 else ""),
                        "text": ("From " + ", ".join(f"{ad} ({n})" for ad, n in won.items())) if won
                                else "Shopify orders from the campaign went up"})
    if prev.get("status") != cur["status"] and cur["status"]:
        bad = re.search(r"not delivering|paused|needs credit|rejected|error", cur["status"], re.I)
        log.append({"id": f"adstatus:{upd}", "agent": "store", "kind": "status", "tone": "warn" if bad else "ok",
                    "t": t, "title": "Campaign status changed", "text": cur["status"]})
    st["log"] = log[-100:]


# ---------------------------------------------------------------- live Shopify sales
# Reads new orders straight from the store every minute (Shopify Admin API, read_orders only), so a sale is
# announced within about a minute instead of at the 08:02 refresh. Credentials live in shopify.json next to this
# file (never in static/, so the page can't serve them). Either:
#   {"shop": "your-store.myshopify.com", "client_id": "...", "client_secret": "..."}   app from the Shopify Dev Dashboard
#   {"shop": "your-store.myshopify.com", "access_token": "shpat_..."}                  older custom app token
SHOP_CFG = HERE / "shopify.json"
SHOP_EVERY = 60
SHOP_API = "2026-10"
SHOP = {"state": "off", "msg": "Not set up: add shopify.json", "checked": None, "token": None, "expires": 0.0, "last": 0.0}
AD_SOURCES = re.compile(r"facebook|instagram|meta|fb|ig", re.I)


def shop_cfg():
    try:
        c = json.loads(SHOP_CFG.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not c.get("shop") or not (c.get("access_token") or (c.get("client_id") and c.get("client_secret"))):
        raise ValueError("shopify.json needs shop, plus access_token or client_id + client_secret")
    return c


def shop_http(url, body, headers):
    import urllib.request
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def shop_token(c):
    if c.get("access_token"):
        return c["access_token"]
    if SHOP["token"] and time.time() < SHOP["expires"] - 300:
        return SHOP["token"]
    r = shop_http(f"https://{c['shop']}/admin/oauth/access_token",
                  {"grant_type": "client_credentials", "client_id": c["client_id"], "client_secret": c["client_secret"]}, {})
    SHOP["token"], SHOP["expires"] = r["access_token"], time.time() + float(r.get("expires_in") or 86399)
    return SHOP["token"]


ORDERS_Q = """query($q: String!) { orders(first: 20, sortKey: CREATED_AT, reverse: true, query: $q) { nodes {
  id name createdAt
  totalPriceSet { shopMoney { amount currencyCode } }
  lineItems(first: 5) { nodes { title quantity } }
  customerJourneySummary { lastVisit { source referrerUrl utmParameters { source medium campaign } } }
} } }"""


def shop_orders(c, since, q_text=ORDERS_Q):
    r = shop_http(f"https://{c['shop']}/admin/api/{SHOP_API}/graphql.json",
                  {"query": q_text, "variables": {"q": f"created_at:>='{since}'"}},
                  {"X-Shopify-Access-Token": shop_token(c)})
    if r.get("errors") and "customerJourney" in str(r["errors"]) and "customerJourney" in q_text:
        return shop_orders(c, since, re.sub(r"\n  customerJourneySummary.*\n", "\n", q_text))   # field not allowed: skip ad source
    if r.get("errors"):
        raise RuntimeError(str(r["errors"])[:200])
    return r["data"]["orders"]["nodes"]


def shop_event(o):
    money = o["totalPriceSet"]["shopMoney"]
    amount = float(money["amount"])
    items = ", ".join(f"{n['quantity']}× {n['title']}" for n in o["lineItems"]["nodes"])
    v = ((o.get("customerJourneySummary") or {}).get("lastVisit") or {})
    utm = v.get("utmParameters") or {}
    # an ad click carries UTM tags (or fbclid); a plain Facebook/Instagram visit may be organic, so it only says "via"
    tagged = " ".join(str(x) for x in (utm.get("source"), utm.get("campaign"), v.get("referrerUrl")) if x)
    from_ad = (utm.get("medium") or "").lower() in ("paid", "cpc", "paid_social", "ppc") \
        or bool(AD_SOURCES.search(tagged) and (utm.get("source") or "fbclid" in tagged))
    t = dt.datetime.fromisoformat(o["createdAt"].replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
    where = (f" · from your ad ({utm.get('campaign') or v.get('source')})" if from_ad
             else (f" · via {v.get('source')}" if v.get("source") else ""))
    return {"id": f"shop:{o['id']}", "order": o["name"], "agent": "store", "kind": "sale", "tone": "ok",
            "t": isos(t), "title": (f"Your ad made a sale! {o['name']}: ${amount:.2f}" if from_ad
                                    else f"New Shopify sale {o['name']}: ${amount:.2f}"),
            "text": (items or "Order placed") + where}


def shop_poll(st):
    """Called from news_tick (under NEWS_LOCK): log new store orders into st["log"]."""
    if time.time() - SHOP["last"] < SHOP_EVERY:
        return
    SHOP["last"] = time.time()
    try:
        c = shop_cfg()
    except Exception as e:
        SHOP.update(state="error", msg=str(e))
        return
    if not c:
        SHOP.update(state="off", msg="Not set up: add shopify.json")
        return
    sh = st.setdefault("shop", {})
    since = sh.get("since") or (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        orders = shop_orders(c, since)
    except Exception as e:
        code = getattr(e, "code", None)
        SHOP.update(state="error", msg=(f"Shopify said {code}: check the app's read_orders access and the keys"
                                        if code in (401, 403) else f"Can't reach Shopify: {e}"[:200]))
        if code == 401:
            SHOP["token"] = None
        return
    first = not sh.get("since")
    log = st.setdefault("log", [])
    have = {e["id"] for e in log}
    for o in reversed(orders):
        e = shop_event(o)
        if e["id"] not in have:
            log.append(e)
            if first:        # orders from before the connection: show them, but no notification
                st.setdefault("seen", []).append(e["id"])
    st["log"] = log[-100:]
    # next time ask only from 1 h before the newest order seen (orders can land a little late)
    newest = max([o["createdAt"] for o in orders] + [since])
    sh["since"] = (dt.datetime.fromisoformat(newest.replace("Z", "+00:00")) - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    SHOP.update(state="ok", msg=f"Live: checks {c['shop']} every minute", checked=isos(dt.datetime.now()))


# ---------------------------------------------------------------- low disk warning (Janitor bot)
# Checks free space on C: every 30 s. Announces once when it drops below LOW, again below CRITICAL,
# and once when it recovers above LOW + 2 GB (the margin stops it flapping around the line).
DISK_LOW_GB = 20
DISK_CRITICAL_GB = 10


def disk_free_gb():
    import shutil
    return shutil.disk_usage("C:\\").free / 1024 ** 3


def disk_level(free, prev):
    if free < DISK_CRITICAL_GB:
        return "critical"
    if free < DISK_LOW_GB:
        return "low"
    if prev in ("low", "critical") and free < DISK_LOW_GB + 2:
        return "low"
    return "ok"


def disk_check(st):
    free = disk_free_gb()
    d = st.setdefault("disk", {})
    prev = d.get("level", "ok")
    lv = disk_level(free, prev)
    d.update(level=lv, free=round(free, 1))
    if lv == prev:
        return
    now = dt.datetime.now()
    if lv == "ok":
        e = {"tone": "ok", "title": f"Disk space back to normal: {free:.1f} GB free on C:",
             "text": f"Above the {DISK_LOW_GB} GB warning line again"}
    elif lv == "low" and prev == "ok":
        e = {"tone": "warn", "title": f"Low disk space: {free:.1f} GB free on C:",
             "text": f"Under {DISK_LOW_GB} GB. Clear big files if it keeps falling"}
    elif lv == "critical":
        e = {"tone": "bad", "title": f"Disk almost full: {free:.1f} GB free on C:",
             "text": f"Under {DISK_CRITICAL_GB} GB. Recording and rendering clips can fail. Free space now"}
    else:   # critical back to low
        e = {"tone": "warn", "title": f"Disk still low: {free:.1f} GB free on C:", "text": f"Better, but under {DISK_LOW_GB} GB"}
    st.setdefault("log", []).append({"id": f"disk:{lv}:{now:%Y%m%d%H%M%S}", "agent": "janitor", "kind": "disk", "t": isos(now), **e})
    if lv in ("low", "critical") and prev in ("ok", "low") and lv != prev:
        auto_clean(st, d, now, free)
    st["log"] = st["log"][-100:]


# Auto-clean: when space drops under a warning line, run the Janitor's own scheduled task now
# (same rules as the 03:00 run), at most once every AUTOCLEAN_COOLDOWN (1 h when under DISK_CRITICAL_GB).
AUTOCLEAN_COOLDOWN = 6 * 3600


JANITOR_PS1 = T.cfg_path("janitor_ps1")
CRITICAL_CLIP_DAYS = 1     # under DISK_CRITICAL_GB, GTA 6 clips go after 1 day instead of 3


def run_janitor(critical=False):
    if not critical:     # the nightly task as it is (clips older than 3 days)
        r = subprocess.run(["schtasks", "/Run", "/TN", T.JANITOR_TASK], capture_output=True, text=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        return r.returncode == 0, (r.stderr or r.stdout).strip()[-200:]
    # almost full: same rules as the task, but clips older than 1 day go too
    try:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW
        subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                          "-File", str(JANITOR_PS1), "-Apply", "-TempDays", "7", "-RecycleDays", "30",
                          "-DownloadsDays", "90", "-ClipDays", str(CRITICAL_CLIP_DAYS)],
                         cwd=str(JANITOR_PS1.parent), creationflags=flags,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        return True, ""
    except Exception as e:
        return False, str(e)[-200:]


def auto_clean(st, d, now, free):
    if not AUTO_CLEAN or not JANITOR_PS1.exists():
        return
    last = d.get("autoclean", 0)
    wait = 3600 if free < DISK_CRITICAL_GB else AUTOCLEAN_COOLDOWN   # almost full: may run again after 1 h
    if time.time() - last < wait:
        return
    d["autoclean"] = time.time()
    critical = free < DISK_CRITICAL_GB
    ok, err = run_janitor(critical)
    st["log"].append({"id": f"autoclean:{now:%Y%m%d%H%M%S}", "agent": "janitor", "kind": "cleaned",
                      "tone": "accent" if ok else "bad", "t": isos(now + dt.timedelta(seconds=1)),
                      "title": ("Started a hard cleanup" if critical else "Started a cleanup early") if ok
                               else "Could not start the cleanup",
                      "text": ((f"{free:.1f} GB free: clips older than {CRITICAL_CLIP_DAYS} day go too, not just 3 days"
                                if critical else f"{free:.1f} GB free, so the Janitor runs now instead of at 03:00") if ok
                               else f"StorageJanitor: {err}")})


def news_items(st):
    items = history_events() + st.get("log", [])
    items.sort(key=lambda e: e["t"], reverse=True)
    return items


def register_aumid():
    """Name the Windows notifications "Agent HQ" with the robot icon (per-user registry, no admin)."""
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{AUMID}") as k:
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "Agent HQ")
            winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, str(ICON_PNG))
    except Exception:
        pass


PS_TOAST = r"""
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml($env:HQ_TOAST_XML)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:HQ_AUMID).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def toast(title, body, agent=""):
    from xml.sax.saxutils import escape, quoteattr
    xml = (f'<toast activationType="protocol" launch={quoteattr(f"http://127.0.0.1:{PORT}/#news")}>'
           f'<visual><binding template="ToastGeneric"><text>{escape(title)}</text><text>{escape(body)}</text>'
           f'<image placement="appLogoOverride" hint-crop="circle" src={quoteattr(ICON_PNG.as_uri())}/>'
           f'</binding></visual></toast>')
    env = {**__import__("os").environ, "HQ_TOAST_XML": xml, "HQ_AUMID": AUMID}
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_TOAST], env=env,
                       capture_output=True, text=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    return r.returncode == 0, r.stderr.strip()[-300:]




def news_tick():
    with NEWS_LOCK:
        T.set_clock()
        st = load_news()
        first = "seen" not in st
        ads_diff(st)
        shop_poll(st)
        disk_check(st)
        items = news_items(st)
        seen = set(st.get("seen", []))
        alerts = {**ALERTS_DEFAULT, **st.get("alerts", {})}
        cutoff = isos(dt.datetime.now() - dt.timedelta(seconds=TOAST_MAX_AGE))
        fresh = [e for e in items if e["id"] not in seen and e["t"] >= cutoff and alerts.get(e["agent"], True)]
        st["seen"] = [e["id"] for e in items]
        save_news(st)
    if first or not NOTIFY:
        return                       # first run: everything so far is history, not news
    for agent in BOT_NAME:
        mine = [e for e in fresh if e["agent"] == agent]
        if len(mine) == 1:
            toast(f"{BOT_NAME[agent]}: {mine[0]['title']}", mine[0]["text"], agent)
        elif mine:
            toast(f"{BOT_NAME[agent]}: {len(mine)} new updates",
                  " · ".join(e["title"] for e in mine[:3]) + (" …" if len(mine) > 3 else ""), agent)


def notifier():
    if NOTIFY:
        register_aumid()
    while True:
        try:
            news_tick()
        except Exception:
            pass
        time.sleep(NEWS_EVERY)


def news_state():
    with NEWS_LOCK:
        st = load_news()
    return {"items": news_items(st)[:60], "alerts": {**ALERTS_DEFAULT, **st.get("alerts", {})},
            "shop": {k: SHOP[k] for k in ("state", "msg", "checked")}}


def watch_info(tid):
    w = WD[tid]
    now_s = time.time()
    return {"manual_off": w["manual_off"], "gave_up": w["gave_up"],
            "restarts_10m": len([r for r in w["restarts"] if now_s - r < CRASH_WINDOW]),
            "last_restart": iso(w["last_restart"])}


def state():
    T.set_clock()
    return {
        "updated": iso(T.now),
        "agents": [safe(clipper_agent, "clipper"), safe(store_agent, "store"), safe(janitor_agent, "janitor")],
        "terminals": [{"id": t["id"], "name": t["name"], "port": t["port"], "icons": t["icons"],
                       "url": f"http://127.0.0.1:{t['port']}", "up": port_up(t["port"]), "project": t["project"],
                       "autostart": load_autostart().get(t["id"], False), "watch": watch_info(t["id"])}
                      for t in TERMINALS],
        "projects": projects(),
        "news": safe_news(),
    }


def safe_news():
    try:
        return news_state()
    except Exception as e:
        return {"items": [], "alerts": dict(ALERTS_DEFAULT), "error": str(e)}


# ---------------------------------------------------------------- terminal control
AUTOSTART = HERE / "autostart.json"          # {"store": true, ...}: started when HQ boots (at Windows logon)
AUTOSTART_DEFAULT = {t["id"]: t["autostart"] for t in TERMINALS}
STOPPABLE = {"python.exe", "pythonw.exe", "node.exe"}   # never kill anything else that holds a port


def load_autostart():
    cfg = dict(AUTOSTART_DEFAULT)
    try:
        cfg.update({k: bool(v) for k, v in json.loads(AUTOSTART.read_text(encoding="utf-8")).items()})
    except Exception:
        pass
    return cfg


def start_terminal(t, manual=False):
    w = WD.get(t["id"]) if "WD" in globals() else None
    if w is not None:
        with WD_LOCK:
            w["last_start"] = time.time()
            if manual:
                w["manual_off"] = False
                w["gave_up"] = False
                w["restarts"] = []
    if port_up(t["port"]):
        return {"ok": True, "already": True}
    if not t["cwd"].exists() or not t["cmd"]:
        return {"ok": False, "error": f"{t['name']}: folder not found. Set its \"dir\" in config.json."}
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW
    subprocess.Popen(t["cmd"], cwd=str(t["cwd"]), creationflags=flags,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    return {"ok": True}


def listener_pids(port):
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
    return {int(m.group(1)) for m in re.finditer(rf"127\.0\.0\.1:{port}\s+\S+\s+LISTENING\s+(\d+)", out)}


def image_name(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout
    m = re.match(r'"([^"]+)"', out.strip())
    return m.group(1).lower() if m else ""


def stop_terminal(t):
    with WD_LOCK:
        WD[t["id"]]["manual_off"] = True      # the watchdog leaves it off until you press Start
    pids = listener_pids(t["port"])
    if not pids:
        return {"ok": True, "already": True}
    skipped = []
    for pid in pids:
        name = image_name(pid)
        if name in STOPPABLE:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            skipped.append(f"{name or '?'} ({pid})")
    if skipped:
        return {"ok": False, "error": "port held by " + ", ".join(skipped) + "; not stopped"}
    return {"ok": True}


# Watchdog: a switched-on terminal that dies comes back, unless you pressed Stop.
WATCH_EVERY = 20          # seconds between checks
GRACE = 60                # seconds a fresh start gets before it counts as down
MAX_RESTARTS = 3          # within CRASH_WINDOW, then give up until you press Start
CRASH_WINDOW = 600
WD = {t["id"]: {"manual_off": False, "last_start": 0.0, "misses": 0, "restarts": [], "gave_up": False,
                "last_restart": None} for t in TERMINALS}
WD_LOCK = threading.Lock()


def watchdog():
    while True:
        time.sleep(WATCH_EVERY)
        cfg = load_autostart()
        for t in TERMINALS:
            w = WD[t["id"]]
            with WD_LOCK:
                if not cfg.get(t["id"]) or w["manual_off"] or w["gave_up"]:
                    w["misses"] = 0
                    continue
                if port_up(t["port"]):
                    w["misses"] = 0
                    continue
                if time.time() - w["last_start"] < GRACE:
                    continue
                w["misses"] += 1
                if w["misses"] < 2:          # down on two checks in a row, not just a slow reload
                    continue
                now_s = time.time()
                w["restarts"] = [r for r in w["restarts"] if now_s - r < CRASH_WINDOW]
                if len(w["restarts"]) >= MAX_RESTARTS:
                    w["gave_up"] = True
                    continue
                w["restarts"].append(now_s)
                w["last_restart"] = dt.datetime.now()
                w["misses"] = 0
            try:
                start_terminal(t)
            except Exception:
                pass


def boot_autostart():
    time.sleep(5)   # let the desktop settle after logon
    cfg = load_autostart()
    for t in TERMINALS:
        if cfg.get(t["id"]):
            try:
                start_terminal(t)
            except Exception:
                pass


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(HERE / "static"), **k)

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlparse(self.path).path == "/api/state":
            return self.send_json(state())
        return super().do_GET()

    def do_POST(self):
        # same-origin JSON only, so another website can't start processes through localhost
        origin = self.headers.get("Origin", "")
        if (origin and urlparse(origin).netloc != self.headers.get("Host", "")) \
                or "application/json" not in self.headers.get("Content-Type", ""):
            return self.send_json({"ok": False, "error": "forbidden"}, 403)
        path = urlparse(self.path).path
        if path == "/api/news/test":
            ok, err = toast("Agent HQ: test alert", "Bot announcements will pop up like this.")
            return self.send_json({"ok": ok, "error": err})
        if path == "/api/news/alerts":
            try:
                body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 1024)) or b"{}")
                agent, on = body["agent"], body["on"]
                if agent not in ALERTS_DEFAULT or not isinstance(on, bool):
                    raise ValueError
            except Exception:
                return self.send_json({"ok": False, "error": "bad request"}, 400)
            with NEWS_LOCK:
                st = load_news()
                st.setdefault("alerts", {})[agent] = on
                save_news(st)
            return self.send_json({"ok": True, "on": on})
        m = re.fullmatch(r"/api/terminal/(\w+)/(start|stop|autostart)", path)
        t = next((t for t in TERMINALS if m and t["id"] == m.group(1)), None)
        if not t:
            return self.send_json({"ok": False, "error": "unknown terminal"}, 404)
        action = m.group(2)
        if action == "start":
            return self.send_json(start_terminal(t, manual=True))
        if action == "stop":
            return self.send_json(stop_terminal(t))
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 1024)) or b"{}")
            on = body["on"]
            if not isinstance(on, bool):
                raise ValueError
        except Exception:
            return self.send_json({"ok": False, "error": "bad request"}, 400)
        cfg = load_autostart()
        cfg[t["id"]] = on
        AUTOSTART.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
        return self.send_json({"ok": True, "on": on})

if __name__ == "__main__":
    print(f"Agent HQ on http://127.0.0.1:{PORT}" + ("  (demo data: copy config.example.json to config.json to use yours)" if T.DEMO else ""), flush=True)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)   # fails here if HQ already runs
    if "--open" in sys.argv:
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{PORT}")
    threading.Thread(target=boot_autostart, daemon=True).start()
    threading.Thread(target=watchdog, daemon=True).start()
    threading.Thread(target=notifier, daemon=True).start()
    srv.serve_forever()
