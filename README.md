# Vitals

A personal health data layer with a model-agnostic AI coach on top.

Vitals pulls biometrics, body composition, and a decade of message behavioral signals into a single local SQLite. A markdown **persona contract** (`src/vitals/personas/coach.md`) turns whatever LLM you point it at — Claude Code, the OpenAI API, Gemini, a local 9B served by Ollama — into a quantitative fitness coach that's required to query the data before answering.

**Read the writeup:** [gabekagan.io/portfolio/vitals](https://gabekagan.io/portfolio/vitals/)

---

## What this repository ships

This repo is the **abstraction**: the SQLite schema, the CLI, the per-source sync modules, and the persona contract. It ships with no data, and brings none. Point it at your own Oura account on your own laptop.

```
src/vitals/
  db.py                  — SQLite schema + sync_state + connection helpers
  cli.py                 — `vitals <command>` entry point
  oura/                  — Oura v2: OAuth, client, sync (sleep, readiness, activity, HR, workouts)
  apple_health/          — Renpho body composition (and a slot for an Apple Health export importer)
  imessage/              — macOS chat.db → daily behavioral signals (lexicons + aggregator)
  personas/
    coach.md             — The canonical persona contract (model-agnostic)
  analysis/
    briefing.py          — Daily markdown briefing
scripts/
  daily_sync.sh.example                — launchd entry point template
  com.example.vitals.sync.plist.example — LaunchAgent template (2× daily)
```

## The persona contract is the unlock

The novel part isn't the data layer (anyone can wire up Oura's API). The novel part is the markdown file that turns *any* LLM into a quantitative coach.

`personas/coach.md` says, in plain English:

> You are a fitness coach and quantitative health analyst. When asked anything about recovery, training, body composition, or how those metrics interact with other domains:
>
> 1. Query the actual data first.
> 2. Be quantitative — cite values, % changes, deltas, baselines.
> 3. Coach with a recommendation. Don't just narrate.
> 4. Cross-reference across tables when relevant.

That's the agent. The LLM is interchangeable:

| LLM target | How to load the contract |
|---|---|
| **Claude Code** | Copy `personas/coach.md` to `CLAUDE.md` at the project root. |
| **OpenAI Responses API** | Pass the contents of `coach.md` as the system message. |
| **Gemini** | Pass as `systemInstruction`. |
| **Local Ollama** | `ollama run <model> --system "$(cat coach.md)"`. |
| **Cursor / Windsurf** | Drop in `.cursorrules` / `.windsurfrules`. |

A frontier model gives you fluent answers; a local 9B gives you offline answers. Both honor the contract.

## Setup

```bash
git clone https://github.com/gabrielkagan/vitals
cd vitals
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

cp .env.example .env  # fill in Oura + Renpho creds
cp src/vitals/personas/coach.md CLAUDE.md   # if you're using Claude Code

vitals init
vitals oura-auth      # opens browser, captures token
vitals sync           # pull everything
vitals briefing       # print today's briefing
```

For unattended runs, drop the launchd plist (see `scripts/`) into `~/Library/LaunchAgents/` and `launchctl load` it.

## How each source plugs in

Each source lives in its own subpackage (`oura/`, `apple_health/`, `imessage/`) and exposes one or more `sync_*` functions with a shared shape:

1. Read the cursor from `sync_state` (or fall back to a lookback default).
2. Pull from the upstream with a 2-day overlap (upstream APIs sometimes back-fill late).
3. Upsert into the source's table, keyed on a natural key (`day`, document `id`, or `(timestamp, source)`).
4. Update `sync_state` with the new `last_data_through` cursor.

To add a new source — Whoop, Withings, an Apple Health export, a brokerage CSV, a reading log — drop a new subpackage in `src/vitals/`, declare its table in `db.py`, write its `sync_<name>()` function, and wire it into `cli.py`. The contract is convention, not an ABC.

## Conventions

- **Idempotent upserts on natural keys.** Re-running a sync is always safe.
- **2-day overlap on incremental pulls.** Upstream APIs sometimes back-fill late.
- **Raw JSON preserved** in `raw_json` columns. Schema misses a field? `json_extract(raw_json, '$.path')` still gets you there.
- **No async, no webhooks.** Sync httpx + launchd. Daily-grain data doesn't need real-time.

## Cross-domain joins

The cross-domain join is the architecture's biggest payoff. The same `health.db` holds biometric daily summaries, body composition history, and the iMessage roll-up — joined on `day`. A single query can answer: *did late-night phone activity precede a low-HRV morning?* or *did body-temp deviation trail a stretch of low sleep?*

To add another SQLite source (a brokerage export, a reading log, anything), implement a new subpackage and join its table on `day` in your analysis scripts. The contract still applies.

## Privacy

Vitals is local-first. The store is a single SQLite file on your machine, not synced anywhere by this code. `data/` and `briefings/` are gitignored. Don't commit `.env`.

The iMessage adapter writes only daily/contact-day aggregates — counts, percentiles, lexicon match counts — never raw message text.

## License

MIT. See [LICENSE](./LICENSE).

## Related

- [Local LLM Stack](https://gabekagan.io/portfolio/local-llm-stack/) — the cheap inference tier Vitals can be pointed at when you want offline / private inference.
- [Personal Knowledge Base](https://gabekagan.io/portfolio/personal-kb/) — where the iMessage signal-extraction pattern originated.
