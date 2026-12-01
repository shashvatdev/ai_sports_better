"""Free 'value' model: compare an offered price against the bookmakers' consensus.

For each match we strip the bookmaker margin from every bookmaker's prices, average
the resulting probabilities (the consensus), and look at the price on offer. If
consensus probability x price > 1 + MIN_EDGE, the bet has positive expected value
by the market's own estimate. To avoid chasing one bookmaker's stale outlier, the
price used is the second-best available, not the best.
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


def confidence_for(edge):
    if edge >= 0.08:
        return "High"
    if edge >= 0.05:
        return "Medium"
    return "Low"


def value_pick(event):
    """Best positive-value outcome for one event, or None."""
    c = consensus(event)
    if not c:
        return None
    probs, offered, n_books = c
    best = None
    for name, p in probs.items():
        price = offered[name]["price"]
        if price > config.MAX_ODDS or p < config.MIN_PROB:
            continue
        edge = p * price - 1.0
        if edge >= config.MIN_EDGE and (best is None or edge > best["edge"]):
            best = {"pick": name, "odds": round(price, 2), "prob": round(p, 4), "edge": round(edge, 4),
                    "bookmaker": offered[name]["bookmaker"], "n_books": n_books}
    if best:
        best["confidence"] = confidence_for(best["edge"])
        best["reason"] = (f"Consensus of {best['n_books']} bookmakers gives a {best['prob']:.0%} chance; "
                          f"at {best['odds']} odds ({best['bookmaker']}) the expected value is +{best['edge']:.1%}.")
    return best
