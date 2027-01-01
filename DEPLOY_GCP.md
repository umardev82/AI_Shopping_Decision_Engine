# GCP par app deploy karne ki guide

Ye guide us waqt ke liye hai jab aap GCP mein instance (VM) bana chuke hon. Code GitHub se server par aata hai.

| Cheez | Is app ke liye |
|---|---|
| Instance | `ai-shopping` |
| Zone | `us-west1-a` |
| External IP | `136.117.120.46` |
| Repo | `https://github.com/umardev82/AI_Shopping_Decision_Engine.git` |
| App ka link | `https://136-117-120-46.sslip.io` |

`sslip.io` ek muft service hai jo IP ko domain jaisa naam deti hai. Is se app ko muft HTTPS milta hai. HTTPS zaroori hai: sirf `http://IP` par search theek kaam nahi karti.

> Har command ke upar likha hai ke wo **apne computer** par chalani hai ya **server** par.

---

## Step 1: Nayi files GitHub par push karein

**Apne computer par**, project folder mein PowerShell khol kar:

```powershell
git add -A
git status
git commit -m "Add deployment files"
git push
```

`git status` ki list mein `.env` ya `keys.env` **nahi** honi chahiye.

Ye step zaroori hai. Deploy ki files (`docker-compose.prod.yml`, `Caddyfile`, `scripts/server-setup.sh`) pehle push ke baad bani hain.

## Step 2: Web ports kholein

Google Cloud Console mein:

1. **Compute Engine → VM instances** kholein aur `ai-shopping` par click karein.
2. Upar **Edit** dabayein.
3. **Firewalls** mein dono par tick karein:
   - Allow HTTP traffic
   - Allow HTTPS traffic
4. Neeche **Save** dabayein.

## Step 3: IP ko fixed karein

Is ke baghair server band karke chalane par IP badal sakta hai, aur app ka link kaam nahi karega.

1. **VPC network → IP addresses** kholein.
2. `136.117.120.46` wali line dhoondein.
3. Us ke menu (teen dots) se **Promote to static IP address** chunein aur koi naam dein, jaise `ai-shopping-ip`.

Baad mein server delete karein to ye IP bhi release kar dein, warna us ka kharcha aata rehta hai.

## Step 4: Server mein dakhil hon

**Compute Engine → VM instances** mein `ai-shopping` ke saamne **SSH** button dabayein. Browser mein server ka terminal khul jayega.

Aage ki saari commands isi terminal mein chalani hain. Ye commands Debian aur Ubuntu ke liye hain.

## Step 5: Code download karein

**Server par:**

```bash
sudo apt-get update
sudo apt-get install -y git curl nano openssl
git clone https://github.com/umardev82/AI_Shopping_Decision_Engine.git shopping
cd shopping
```

## Step 6: API keys likhein

Keys GitHub par nahi hain, is liye server par khud likhni hain.

**Server par:**

```bash
nano keys.env
```

Ye lines likhein aur `=` ke baad apni asli keys paste karein. Keys aap ke computer par `backend/.env` mein hain. `=` ke aas paas space na dein.

```
SERPAPI_API_KEY=
TAVILY_API_KEY=
FIRECRAWL_API_KEY=
OPENAI_API_KEY=
```

Save karne ke liye `Ctrl+O`, phir `Enter`, phir bahar aane ke liye `Ctrl+X`.

Setup ke dauran ye keys `.env` file mein chali jati hain aur `keys.env` khud delete ho jati hai.

## Step 7: App chalayein

**Server par:**

```bash
bash scripts/server-setup.sh 136-117-120-46.sslip.io
```

Ye ek command sab kuch karti hai: Docker install, database password aur admin token banana, app build karna aur HTTPS lagana.

Pehli dafa **5 se 20 minute** lag sakte hain, chhote server par zyada. Terminal band na karein. Aakhir mein ye line aani chahiye:

```
Running: https://136-117-120-46.sslip.io
```

## Step 8: Check karein

1. Browser mein kholein: **https://136-117-120-46.sslip.io**. Certificate banne mein pehli dafa 1 minute tak lag sakta hai.
2. Ek search kar ke dekhein.
3. API keys check karne ke liye **server par** ye chalayein:

```bash
sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml exec api python -m app.cli check
```

Har key ke saamne `OK` hona chahiye.

---

# Baad ke kaam

Nayi SSH window kholein to pehle ye chalayein:

```bash
cd ~/shopping
alias dc='sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml'
```

`dc` sirf lambi command ka chhota naam hai. Ye sirf usi window mein kaam karta hai.

### Naya code deploy karna

Pehle apne computer se `git push` karein. Phir **server par:**

```bash
git pull
bash scripts/server-setup.sh 136-117-120-46.sslip.io
```

Database, users ka data aur keys waise hi rehte hain.

### API key badalna

```bash
nano keys.env
bash scripts/server-setup.sh 136-117-120-46.sslip.io
```

`keys.env` mein sirf wo key likhein jo badalni hai.

### Roz marra ki commands

| Kaam | Command |
|---|---|
| App ka status | `dc ps` |
| Logs dekhna | `dc logs --tail 100 api worker` |
| App band karna | `dc stop` |
| App dobara chalana | `dc start` |
| Restart | `dc restart` |
| Admin token dekhna (Team dashboard ke liye) | `grep ADMIN_TOKEN .env` |

Server restart ho to app khud chal parti hai, siwaye us ke jab aap ne `dc stop` kiya ho.

**`dc down -v` kabhi na chalayein.** Ye poora database delete kar deti hai.

### Database ka backup

```bash
dc exec -T db pg_dump -U shopping shopping > ~/backup-$(date +%F).sql
```

### Apna domain lagana

1. Domain ki DNS settings mein ek **A record** banayein jo `136.117.120.46` par jaye.
2. Server par apne domain ke saath setup chalayein:

```bash
bash scripts/server-setup.sh shop.aapka-domain.com
```

---

# Masla aaye to

| Masla | Hal |
|---|---|
| `scripts/server-setup.sh: No such file` | Step 1 reh gaya hai. Push karein, phir server par `git pull` chalayein. |
| Site khulti hi nahi | Step 2 dobara dekhein: HTTP aur HTTPS dono par tick ho. Phir `dc ps` se dekhein ke sab `Up` hain. |
| Certificate ki warning ya error | 2 minute intezar karein. Phir `dc logs --tail 50 caddy` dekhein. Aksar wajah band port 80 hoti hai. |
| Build ruk jaye ya `Killed` likha aaye | Server ki memory kam hai. VM ko stop karein, **Edit** se machine type `e2-small` (2 GB) karein, start karein, aur Step 7 dobara chalayein. |
| `no space left on device` | Disk bhar gayi hai. `sudo docker image prune -f` chalayein. Kam se kam 20 GB disk behtar hai. |
| `no such host` ya download ka error | Internet ka waqti masla hai. Step 7 ki command dobara chalayein. |
| "No search service is set up yet" | Keys nahi pohanchin. Step 6 aur 7 dobara karein. |
| Search mein "limit is used up" | SerpApi ya Tavily ka mahana quota khatam hai. Step 8 wali `check` command se dekhein. |

---

# Yaad rakhein

- **Site sab ke liye khuli hai.** Jis ke paas link ho wo search kar sakta hai, aur har search aap ka SerpApi aur OpenAI quota kharch karti hai. OpenAI dashboard mein monthly limit zaroor laga dein.
- **GCP instance ka kharcha chalta rehta hai** jab tak wo on hai. Google Cloud mein **Billing → Budgets & alerts** se alert laga dein.
- **Repo private karein** to `git clone` aur `git pull` par GitHub login mange ga. Password ki jagah GitHub ka **personal access token** dein.
