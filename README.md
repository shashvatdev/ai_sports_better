# Betting Simulation: ₹1000 virtual wallet

Ye ek paper-betting simulation hai, isme koi asli paisa nahi lagta. Roz ek baar ye apne-aap chalta hai:

1. Pichli bets ke results laata hai aur unhe settle karta hai (jeet = +, haar = −)
2. Agle 24 ghante ke football aur cricket matches ke odds laata hai
3. Jahan "value" mile, wahan virtual bet lagata hai (ek din mein max 5)
4. `docs/ledger.json` update karta hai. Dashboard ise padh ke growth, past bets aur aane wale matches dikhata hai.

Ye poora setup free chalta hai. **GitHub Actions** simulation chalata hai, aur **GitHub Pages** dashboard dikhata hai. Koi server nahi chahiye.

---

## Setup (ek baar, ~15 min)

### 1. Free odds API key
1. https://the-odds-api.com pe jao aur free plan lo (500 credits/month)
2. Email pe API key aayegi, use copy kar lo

### 2. GitHub repo
1. https://github.com pe account banao aur **New repository** pe click karo
   - **Public** repo rakhoge toh Pages free hai
   - **Private** repo pe Pages ke liye paid plan chahiye (alternative neeche dekho)
2. Is folder ko push karo (Terminal mein):
   ```bash
   cd ~/Desktop/betting-sim
   git remote add origin https://github.com/<USERNAME>/<REPO>.git
   git push -u origin main
   ```

### 3. API key GitHub mein daalo
Repo kholo → **Settings → Secrets and variables → Actions → New repository secret**
- Name: `ODDS_API_KEY`
- Value: apni odds API key

### 4. Dashboard on karo
**Settings → Pages → Source: Deploy from a branch → Branch: `main`, folder: `/docs`** → Save

Thodi der mein dashboard yahan khulega: `https://<USERNAME>.github.io/<REPO>/`

### 5. Pehla run
**Actions** tab → **Betting simulation** → **Run workflow** dabao. Iske baad ye roz **11:00 AM IST** pe khud chalega.

---

## Private rakhna hai?
Repo private rakho aur dashboard ke liye **Cloudflare Pages** (free) use karo: GitHub repo connect karo, build command khaali chhodo, output directory `docs` rakho. Ek dhyaan ki baat: Cloudflare Pages ka link bhi jis kisi ke paas hoga woh dashboard dekh payega. Usme sirf bets ka data hai, koi personal jaankari nahi.

## Claude AI se picks (optional, paid)
By default **value model** chalta hai, jo free hai. Ye bookmakers ke consensus se odds compare karta hai. Agar Claude se picks karwani hain:
1. https://console.anthropic.com se API key lo (iska paisa lagta hai, har run ke kuch cents)
2. Secret banao: `ANTHROPIC_API_KEY`
3. **Settings → Secrets and variables → Actions → Variables** mein variable banao: `PICKER` = `claude`

Model `claude-opus-5-5` hai. Badalna ho toh `CLAUDE_MODEL` variable set karo, jaise `claude-haiku-5-5` (sasta) ya `claude-sonnet-5-5`. Refusal aane pe server-side fallback on hai.

## Laptop pe chalana
```bash
cd ~/Desktop/betting-sim
ODDS_API_KEY=xxxx python3 -m sim.run      # ek run
python3 -m unittest discover tests        # tests (API key nahi chahiye)
```
Dashboard dekhne ke liye `start-dashboard.command` pe double-click karo.

## Settings
Saari settings `sim/config.py` mein hain: kaunse sports scan honge, stake %, max ₹50 per bet, roz max 5 bets, minimum +3% edge, aur max odds 5.0.

**API credits ka hisaab:** roz ~6 sports ke odds (6 credits) + pending bets ke results (2 credits per sport). Isse mahine mein ~400 credits lagte hain, aur free limit 500 hai. Credits kam hone pe script khud ruk jaati hai.

## Dhyaan rakhne wali baatein
- **Ye sirf simulation hai.** Achha result bhi asli betting mein profit ki guarantee nahi hai. Asli mein us bookmaker tak pahunch, limits, aur kai jagah legal rok bhi hoti hai.
- Value model **second-best price** use karta hai. Asli duniya mein shayad aap woh bookmaker use hi na kar sako.
- **Cricket:** zyada runs wali team ko winner maana jaata hai. DLS/no-result wale matches galat settle ho sakte hain. Tie hone pe bet void hoti hai.
- Kisi match ka 5 din tak result na aaye toh bet void ho jaati hai (stake wapas).
- 20-30 bets se pehle win rate pe bharosa mat karna, kyunki chhota sample zyada luck dikhata hai.
- Agar GitHub scheduled workflow band kar de (lambe time tak repo inactive rahe toh), toh Actions tab se usse dobara enable kar do.
