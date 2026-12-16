"""Agent tracker: writes an output & progress view of your agents into Obsidian.

Agents covered:
  - GTA 6 clipper (rotator + live clipper)  -> ~/GTA6-Clips
  - Store terminal daily Meta refresh        -> ~/Store-Terminal/snapshot.json
  - Storage janitor                          -> ~/StorageJanitor/logs

Read-only on every source. The only file it writes is the vault note below, and only
between the <!-- auto: agent-tracker --> markers.
"""
import datetime as dt
import json
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path.home()


def load_config():
    """Your config.json if you made one, else config.example.json (which runs in demo mode)."""
    for name in ("config.json", "config.example.json"):
        p = HERE / name
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return {}


CFG = load_config()
DEMO = bool(CFG.get("demo"))
DEMO_DIR = HERE / "demo"
UNSET = HERE / ".not-set-up"          # stands in for a folder you left empty in the config


def cfg_path(key):
    """A folder or file from the config. ~ means your home folder; a relative path means this folder."""
    return cfg_path_value(CFG.get(key))


def cfg_path_value(v):
    if not v:
        return UNSET
    p = Path(str(v)).expanduser()
    return p if p.is_absolute() else HERE / p


if DEMO:
    CLIPS = DEMO_DIR / "clipper"
    STORE_SNAPSHOT = DEMO_DIR / "store" / "snapshot.json"
    JANITOR_LOGS = DEMO_DIR / "janitor" / "logs"
    VAULT = DEMO_DIR / "vault"
else:
    CLIPS = cfg_path("clipper_dir")
    STORE_SNAPSHOT = cfg_path("store_snapshot")
    JANITOR_LOGS = cfg_path("janitor_logs")
    VAULT = cfg_path("vault")
JANITOR_TASK = CFG.get("janitor_task") or "StorageJanitor"
NOTE = VAULT / "Agents.md"


def source_ok(key):
    """True when this bot's data exists, so its card can show real numbers instead of 'not set up'."""
    return {"clipper": CLIPS, "store": STORE_SNAPSHOT, "janitor": JANITOR_LOGS}[key].exists()


START, END = "<!-- auto: agent-tracker -->", "<!-- /auto -->"
DAYS = 7

def set_clock():
    """Reset 'now'; Agent HQ imports this module and calls it before every read."""
    global now, today, day_list
    now = dt.datetime.now()
    today = now.date()
    day_list = [today - dt.timedelta(days=i) for i in range(DAYS - 1, -1, -1)]
    if DEMO:
        import demo_data   # writes fresh demo files (dates relative to now) at most every 30 minutes
        demo_data.refresh(DEMO_DIR)


set_clock()


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def fmt(t):
    if t is None:
        return "never"
    if t.date() == today:
        return t.strftime("today %H:%M")
    if t.date() == today - dt.timedelta(days=1):
        return t.strftime("yesterday %H:%M")
    return t.strftime("%b %d %H:%M")


def bar(n, top, width=20, ch="█"):
    if top <= 0 or n <= 0:
        return ""
    return ch * max(1, round(width * n / top))


def pid_alive(pid):
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True, timeout=10).stdout
        return str(pid) in out
    except Exception:
        return False


def task_info(name):
    ps = (f"$i = Get-ScheduledTaskInfo -TaskName '{name}' -ErrorAction SilentlyContinue; "
          "if ($i) { '{0:o}|{1}|{2:o}' -f $i.LastRunTime, $i.LastTaskResult, $i.NextRunTime }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        last, result, nxt = out.split("|")
        p = lambda s: dt.datetime.fromisoformat(s[:19]) if s and not s.startswith("0001") else None
        return p(last), int(result), p(nxt)
    except Exception:
        return None, None, None


# ---------------------------------------------------------------- clipper
def clipper():
    made, failed, per_streamer = Counter(), Counter(), Counter()
    seen_made, seen_fail = set(), set()
    last_event = None
    act = CLIPS / "activity.jsonl"
    if act.exists():
        for line in act.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                e = json.loads(line)
            except Exception:
                continue
            t = dt.datetime.fromtimestamp(e.get("t", 0))
            last_event = max(last_event or t, t)
            kind, text, who = e.get("kind"), e.get("text", ""), e.get("streamer", "?")
            if kind == "clip" and "✓ sync verified" in text:
                title = text.split("):", 1)[-1].strip()
                if (who, title) not in seen_made:
                    seen_made.add((who, title))
                    made[t.date()] += 1
                    if t.date() >= day_list[0]:
                        per_streamer[who] += 1
            elif kind == "fail":
                if (who, text) not in seen_fail:
                    seen_fail.add((who, text))
                    failed[t.date()] += 1

    posted = Counter()
    for v in (jload(CLIPS / "posted.json", {}) or {}).values():
        if v.get("state") == "posted" and v.get("t"):
            posted[dt.datetime.fromtimestamp(v["t"]).date()] += 1

    ws = jload(CLIPS / "watchlist_status.json", {}) or {}
    checked = dt.datetime.fromtimestamp(ws["updated"]) if ws.get("updated") else None
    streamers = ws.get("streamers", [])
    live = [s["name"] for s in streamers if s.get("status") not in ("offline", None)]
    pid = (CLIPS / "rotator.pid").read_text().strip() if (CLIPS / "rotator.pid").exists() else ""
    alive = pid.isdigit() and pid_alive(int(pid))
    fresh = checked and (now - checked) < dt.timedelta(minutes=15)

    if alive and fresh:
        health = "🟢 running"
    elif alive:
        health = "🟡 running, watchlist stale"
    else:
        health = "🔴 stopped"
    return dict(made=made, failed=failed, posted=posted, per_streamer=per_streamer,
                live=live, watching=len(streamers), checked=checked, last_event=last_event,
                health=health)


# ---------------------------------------------------------------- store
def store():
    snap = jload(STORE_SNAPSHOT, {}) or {}
    ml = snap.get("meta_live", {}) or {}
    last = None
    try:
        last = dt.datetime.strptime(ml.get("updated", ""), "%Y-%m-%d %H:%M")
    except ValueError:
        pass
    due = dt.datetime.combine(today, dt.time(8, 2))
    nxt = due if now < due else due + dt.timedelta(days=1)
    expected = due if now >= due + dt.timedelta(minutes=30) else due - dt.timedelta(days=1)
    rows = [r for r in ml.get("rows", []) if r.get("ad") != "Unattributed"]
    tot = lambda k: sum((r.get(k) or 0) for r in rows)
    status = ml.get("status", "")
    if last is None or last < expected - dt.timedelta(minutes=30):
        health = "🔴 missed last run"
    elif re.search(r"not delivering|needs credit|rejected|error", status, re.I):
        health = "🟡 ran, ads blocked"
    else:
        health = "🟢 ok"
    return dict(last=last, next=nxt, health=health, status=status, campaign=ml.get("campaign", ""),
                spend=tot("spend"), clicks=tot("clicks"), atc=tot("add_to_cart"),
                purchases=tot("purchases"), orders=sum((r.get("shopify_orders") or 0) for r in ml.get("rows", [])),
                revenue=sum((r.get("shopify_revenue") or 0) for r in ml.get("rows", [])),
                all_time=snap.get("all_time", {}), cut=(snap.get("pricing") or {}).get("cut_rule_spend_no_purchase"))


# ---------------------------------------------------------------- janitor
def janitor():
    runs = []
    for f in sorted(JANITOR_LOGS.glob("run-*.log")):
        txt = f.read_text(encoding="utf-8", errors="replace")
        if "mode: APPLY" not in txt:
            continue
        m = re.search(r"run-(\d{8})-(\d{6})", f.name)
        t = dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        freed = re.search(r"Freed: ([\d.]+) (GB|MB|KB)", txt)
        gb = 0.0
        if freed:
            gb = float(freed.group(1)) / {"GB": 1, "MB": 1024, "KB": 1024 ** 2}[freed.group(2)]
        after = re.search(r"after: ([\d.]+) GB", txt)
        runs.append(dict(t=t, freed=gb, free=float(after.group(1)) if after else None))
    if DEMO:   # demo: pretend the nightly 03:00 task ran fine
        last_run = runs[-1]["t"] if runs else None
        result = 0
        nxt = dt.datetime.combine(today + dt.timedelta(days=1), dt.time(3, 0))
    else:
        last_run, result, nxt = task_info(JANITOR_TASK)
    if result is None:
        health = "🔴 task missing"
    elif result != 0:
        health = f"🔴 last run failed ({result})"
    elif last_run and now - last_run > dt.timedelta(hours=26):
        health = "🟡 overdue"
    else:
        health = "🟢 ok"
    # one point per day: the last run of that day
    per_day = {}
    for r in runs:
        per_day[r["t"].date()] = r
    week = [r for r in runs if r["t"].date() >= day_list[0]]
    return dict(runs=runs, per_day=per_day, last=last_run, next=nxt, health=health,
                freed_week=sum(r["freed"] for r in week))


# ---------------------------------------------------------------- render
def render():
    c, l, j = clipper(), store(), janitor()
    out = [f"_Updated {now:%Y-%m-%d %H:%M} by `agent-tracker.py`_", ""]

    made_today, posted_today = c["made"][today], c["posted"][today]
    live = ", ".join(c["live"]) if c["live"] else "nobody live"
    last_j = j["runs"][-1] if j["runs"] else None
    out += [
        "| Agent | Health | Last activity | Next run | Output |",
        "|---|---|---|---|---|",
        f"| 🎬 GTA 6 clipper | {c['health']} | {fmt(c['last_event'])} | always on, {c['watching']} streamers ({live}) "
        f"| {made_today} clip{'' if made_today == 1 else 's'} today, {posted_today} posted |",
        f"| 🛍️ Store Meta refresh | {l['health']} | {fmt(l['last'])} | {fmt(l['next'])} "
        f"| ${l['spend']:.2f} spent, {l['purchases']} sales |",
        f"| 🧹 Storage janitor | {j['health']} | {fmt(j['last'])} | {fmt(j['next'])} "
        f"| {(last_j['freed'] if last_j else 0):.2f} GB freed last run, "
        f"{(last_j['free'] if last_j and last_j['free'] else 0):.1f} GB free |",
        "",
    ]

    # clipper section
    top = max([c["made"][d] for d in day_list] + [c["posted"][d] for d in day_list] + [1])
    week_made = sum(c["made"][d] for d in day_list)
    week_posted = sum(c["posted"][d] for d in day_list)
    week_failed = sum(c["failed"][d] for d in day_list)
    out += [f"### 🎬 Clipper: last {DAYS} days",
            f"**{week_made}** clips made · **{week_posted}** posted · **{week_failed}** failed renders"
            + (f" · post rate {100 * week_posted / week_made:.0f}%" if week_made else ""), "",
            "```", "        made                     posted"]
    for d in day_list:
        m, p = c["made"][d], c["posted"][d]
        out.append(f"{d:%a %d}  {bar(m, top):<20} {m:>3}   {bar(p, top, ch='▓'):<20} {p:>3}")
    out += ["```", ""]
    if c["per_streamer"]:
        out += ["| Streamer | Clips (7 d) |", "|---|---|"]
        out += [f"| {s} | {n} |" for s, n in c["per_streamer"].most_common()]
        out.append("")

    # store section
    at = l["all_time"]
    out += [f"### 🛍️ Store ads: {l['campaign'] or 'no campaign'}",
            f"| Spend | Clicks | Add to cart | Meta sales | Shopify orders | Revenue |",
            "|---|---|---|---|---|---|",
            f"| ${l['spend']:.2f} | {l['clicks']} | {l['atc']} | {l['purchases']} | {l['orders']} | ${l['revenue']:.2f} |",
            ""]
    if l["cut"]:
        out.append(f"Spend toward the ${l['cut']} no-sale cut line: `{bar(min(l['spend'], l['cut']), l['cut'])}` "
                   f"{100 * min(l['spend'], l['cut']) / l['cut']:.0f}%")
    if l["status"]:
        out.append(f"> Status: {l['status']}")
    if at:
        out.append(f"Store all-time: {at.get('orders', 0)} orders, ${at.get('sales', 0):.2f}, last order {at.get('last_order', '?')}.")
    out.append("")

    # janitor section
    out += [f"### 🧹 Storage janitor: {j['freed_week']:.2f} GB freed in {DAYS} days", "", "```",
            "        free space on C:"]
    frees = [j["per_day"][d]["free"] for d in day_list if d in j["per_day"] and j["per_day"][d]["free"]]
    lo = min(frees) - 2 if frees else 0
    hi = max(frees) if frees else 1
    for d in day_list:
        r = j["per_day"].get(d)
        if r and r["free"]:
            out.append(f"{d:%a %d}  {bar(r['free'] - lo, hi - lo):<20} {r['free']:5.1f} GB  (freed {r['freed']:.2f})")
        else:
            out.append(f"{d:%a %d}  {'·':<20}   no run")
    out += ["```"]
    return "\n".join(out)


def write_note(block):
    if NOTE.exists():
        text = NOTE.read_text(encoding="utf-8")
        a, b = text.find(START), text.find(END, text.find(START))
        if a == -1 or b == -1:
            raise SystemExit(f"Markers missing in {NOTE}; not touching it.")
        text = text[: a + len(START)] + "\n" + block + "\n" + text[b:]
        text = re.sub(r"^updated: .*$", f"updated: {today}", text, count=1, flags=re.M)
    else:
        text = (f"---\ntags: [hub, agents]\nupdated: {today}\n---\n\n# Agents\n\n"
                "Output & progress of the agents that run on their own. "
                "Refreshed by `agent-tracker.py` in Agent HQ.\n"
                "Everything between the auto markers is overwritten; write notes below them.\n\n"
                f"{START}\n{block}\n{END}\n\n## My notes\n")
    NOTE.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    if VAULT == UNSET or not VAULT.exists():
        raise SystemExit("No Obsidian vault set: put its folder in config.json as \"vault\".")
    write_note(render())
    print(f"Wrote {NOTE}")
