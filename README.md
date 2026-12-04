# AI Sports Better

A live, shared sports betting simulation run by AI with virtual money. There is one simulation for everyone: visitors just open the site and watch; nobody needs to run anything.

Every morning it:

1. Settles yesterday's bets from real results (win = +, loss = −)
2. Fetches odds for football and cricket matches in the next 24 hours
3. Places a bet on **every** match that has odds, always on the most probable outcome
4. **Has an AI research the soonest matches** (up to `MAX_ANALYSES_PER_RUN`): the latest Google News headlines for the match and both teams are collected (free, no key), and an AI on Groq's free tier reads them (Google Gemini as a fallback) to assess:
   - recent form
   - home/away record
   - head-to-head
   - injuries and suspensions
   - expected starting XI / playing XI
   - bench depth and rotation
   - key players' form
   - match context
5. Bets the AI's pick (the result it rates most likely) on researched matches, and the bookmakers' favourite on the rest. No thresholds, no daily limit: every match gets a bet
6. Shows everything on a sportsbook-style dashboard: every match analysis, the AI's picks, a bet slip, results and wallet growth

> No AI can win every bet. This system bets every match on the most likely result. Favourites pay low odds, so a decent win rate does not automatically mean profit. The dashboard shows win rate and ROI separately.

**Hosting:** the simulation runs on **GitHub Actions** and the dashboard on **GitHub Pages**. With the default Groq picker (or Gemini), everything is free.

---

## Setup

### 1. Get API keys
- **The Odds API (free):** sign up at https://the-odds-api.com (500 credits/month)
- **Groq API (free):** create a key at https://console.groq.com/keys
- **Gemini API (free, optional fallback):** create a key at https://aistudio.google.com/apikey
- *(Optional, paid)* **Claude API** for deeper analysis: https://console.anthropic.com

### 2. Add them as GitHub secrets
In the repo: **Settings → Secrets and variables → Actions → New repository secret**
- `ODDS_API_KEY`
- `GROQ_API_KEY`
- `GEMINI_API_KEY` (optional fallback)
- *(optional)* `ANTHROPIC_API_KEY`

### 3. Turn on the dashboard
**Settings → Pages → Deploy from a branch → `main` / `/docs`** → Save. The dashboard will be at `https://<username>.github.io/<repo>/`

### 4. First run
**Actions → Betting simulation → Run workflow** (owner only, once). After that it runs by itself: around **11:07 AM IST** for new picks and results, plus around **5:11 PM** and **11:43 PM IST** to settle finished matches (GitHub can run scheduled jobs a few minutes late).

---

## Cost and settings

Set these in **Settings → Secrets and variables → Actions → Variables**:

| Variable | Default | What it does |
|---|---|---|
| `PICKER` | `groq` | `groq` = free and fast (Groq + Google News; falls back to Gemini if no Groq key). `gemini` = free (Gemini + Google News). `claude` = deeper analysis with live web search, paid. `value` = odds-only, no AI |
| `GROQ_MODEL` | *(empty = auto)* | Leave empty: the best available Groq model is picked each run; out-of-quota or retired models are skipped |
| `GEMINI_MODEL` | *(empty = auto)* | Leave empty: the newest available Flash model is picked each run, and retired models are skipped automatically |
| `GEMINI_GROUNDING` | *(off)* | Set to `1` to let Gemini use Google Search itself. Needs billing enabled on your Gemini project (Google gives a monthly free allowance of searches) |
| `CLAUDE_MODEL` | `claude-opus-5-5` | Used only when `PICKER=claude`. Cheaper: `claude-sonnet-5-5` or `claude-haiku-5-5` |
| `MAX_ANALYSES_PER_RUN` | `15` | Matches researched by the AI per run (the rest still get a bet, on the favourite) |

**Cost:** with Groq or Gemini on the free tier, nothing. Research comes from Google News headlines, so no paid search is needed. Free-tier limits are set by Google and can change. Note that on the free tier Google may use API inputs to improve its models (the bet data here contains no personal information). With `PICKER=claude`, expect roughly $0.20–0.40 per match researched on Opus.

All other rules live in `sim/config.py`: stake % (1–3% of free balance by confidence), min ₹1 and max ₹50 per bet.

Odds API credits: about 6 per day for odds plus 2 per sport for results, roughly 400 a month. The free limit is 500.

## Run locally
```bash
ODDS_API_KEY=xxx GROQ_API_KEY=yyy python3 -m sim.run      # one run
python3 -m unittest discover tests                          # tests (no keys needed)
```
To view the dashboard locally, double-click `start-dashboard.command`.

## Limitations
- This is a simulation only. Good results here are no guarantee of real-world profit.
- **Cricket:** the team with more runs is treated as the winner, so DLS or no-result matches can settle wrongly. Ties are voided.
- Bets with no result 5 days after the start are voided.
- Don't trust the win rate or ROI until there are 30+ settled bets.
- In a public repo, the bet data is visible to everyone. It contains no personal information.
