"""Demo data for Agent HQ, so the page looks alive before you connect your own bots.

Used only when config says "demo": true (config.example.json does). Writes made-up files into demo/
with dates relative to now, so nothing ever looks stale. Every name and number here is invented.
"""
import datetime as dt
import json
import os
import time
from pathlib import Path

EVERY = 30 * 60   # rewrite at most every 30 minutes

STREAMERS = ["PixelPilot", "NightDriver", "CasualCarl"]
CLIPS = [
    ("PixelPilot", "He found a hidden garage under the pier", 41),
    ("NightDriver", "Chat bet he could not land the jump", 33),
    ("PixelPilot", "The police chase that ended in a car wash", 52),
    ("CasualCarl", "He tried fishing and caught a shopping cart", 29),
    ("NightDriver", "Fastest heist of the stream", 46),
    ("CasualCarl", "The NPC that would not stop following him", 38),
    ("PixelPilot", "Speedrun of the whole beach map", 57),
    ("NightDriver", "He parked a boat on the highway", 31),
]


def slug(s):
    return "-".join("".join(c if c.isalnum() else " " for c in s.lower()).split())


def write(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data if isinstance(data, str) else json.dumps(data, indent=1), encoding="utf-8")


def refresh(root, force=False):
    root = Path(root)
    stamp = root / ".generated"
    if not force and stamp.exists() and time.time() - stamp.stat().st_mtime < EVERY:
        return
    now = dt.datetime.now().replace(microsecond=0)
    ts = lambda d: (now - d).timestamp()

    # ---- clipper: activity feed, posted Shorts, who is live
    clips = root / "clipper"
    events = []
    for i, (who, title, secs) in enumerate(CLIPS):
        t = ts(dt.timedelta(hours=3 + i * 17))
        events.append({"t": t - 600, "kind": "read", "streamer": who, "text": "read minutes 12-24, 2 picks"})
        events.append({"t": t, "kind": "clip", "streamer": who, "text": f"clip {i + 1} ({secs}s, ✓ sync verified): {title}"})
    events.append({"t": ts(dt.timedelta(minutes=8)), "kind": "read", "streamer": "PixelPilot",
                   "text": "recording, read minutes 0-12, 1 pick"})
    events.sort(key=lambda e: e["t"])
    write(clips / "activity.jsonl", "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n")
    posted = {f"demo/clip_{i + 1:02d}_{slug(title)[:40]}.mp4": {"state": "posted", "t": ts(dt.timedelta(hours=2 + i * 17)),
                                                                  "url": "https://www.youtube.com/"}
              for i, (_, title, _) in enumerate(CLIPS[:5])}
    write(clips / "posted.json", posted)
    write(clips / "watchlist_status.json", {
        "updated": now.timestamp(), "max_live": 2,
        "streamers": [{"name": "PixelPilot", "status": "live, recording", "url": "https://www.twitch.tv/"},
                      {"name": "NightDriver", "status": "offline", "url": "https://www.twitch.tv/"},
                      {"name": "CasualCarl", "status": "offline", "url": "https://www.youtube.com/"}]})
    write(clips / "rotator.pid", str(os.getpid()))   # HQ itself stands in for the clipper process

    # ---- store: the Ads bot's daily refresh
    run = now.replace(hour=8, minute=2, second=0)
    if now < run + dt.timedelta(minutes=30):
        run -= dt.timedelta(days=1)
    orders = [{"id": f"#10{20 - i}", "date": (now - dt.timedelta(days=d)).strftime("%Y-%m-%d"), "total": tot,
               "status": st} for i, (d, tot, st) in enumerate([(0, 34.99, "Unfulfilled"), (1, 24.99, "Fulfilled"),
                                                               (3, 49.98, "Fulfilled"), (6, 19.99, "Fulfilled")])]
    write(root / "store" / "snapshot.json", {
        "store": "Demo Store", "domain": "your-store.myshopify.com", "updated": now.strftime("%Y-%m-%d"),
        "orders": orders, "all_time": {"orders": 20, "sales": 640.0},
        "pricing": {"cut_rule_spend_no_purchase": 40},
        "meta_live": {
            "updated": run.strftime("%Y-%m-%d %H:%M"), "campaign": "Demo campaign", "budget": "$10 a day",
            "status": "2 ads delivering", "note": "Demo numbers.",
            "rows": [{"ad": "Video 1: product close-up", "spend": 14.20, "clicks": 38, "add_to_cart": 5,
                      "purchases": 1, "shopify_orders": 1, "shopify_revenue": 34.99},
                     {"ad": "Video 2: unboxing", "spend": 9.85, "clicks": 21, "add_to_cart": 2,
                      "purchases": 0, "shopify_orders": 0, "shopify_revenue": 0}]}})

    # ---- janitor: one cleanup log per night
    logs = root / "janitor" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    for f in logs.glob("run-*.log"):
        f.unlink()
    free = 61.0
    for d in range(6, -1, -1):
        t = (now - dt.timedelta(days=d)).replace(hour=3, minute=0, second=0)
        if t > now:
            continue
        freed = [0.42, 1.31, 0.18, 2.05, 0.77, 0.36, 1.12][d]
        free += freed - 0.9
        write(logs / f"run-{t:%Y%m%d-%H%M%S}.log", "\n".join([
            f"Storage Janitor  {t:%Y-%m-%d %H:%M}  mode: APPLY",
            f"Free space on C: before: {free - freed:.2f} GB",
            f"[User temp] 212 files older than 7 d, {freed * 0.3:.2f} GB deleted",
            f"[GTA 6 clips] 9 files older than 3 d, {freed * 0.7:.2f} GB deleted",
            "[Recycle Bin] 3 items binned over 30 d ago, 0 KB purged",
            f"Freed: {freed:.2f} GB across 224 items",
            f"Free space on C: after: {free:.2f} GB", ""]))

    # ---- Obsidian vault: one project note per bot
    notes = {"YouTube Shorts": ("active", ["Posted 5 Shorts this week", "Added a third streamer to the watch list"]),
             "Online store": ("active", ["Ads bot refreshed Meta and Shopify numbers", "Cut one ad that spent $40 with no sale"]),
             "PC Storage": ("active", ["Janitor freed 1.1 GB overnight", "Clips now go after 3 days"])}
    for name, (status, logs_) in notes.items():
        lines = [f"- **{(now - dt.timedelta(days=i * 2)).date()}**: {txt}" for i, txt in enumerate(logs_)]
        write(root / "vault" / "Projects" / f"{name}.md",
              f"---\nproject: {name}\nstatus: {status}\nupdated: {now.date()}\n---\n\n# {name}\n\nDemo note.\n\n## Log\n" + "\n".join(lines) + "\n")
    write(stamp, now.isoformat())


if __name__ == "__main__":
    refresh(Path(__file__).resolve().parent / "demo", force=True)
    print("demo data written to demo/")
