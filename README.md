# Polymath AI

An agentic assistant built with **LangGraph**, **MCP**, **Gemini** and **Streamlit** — containerized with **Docker** and deployed to **AWS EC2** through a fully automated **GitHub Actions CI/CD pipeline**. One chat interface combines a job application tracker, PDF Q&A, live web/weather/stock data, a calculator and human-in-the-loop approval for sensitive actions.

## Features

- 💼 **Job application tracker** — a custom MCP server (FastMCP) with its own dashboard; data is private per user
- 📄 **Chat with PDFs** — a separate FAISS index per conversation, answers cite file name and page number
- 🌐 **Web search** (Tavily), 🌦️ **live weather** (OpenWeather), 📈 **stock prices** (Alpha Vantage), 🧮 **calculator**
- ✅ **Human-in-the-loop approval** before a simulated stock purchase or deleting a saved application
- 🔐 **User accounts** with private, persistent conversations (SQLite) — each chat can be renamed or deleted
- 🧪 **Real CI** — Ruff lint + Pytest suite must pass before anything is built or deployed
- 🐳 **Production-style Docker image** — runs as a non-root user, has a health check, caches dependency layers
- 🚀 **Full CI/CD** — push to `main` and GitHub Actions builds the image, pushes it to Docker Hub, and redeploys it on your EC2 instance with zero manual steps

## Project structure

```
app.py          Streamlit UI
src/config.py   Environment-based settings
src/db.py       Users and conversation ownership (create/rename/delete threads)
src/graph.py    LangGraph agent
src/rag.py      PDF ingestion and retrieval (per-conversation FAISS index)
src/tools.py    Calculator, weather, stock-price tools
src/mcp_client.py               Connects the job-tracker MCP server to LangGraph
src/mcp_servers/job_tracker.py  Job tracker MCP server
tests/          Pytest tests (no API keys needed)
.github/workflows/cicd.yaml     CI/CD pipeline (lint → test → build → push → deploy)
Dockerfile                      Production container image
```

## Run locally

Create a `.env` file in the project root:

```
GOOGLE_API_KEY=
TAVILY_API_KEY=
OPENWEATHER_API_KEY=
ALPHA_VANTAGE_API_KEY=
LLM_MODEL=gemini-3.5-flash-lite
EMBEDDING_MODEL=gemini-embedding-001
SIGNUP_CODE=

# Optional: LangSmith tracing (leave blank to skip tracing locally)
LANGSMITH_TRACING=false
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
LANGSMITH_API_KEY=
LANGSMITH_PROJECT=
```

Then:

```bash
pip install -r requirements.txt
streamlit run app.py
```

Open http://localhost:8501, create an account and log in.

## Tests

```bash
pip install -r requirements-dev.txt
ruff check .
pytest -v
```

## Run with Docker (locally)

```bash
docker build -t polymath-ai .
docker run -p 8501:8501 --env-file .env -v polymath-data:/app/data polymath-ai
```

Worth doing once before touching AWS: it proves the image actually builds and runs, so if anything breaks during deployment you already know it isn't the Dockerfile.

---

## Deploy to AWS EC2

The full walkthrough — including a plain-English explanation of the Dockerfile, the CI/CD pipeline, self-hosted runners, and why this project doesn't use Kubernetes — lives in **[DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)**. Start there if you're deploying for the first time.

<details>
<summary>Quick reference (no explanations — see DEPLOYMENT_GUIDE.md for the full version)</summary>

## Deploy to AWS EC2 — full CI/CD, start to finish

This is written for a first deployment with **no existing AWS account**. Follow it top to bottom; each step only needs what the previous one produced. Nothing here calls the AWS API from GitHub — the deploy job runs *on* your EC2 box as a **self-hosted runner**, so you never need an IAM access key pair for this pipeline. The only secrets GitHub needs are Docker Hub credentials and your app's own API keys.

> **Cost note:** `faiss-cpu` + Streamlit + embeddings want more than the free-tier `t2.micro` (1 GB RAM) comfortably gives you. The steps below use a `t3.medium` (4 GB RAM, ~2 vCPU), which is **not** free-tier — it costs a small amount per hour while it's running (a few cents). Stop or terminate the instance (last section) once you're done practicing so it doesn't keep billing.

### 0. What you'll need before starting
- A GitHub account with this repo pushed to it (on a branch; you'll merge to `main` at the end)
- An email address and a credit/debit card (AWS requires one to sign up, even if you stay on free-tier-eligible usage)
- 30–45 minutes

### 1. Create your AWS account
1. Go to <https://aws.amazon.com/> → **Create an AWS Account**.
2. Follow the signup flow (email, password, card, phone verification). Choose the **Basic support plan** (free).
3. Once you land on the AWS Console home page, you're done with this step.

**Set a budget alert (strongly recommended, 2 minutes):** search for **Billing and Cost Management** → **Budgets** → **Create budget** → a zero-spend or $5 monthly budget with an email alert. This way you find out immediately if something is left running by accident.

### 2. Create a Docker Hub account
1. Go to <https://hub.docker.com/> → **Sign up** (free). Skip if you already have one.
2. Go to **Account Settings → Security → Personal access tokens → Generate new token**. Give it a name like `polymath-ci` and **Read & Write** scope.
3. Copy the token now — Docker Hub only shows it once. You'll use it as `DOCKER_PASSWORD` in step 6 (safer than your real password, and revocable).

### 3. Launch the EC2 instance
1. In the AWS Console, search **EC2** → **Launch instance**.
2. **Name:** `polymath-ai-server` (anything you like).
3. **Application and OS Images:** choose **Ubuntu** (the default Ubuntu Server LTS is fine).
4. **Instance type:** `t3.medium` (or `t2.medium`). This is the one setting that costs money — see the cost note above.
5. **Key pair:** click **Create new key pair**, name it `polymath-ai`, keep the default format, and download it. You likely won't need it (step 5 uses the browser-based connection), but keep it safe regardless.
6. **Network settings → Edit:**
   - Keep "Allow SSH traffic from" checked, scoped to **My IP** if you can (not required for this pipeline, but good hygiene).
   - Check **Allow HTTP traffic from the internet** and **Allow HTTPS traffic from the internet**.
7. **Configure storage:** raise it to **32 GB** (gp3 is fine).
8. Click **Launch instance**. Wait until its **Instance state** shows **Running** (refresh the instances list).

### 4. Open port 8501 (Streamlit's port)
1. Select your instance → **Security** tab → click the security group link.
2. **Edit inbound rules → Add rule**:
   - Type: **Custom TCP**, Port range: **8501**, Source: **Anywhere-IPv4** (`0.0.0.0/0`).
3. **Save rules.**

### 5. Connect to the instance and install Docker
1. Select the instance → **Connect** → **EC2 Instance Connect** tab → **Connect**. This opens a browser terminal — no SSH client needed.
2. Run these one at a time:
   ```bash
   sudo apt-get update && sudo apt-get upgrade -y
   curl -fsSL https://get.docker.com -o get-docker.sh
   sudo sh get-docker.sh
   sudo usermod -aG docker ubuntu
   ```
3. Close this terminal tab and reconnect (**Connect** again) so the group membership takes effect, then confirm:
   ```bash
   docker version
   ```

### 6. Register the instance as a GitHub Actions self-hosted runner
1. In your GitHub repo: **Settings → Actions → Runners → New self-hosted runner**.
2. Choose **Linux** / **x64**. GitHub shows you a block of commands — run them in the same EC2 browser terminal from step 5, in order: the `mkdir`/`curl`/`tar` block, then `./config.sh ...`.
3. When `config.sh` asks questions, press **Enter** to accept every default (runner group, name, work folder, labels) — this repo's workflow targets the default `self-hosted` label, so no custom label is needed.
4. **Do not use GitHub's suggested `./run.sh` to start it** — that only runs while the terminal tab stays open, and stops the moment you disconnect or the browser sleeps. Instead, install it as a background service so it survives disconnects and reboots:
   ```bash
   sudo ./svc.sh install
   sudo ./svc.sh start
   ```
5. Back in GitHub (**Settings → Actions → Runners**), refresh — your runner should show **Idle**.

### 7. Add the GitHub repository secrets
**Settings → Secrets and variables → Actions → New repository secret.** Add each of these (names must match exactly — the pipeline checks for them and fails fast if one's missing):

| Secret | Value |
|---|---|
| `DOCKER_USERNAME` | Your Docker Hub username |
| `DOCKER_PASSWORD` | The access token from step 2 |
| `IMAGE_NAME` | e.g. `polymath-ai` — the image repo name on Docker Hub |
| `GOOGLE_API_KEY` | From [Google AI Studio](https://aistudio.google.com/apikey) |
| `TAVILY_API_KEY` | From [tavily.com](https://tavily.com) |
| `OPENWEATHER_API_KEY` | From [openweathermap.org](https://openweathermap.org/api) |
| `ALPHA_VANTAGE_API_KEY` | From [alphavantage.co](https://www.alphavantage.co/support/#api-key) |
| `SIGNUP_CODE` | Any password-like value of your choosing (see warning below) |
| `LANGSMITH_TRACING` | `true` to trace with LangSmith, or `false` to skip it — either way the secret must exist |
| `LANGSMITH_ENDPOINT` | `https://api.smith.langchain.com` (fine even if tracing is `false`) |
| `LANGSMITH_API_KEY` | A real key from [smith.langchain.com](https://smith.langchain.com) if tracing, otherwise any placeholder text |
| `LANGSMITH_PROJECT` | A project name, real or placeholder |

> ⚠️ **Set `SIGNUP_CODE` before you deploy.** Without it, anyone who finds your instance's public IP can sign up and start using your API keys (and running up your bills). The sign-up form will ask for this invite code once it's set.

### 8. Deploy
```bash
git checkout -b production   # or work directly on main, your call
git add .
git commit -m "Deploy Polymath AI"
git push -u origin production
```
Open a PR and merge to `main` (pushing straight to `main` works too — the workflow triggers on any push to `main`). Then: **GitHub repo → Actions tab** and watch the three jobs run in order:

1. **Continuous Integration** — installs dev deps, runs `ruff check .`, runs `pytest -v`. Any failure here stops the pipeline before anything touches AWS.
2. **Build and Push Docker Image** — builds the image from the `Dockerfile` and pushes `DOCKER_USERNAME/IMAGE_NAME:main` to Docker Hub.
3. **Deploy to AWS EC2** — runs *on your EC2 instance* (that's what `runs-on: self-hosted` means): pulls the new image, stops the old container, starts the new one on port 8501 with a persistent `stapp-data` volume, waits for `/_stcore/health` to respond, and prints recent logs either way.

### 9. Visit your live app
EC2 console → your instance → copy **Public IPv4 DNS** (or the public IP) → open `http://<that-address>:8501` in your browser. Sign up using your `SIGNUP_CODE`, log in, and try a chat, a PDF upload, and the job tracker.

### 10. See the "no manual redeploy" part for yourself
Change something small (a label, a color, a line of copy), then:
```bash
git add .
git commit -m "Small tweak"
git push origin main
```
Watch the **Actions** tab again — same three jobs, same instance, and the live app updates itself without you touching the EC2 console. This is the whole point of CI/CD: you stop manually logging in to redeploy, and the app never has to go offline for you to do it.

### Troubleshooting
- **A job fails on "X secret is missing"** → you missed one in step 7; add it and re-run the failed job from the Actions tab (or push again).
- **Deploy step succeeds but the site won't load** → check the security group (step 4) actually has port 8501 open, and that you're using **http**, not https.
- **Container starts then exits, or the health check fails** → on the EC2 instance: `docker logs --tail 100 stapp` — this is almost always a missing/invalid API key or a bad `.env`-equivalent secret value.
- **Runner shows "Offline" in GitHub** → on the EC2 instance, inside the runner folder: `sudo ./svc.sh status`, and `sudo ./svc.sh start` if it's stopped. If the instance itself was stopped/restarted, the service starts automatically on boot once installed via `svc.sh`.
- **You changed a secret's value** → secrets aren't retroactive; re-run the workflow (Actions tab → latest run → **Re-run all jobs**) or push any commit to pick it up.

### When you're done practicing: avoid ongoing charges
1. **EC2 Console → Instances** → select your instance → **Instance state → Terminate instance**. (Stopping instead of terminating still bills for the attached EBS storage; terminating removes it.)
2. **GitHub repo → Settings → Actions → Runners** → remove the now-dead runner.
3. If you created an IAM user with access keys for anything beyond what's in this guide, deactivate/delete those keys too.
4. Optionally delete the image from Docker Hub (**Repositories → your image → Settings → Delete repository**) — or leave it, Docker Hub's free tier doesn't charge for storage on public repos.

</details>
