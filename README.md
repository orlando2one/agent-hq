# Agent HQ

One local page for all my agents and terminals: see what each bot did today, start or stop each
dashboard, get Windows notifications for new sales or finished clips, and jump to the matching Obsidian note.

It watches three bots (GTA 6 clipper, store/ads refresh, storage janitor) and three terminals
(clipper dashboard, store terminal, trading dashboard). `agent-tracker.py` reads the same sources and
writes an `Agents.md` summary into an Obsidian vault, so the page and the note always agree.

Read-only on every source. Runs only on `127.0.0.1`.

## Run it

Windows, Python 3.10+. No packages to install.

1. Optional: copy `config.example.json` to `config.json` and point it at your folders and Obsidian vault.
2. Optional: live Shopify sales. Create `shopify.json` next to `hq_server.py` (see the comment in `hq_server.py`). It is git-ignored.
3. Run `start_hq.bat`, or `python hq_server.py`, then open http://127.0.0.1:8760.

Refresh the Obsidian note on its own with `python agent-tracker.py`.

Related repos: `gta6-clipper`, `shopify-store-terminal`,
`day-trading-dashboard`, `storage-janitor`.
