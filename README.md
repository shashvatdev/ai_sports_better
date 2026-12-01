# AI Sports Better

Ye AI se chalne wala ek virtual-money sports betting simulator hai, aur isme koi asli paisa nahi lagta. Roz ye apne-aap chalta hai:

1. Pichli bets ke results laata hai aur settle karta hai (jeet = +, haar = −)
2. Agle 24 ghante ke football aur cricket matches ke odds laata hai
3. Sirf un matches ko shortlist karta hai jahan ek clear favourite ho
4. **Claude AI har shortlisted match pe web research karta hai.** Ye cheezein dekhi jaati hain:
   - recent form
   - home/away record
   - head-to-head
   - injuries aur suspensions
   - expected playing XI
   - bench aur rotation
   - key players ki form
   - match ka context
5. Bet sirf tab lagti hai jab:
   - AI ke hisaab se jeet ka chance **≥ 70%** ho
   - confidence Medium ya High ho
   - AI market se bahut zyada optimistic na ho (15 points tak hi upar)
   - odds itne kam na hon ki jeet ke bhi lambe time mein loss ho
6. Dashboard pe har match ki poori analysis, AI ka pick, bet slip, results aur wallet growth dikhta hai

> Koi bhi AI har bet nahi jeet sakta. Ye system jaan-boojh ke selective hai, taaki win rate high rahe. Lekin favourites ke odds kam hote hain, isliye high win rate ka matlab automatically profit nahi hota. Dashboard dono numbers alag dikhata hai.

**Hosting:** simulation **GitHub Actions** pe chalta hai aur dashboard **GitHub Pages** pe. Dono free hain. Bas Claude API ka kharcha lagta hai (neeche dekho).

---

## Setup

### 1. Keys
- **Odds API (free):** https://the-odds-api.com se free plan lo (500 credits/month)
- **Claude API (paid):** https://console.anthropic.com se API key lo aur thoda credit daalo

### 2. GitHub secrets
Repo kholo → **Settings → Secrets and variables → Actions → New repository secret**:
- `ODDS_API_KEY`
- `ANTHROPIC_API_KEY`

### 3. Dashboard on karo
**Settings → Pages → Deploy from a branch → `main` / `/docs`** → Save. Dashboard yahan khulega: `https://<username>.github.io/<repo>/`

### 4. Pehla run
**Actions → Betting simulation → Run workflow**. Iske baad ye roz **11:00 AM IST** pe khud chalega.

---

## Kharcha aur settings (Settings → Secrets and variables → Actions → **Variables**)

| Variable | Default | Matlab |
|---|---|---|
| `CLAUDE_MODEL` | `claude-opus-5-5` | Sabse achhi analysis. Sasta chahiye toh `claude-sonnet-5-5` (~aadha kharcha) ya `claude-haiku-5-5` (bahut sasta, lekin kamzor analysis) |
| `MAX_ANALYSES_PER_RUN` | `6` | Roz kitne matches research honge. Kharcha isi pe sabse zyada depend karta hai |
| `PICKER` | `analyst` | `value` = bina AI ka free odds-model |

**Andaaza (Opus):** ek match ki research ~$0.2-0.4 ki padti hai (web search + tokens). 6 matches/din pe ~$1-2/din. Pehle kuch din Console mein asli kharcha dekh lena.

Baaki saare rules `sim/config.py` mein hain: 70% threshold, stake %, max ₹50 per bet, roz max 5 bets.

API credits: odds roz ~6 credits + results ~2 credits per sport. Mahine mein ~400 credits lagte hain, aur free limit 500 hai.

## Laptop pe
```bash
ODDS_API_KEY=xxx ANTHROPIC_API_KEY=yyy python3 -m sim.run   # ek run
python3 -m unittest discover tests                          # tests (keys nahi chahiye)
```
Dashboard dekhne ke liye `start-dashboard.command` pe double-click karo.

## Dhyaan rakhne wali baatein
- Ye sirf simulation hai. Achhe results bhi asli betting mein profit ki guarantee nahi hain.
- **Cricket:** zyada runs wali team ko winner maana jaata hai. DLS/no-result wale matches galat settle ho sakte hain. Tie hone pe bet void hoti hai.
- 5 din tak result na mile toh bet void ho jaati hai.
- 30+ bets ke baad hi win rate aur ROI pe bharosa karna.
- Public repo mein bets ka data sabko dikhta hai. Usme koi personal jaankari nahi hai.
