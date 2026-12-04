"""Free market model: the bookmakers' consensus and their favourite for each match.

For each match we strip the bookmaker margin from every bookmaker's prices and average the
resulting probabilities (the consensus). The outcome with the highest consensus probability
is the most probable result, and that is the pick: every match gets a bet, no thresholds.
To avoid one bookmaker's stale outlier, the price used is the second-best available.
"""
from . import config


def h2h_book_prices(event):
    """{bookmaker title: {outcome name: decimal price}} for complete h2h markets."""
    books = {}
    for bm in event.get("bookmakers", []):
        for m in bm.get("markets", []):
            if m.get("key") != "h2h":
                continue
            prices = {o["name"]: float(o["price"]) for o in m.get("outcomes", []) if o.get("price")}
            if len(prices) >= 2 and all(p > 1.0 for p in prices.values()):
                books[bm.get("title") or bm.get("key")] = prices
    return books


def consensus(event):
    """Return (probabilities, offered prices, bookmaker count) or None if too thin."""
    books = h2h_book_prices(event)
    if not books:
        return None
    # Use only outcome sets that match the most common one (e.g. home/draw/away).
    names = max((frozenset(p) for p in books.values()), key=lambda s: sum(frozenset(p) == s for p in books.values()))
    books = {b: p for b, p in books.items() if frozenset(p) == names}
    if len(books) < config.MIN_BOOKMAKERS:
        return None
    probs = {n: 0.0 for n in names}
    for prices in books.values():
        raw = {n: 1.0 / prices[n] for n in names}
        total = sum(raw.values())
        for n in names:
            probs[n] += raw[n] / total
    probs = {n: v / len(books) for n, v in probs.items()}
    offered = {}
    for n in names:
        ranked = sorted(((p[n], b) for b, p in books.items()), reverse=True)
        price, book = ranked[1] if len(ranked) > 1 else ranked[0]
        offered[n] = {"price": price, "bookmaker": book}
    return probs, offered, len(books)


def confidence_for(prob):
    """Stake size bucket from the pick's win probability."""
    if prob >= 0.65:
        return "High"
    if prob >= 0.45:
        return "Medium"
    return "Low"


def favourite_pick(event):
    """The most probable outcome for one event (always a pick when it has odds), or None."""
    c = consensus(event)
    if not c:
        return None
    probs, offered, n_books = c
    name = max(probs, key=probs.get)
    p, price = probs[name], offered[name]["price"]
    return {"pick": name, "odds": round(price, 2), "prob": round(p, 4), "market_prob": round(p, 4),
            "edge": round(p * price - 1.0, 4), "bookmaker": offered[name]["bookmaker"], "n_books": n_books,
            "confidence": confidence_for(p),
            "reason": (f"Bookmakers' favourite: a consensus of {n_books} bookmaker{'s' if n_books != 1 else ''} "
                       f"gives {name} a {p:.0%} chance, the most likely result. Odds {price:.2f} "
                       f"({offered[name]['bookmaker']}).")}
