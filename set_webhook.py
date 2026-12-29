"""
Run this once, after your Render service is live, to point Telegram's webhook at it:

    python set_webhook.py https://your-app.onrender.com

You only need to do this once (Telegram remembers it). Run it again any time your
Render URL changes.
"""
import sys

import telegram


def main():
    if len(sys.argv) != 2:
        print("Usage: python set_webhook.py https://your-app.onrender.com")
        return
    url = sys.argv[1].rstrip("/") + "/telegram"
    print(telegram.set_webhook(url))


if __name__ == "__main__":
    main()
