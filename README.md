# RVIS-LUG-Bot

**RVIS-LUG-Bot** is an open-source, self-hosted Discord bot template built for LEGO User Groups (LUGs). It combines computer-vision part/minifig identification, live market pricing, LEGO catalog lookups, Google Calendar event syncing, community engagement/anniversary tracking, social media publishing queues, and monthly newsletter automation.

> **Important: Self-Hosted Project Template**
> This repository is a **self-hosted project template** — it will **not** work out of the box simply by cloning and running it. You must create your own Discord Bot Application, copy `.env.example` to `.env`, configure your server's Channel/Role IDs, and supply API keys for the external services you choose to enable.
>
> **Just want photo identification, pricing, and catalog lookups without self-hosting?**
> You can add the hosted public version (**RVIS-LITE**) directly to your Discord server here:
> **https://rva-lug.com/rvis-lite-lego-discord-bot/**

---

## Supported External Services

RVIS-LUG-Bot is modular by design. Only a **Discord Bot Token** is strictly required; every external integration below is optional and activates automatically once its environment variables (and feature flags, where applicable) are configured.

| Service | Required? | What It Powers | What You Need |
| :--- | :--- | :--- | :--- |
| **Discord Developer Portal** | **Required** | Bot runtime, slash/prefix commands, events | `DISCORD_TOKEN` + **Server Members** & **Message Content** Privileged Intents |
| **Brickognize** (`brickognize.com`) | Optional (No key) | Photo-based LEGO part, minifigure, and set recognition in `#brickognize` | Configure `*_BRICKOGNIZE_CHANNEL_ID` (no API key required) |
| **API4Bricks** (`api4bricks.com`) | Optional | Live market price guides & sold medians across Free and paid API4Bricks tiers ([docs](https://api.api4bricks.com/docs)); Free tier supports roughly 2 lookups per 10 seconds (2 API calls per lookup) | `API4BRICKS_API_KEY` |
| **Rebrickable** (`rebrickable.com`) | Optional | `!set`, `!setfigs`, `!alternates`, minifig set appearances | Free `REBRICKABLE_API_KEY` |
| **Brickset** (`brickset.com`) | Optional | `!instructions` PDFs, set MSRP/retirement metadata, minifig cross-ref | Free `BRICKSET_API_KEY` |
| **Google Calendar (ICS)** | Optional | `!syncevents` Discord Scheduled Event sync & newsletter calendar | Public or secret `.ics` URL (`GOOGLE_CALENDAR_ICS_URL`) |
| **WordPress (REST API)** | Optional | Permanent image hosting, `!website` digests, blog newsletters | `WP_SITE_URL`, `WP_USERNAME`, `WP_APP_PASSWORD`, `WP_NEWS_CATEGORY_ID` |
| **Bluesky (AT Protocol)** | Optional | Social queue cross-posting to Bluesky | `BLUESKY_HANDLE`, `BLUESKY_APP_PASSWORD` |
| **Meta Graph API** | Optional | Social queue cross-posting to Facebook & Instagram | `META_PAGE_ID`, `META_IG_USER_ID`, `META_SYSTEM_USER_TOKEN` |
| **Sender.net** (`sender.net`) | Optional | `/newsletter` HTML email campaign dispatch | `SENDER_API_KEY`, `SENDER_FROM_NAME`, `SENDER_FROM_EMAIL` |
| **Make.com Webhook** | Optional | Custom webhook automation on approved social posts | `MAKE_WEBHOOK_URL` + `ENABLE_MAKE_WEBHOOK=true` |

---

## Quick-Start Setup Checklist

### 1. Create Your Discord Bot Application
1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) and create a new application.
2. Under **Bot**, enable these **Privileged Gateway Intents**:
   - **Server Members Intent**
   - **Message Content Intent**
3. Copy your Bot Token.
4. Under **OAuth2 -> URL Generator**, select `bot` and `applications.commands`, grant the permissions your enabled modules need (e.g., Send Messages, Embed Links, Attach Files, Read Message History, Add Reactions, Manage Roles, Manage Events), and invite the bot to your server.

### 2. Configure `.env`
```bash
cp .env.example .env
```
At a minimum, set:
- `ENVIRONMENT` (`testing` or `production`)
- `DISCORD_TOKEN`
- `OWNER_DISCORD_ID`
- `TEST_GUILD_ID` and/or `PROD_GUILD_ID`
- `LUG_NAME`, `LUG_TIMEZONE`, `LUG_DEFAULT_LOCATION`
- Any channel/role IDs and API keys for the modules you want to use.

At startup, `main.py` logs an **Integration Status** table showing exactly which services are `ENABLED` vs. `DISABLED`.

### 3. Enable Optional Feature Flags (Opt-In)
Heavyweight server-management features are **disabled by default** so the bot never unexpectedly modifies channels or roles on first boot. Enable them in `.env` only when ready:
- `ENABLE_SERVER_AUDITING=true` — Logs role, channel, member, voice, ban, and invite events to your audit thread.
- `ENABLE_MEE6_REPLACEMENT=true` — Onboarding welcome DMs, rules-reaction verification, and invite tracking.
- `ENABLE_PROGRESSIVE_UNLOCKING=true` — 4-tier progressive channel unlocking based on message activity.
- `ENABLE_INACTIVITY_PURGE=true` — Daily sweep tagging members inactive longer than `INACTIVITY_DAYS_THRESHOLD` days.
- `ENABLE_NEWSLETTER_AUTOMATION=true` — Enables `/newsletter` drafting and dispatch.
- `ENABLE_MAKE_WEBHOOK=true` — Enables Make.com webhook dispatch for approved social posts.

### 4. Customize Build Challenges (Optional)
If using `/newsletter`, edit [`build_challenges.json`](build_challenges.json) with your LUG's monthly build challenge schedule (`"YYYY-MM"` keys).

### 5. Run the Bot

**Local / Virtual Environment (Python 3.11+):**
```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

**Docker:**
```bash
touch bot_data.db
docker compose up -d --build
```

**Linux `systemd` Service:**
Copy `rvis-bot.service.example` to `/etc/systemd/system/rvis-bot.service`, update `User`, `WorkingDirectory`, and `ExecStart`, then run:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now rvis-bot
```

---

## Core Commands Overview

- **Member & Catalog:** `/help`, `/stats`, `/createevent`, `!set <num>`, `!setfigs <num>`, `!alternates <num>`, `!instructions <num>`, `/brickognize_tos`
- **Social & Content (Admin / Contributor):** `!newpost`, `!website`, `/newsletter`
- **Admin Utilities:** `!syncevents`, `!engagement`, `!checkinactivereactions`, `/setup_brickognize_panel`, `/sync_commands`, `!postrules`, `!welcomemembers`, `/provision_categories`
- **Server Owner Utilities:** `!databaserepair`, `!getuserdates`, `!exportchannels`, `!checkanniversaries`, `!checkinactivity`, `!kickinactiveusers`, `/batchroleassign`, `/resetstats` (test server), `!usermod` (test server)

---

## License

Released under the [MIT License](LICENSE).

*LEGO is a trademark of the LEGO Group of companies, which does not sponsor, authorize, or endorse this project.*
