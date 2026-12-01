# AI Sports Better

A virtual-money sports betting simulator run by AI. No real money is involved. Once a day it:

1. Settles yesterday's bets from real results (win = +, loss = −)
2. Fetches odds for football and cricket matches in the next 24 hours
3. Shortlists only matches with a clear favourite
4. **Has Claude research each shortlisted match on the web:**
   - recent form
   - home/away record
   - head-to-head
   - injuries and suspensions
   - expected starting XI / playing XI
   - bench depth and rotation
   - key players' form
   - match context
5. Places a bet only when all of these hold:
   - the AI rates the pick at **≥ 70%** to win
   - confidence is Medium or High
   - the AI is no more than 15 points more optimistic than the market
   - the odds still pay off long-term at that win chance
6. Shows everything on a sportsbook-style dashboard: every match analysis, the AI's picks, a bet slip, results and wallet growth

> No AI can win every bet. This system is deliberately selective to keep the win rate high. Favourites pay low odds, though, so a high win rate does not automatically mean profit. The dashboard shows win rate and ROI separately.

**Hosting:** the simulation runs on **GitHub Actions** and the dashboard on **GitHub Pages**, both free. The only cost is the Claude API (see below).

---

## Setup

### 1. Get API keys
- **The Odds API (free):** sign up at https://the-odds-api.com (500 credits/month)
- **Claude API (paid):** create a key at https://console.anthropic.com and add some credit

### 2. Add them as GitHub secrets
In the repo: **Settings → Secrets and variables → Actions → New repository secret**
- `ODDS_API_KEY`
- `ANTHROPIC_API_KEY`

### 3. Turn on the dashboard
**Settings → Pages → Deploy from a branch → `main` / `/docs`** → Save. The dashboard will be at `https://<username>.github.io/<repo>/`

### 4. First run
**Actions → Betting simulation → Run workflow**. After that it runs automatically every day at **11:00 AM IST**.

---

## Cost and settings

Set these in **Settings → Secrets and variables → Actions → Variables**:

| Variable | Default | What it does |
|---|---|---|
| `CLAUDE_MODEL` | `claude-opus-5-5` | Best analysis. Cheaper options: `claude-sonnet-5-5` (about half the cost) or `claude-haiku-5-5` (much cheaper, weaker analysis) |
| `MAX_ANALYSES_PER_RUN` | `6` | Matches researched per day. This is the main cost driver |
| `PICKER` | `analyst` | Set to `value` for the free odds-only model (no AI) |

**Rough estimate (Opus):** about $0.20–0.40 per match researched (web search plus tokens), so roughly $1–2 per day at 6 matches. Check your actual spend in the Anthropic Console for the first few days.

All other rules live in `sim/config.py`: the 70% threshold, stake %, max ₹50 per bet and max 5 bets per day.

Odds API credits: about 6 per day for odds plus 2 per sport for results, roughly 400 a month. The free limit is 500.

## Run locally
```bash
ODDS_API_KEY=xxx ANTHROPIC_API_KEY=yyy python3 -m sim.run   # one run
python3 -m unittest discover tests                          # tests (no keys needed)
```
To view the dashboard locally, double-click `start-dashboard.command`.

## Limitations
- This is a simulation only. Good results here are no guarantee of real-world profit.
- **Cricket:** the team with more runs is treated as the winner, so DLS or no-result matches can settle wrongly. Ties are voided.
- Bets with no result 5 days after the start are voided.
- Don't trust the win rate or ROI until there are 30+ settled bets.
- In a public repo, the bet data is visible to everyone. It contains no personal information.
