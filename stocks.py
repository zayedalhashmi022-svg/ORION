"""
Market movers and major index levels, for ORION's stock_check tool and scheduled
market-summary alerts. Uses yfinance (Yahoo Finance's public endpoints) -- no API key,
no account needed, consistent with the rest of this free-tier build. Yahoo's endpoints
are informal (not an official public API), so this is best-effort: if Yahoo changes
something, a piece degrades to "couldn't fetch" rather than crashing the whole summary.
"""
import logging

log = logging.getLogger("orion.stocks")

INDICES = {"^GSPC": "S&P 500", "^DJI": "Dow Jones", "^IXIC": "Nasdaq"}


def index_summary():
    import yfinance as yf

    lines = []
    for ticker, name in INDICES.items():
        try:
            info = yf.Ticker(ticker).fast_info
            price = info.get("last_price") or info.get("lastPrice")
            prev = info.get("previous_close") or info.get("previousClose")
            if price and prev:
                chg = (price - prev) / prev * 100
                lines.append(f"{name}: {price:,.2f} ({chg:+.1f}%)")
            else:
                lines.append(f"{name}: (no data)")
        except Exception:
            log.exception("Couldn't fetch %s", ticker)
            lines.append(f"{name}: (couldn't fetch)")
    return lines


def movers(kind="day_gainers", limit=3):
    import yfinance as yf

    try:
        result = yf.screen(kind)
        quotes = (result or {}).get("quotes", [])[:limit]
        out = []
        for q in quotes:
            sym = q.get("symbol", "?")
            chg = q.get("regularMarketChangePercent")
            price = q.get("regularMarketPrice")
            out.append(f"{sym}: {price:,.2f} ({chg:+.1f}%)" if chg is not None and price is not None else sym)
        return out
    except Exception:
        log.exception("Couldn't fetch %s", kind)
        return []


def market_summary():
    """One text block: major indices, then top gainers/losers. Best-effort -- any part
    that fails to fetch says so rather than taking the whole summary down."""
    lines = ["\U0001F4CA Market summary:"] + index_summary()
    gainers, losers = movers("day_gainers"), movers("day_losers")
    if gainers:
        lines.append("\nTop gainers: " + ", ".join(gainers))
    if losers:
        lines.append("Top losers: " + ", ".join(losers))
    if not gainers and not losers:
        lines.append("\n(couldn't fetch today's movers right now)")
    return "\n".join(lines)
