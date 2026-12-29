# ORION Cloud

The always-on half of ORION: chat, reminders, and scheduled/real texts and calls,
running on a free cloud host so it works even when your laptop is off. Your laptop's
`orion_bot.py`/`orion_app.py` keep handling everything that needs the laptop itself
(screenshots, control, 3D printing, Bluetooth, clips, Hand HUD) -- this is a separate,
smaller service just for the laptop-independent half.

## What you need (all free, no credit card)

1. A **GitHub** account (if you don't have one): https://github.com/signup
2. A **Render** account: https://dashboard.render.com/register -- sign up with GitHub,
   it's one click once you have the GitHub account above.
3. An **Upstash** account (free Redis, for persisting reminders/contacts):
   https://console.upstash.com -- sign up with GitHub too.

## Step 1 -- push this folder to a GitHub repo

On your laptop (or anywhere you have `git`), make a new repo containing everything in
this `orion-cloud` folder, and push it to GitHub. (If you'd rather I do this for you
from here, say so and I'll create the repo and push it directly -- I just need you to
confirm that's okay since it creates something under your GitHub account.)

## Step 2 -- create the Upstash database

1. In the Upstash console, click **Create Database**, any name, any region close to
   UAE (e.g. a Middle East or Europe region).
2. Open it, go to the **REST API** section, and copy the two values:
   `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN`.

## Step 3 -- create the Render web service

1. In the Render dashboard: **New +** -> **Web Service**.
2. Connect the GitHub repo from Step 1.
3. Settings:
   - **Runtime**: Python 3
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `python main.py`
   - **Instance Type**: Free
4. Add these **Environment Variables** (Render's dashboard, under the service's
   "Environment" tab) -- copy the values straight from your laptop's `.env` file
   (`C:\Users\zayed\Downloads\ORION-bot\orion-bot\.env`), never paste real secrets into
   a chat with me:

   | Key | Value |
   |---|---|
   | `ANTHROPIC_API_KEY` | same as your laptop's `.env` |
   | `TELEGRAM_BOT_TOKEN` | **see the warning below** -- may need to be a second, separate bot |
   | `OWNER_CHAT_ID` | same as your laptop's `.env` (your Telegram chat id) |
   | `TWILIO_ACCOUNT_SID` | same as your laptop's `.env` |
   | `TWILIO_AUTH_TOKEN` | same as your laptop's `.env` |
   | `TWILIO_FROM_NUMBER` | same as your laptop's `.env` |
   | `MY_PHONE_NUMBER` | same as your laptop's `.env` |
   | `UPSTASH_REDIS_REST_URL` | from Step 2 |
   | `UPSTASH_REDIS_REST_TOKEN` | from Step 2 |
   | `PUBLIC_URL` | leave blank for now -- fill in after first deploy (Step 4) |

5. Click **Create Web Service**. Render builds and deploys it; wait for "Live".

## Step 4 -- fill in PUBLIC_URL and point things at the new URL

1. Copy your service's URL from the Render dashboard (looks like
   `https://orion-cloud-xxxx.onrender.com`).
2. Edit the `PUBLIC_URL` environment variable to that exact URL (no trailing slash),
   save -- Render redeploys automatically.
3. **Telegram webhook** -- run this once, from anywhere with Python and this folder:
   ```
   python set_webhook.py https://orion-cloud-xxxx.onrender.com
   ```
4. **Twilio voice webhook** -- in the Twilio console, under your phone number's
   configuration, set "A call comes in" to point at:
   `https://orion-cloud-xxxx.onrender.com/voice` (HTTP POST).

## Step 5 -- keep it awake + make reminders actually fire

Render's free tier sleeps after ~15 minutes idle. Use a free external cron to ping it
every minute -- this both wakes it up reliably and is what actually checks for due
reminders:

1. Go to https://cron-job.org (free, just an email signup) or any similar free cron
   service.
2. Create a job that does `GET https://orion-cloud-xxxx.onrender.com/cron` every
   1 minute.

That's it -- from this point on, texting your Telegram bot, calling your Twilio number,
or anything scheduled through `set_reminder` works whether or not your laptop is on.

## Important: the Telegram bot token conflict

A single Telegram bot token can only be in **one mode** at a time -- either the
laptop's `orion_bot.py` **polling** it, or this cloud service's **webhook**, never both
at once. If you set the webhook here while `orion_bot.py` is also running on the
laptop with the same token, the laptop's polling will start failing with Telegram API
conflict errors.

Two ways to handle it:
- **Simplest**: fully switch to this cloud service for Telegram going forward, and stop
  running Telegram polling in `orion_bot.py` (the laptop app/HUD and everything else
  keeps working fine without it).
- **Keep both**: create a **second bot** via @BotFather on Telegram, and use its token
  here (`TELEGRAM_BOT_TOKEN`) while the laptop keeps its own original token. You'd then
  message two different bots depending on whether you want the cloud or laptop brain.

Tell me which you'd rather do and I can adjust the laptop side to match.

## What this does NOT do

- No laptop control, screenshots, 3D printing, Bluetooth, clip editing, Hand HUD --
  those stay laptop-only. If you ask cloud-ORION for one of these, it'll tell you
  plainly that it needs the laptop on.
- No inbound call screening for strangers (the laptop's `orion_phone.py` still does
  that when it's running) -- this build only answers calls from your own number.
