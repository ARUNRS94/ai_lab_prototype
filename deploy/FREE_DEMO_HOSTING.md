# Hosting the demo for free

The app is one container. It listens on `$HOST:$PORT` (the Dockerfile sets `0.0.0.0:8080`).
No database or model is required: without `REDIS_URL` it uses an in-memory session
store, and without `MODEL_BASE_URL` it uses the built-in extractive model.

The demo sign-in has no passwords: anyone with the link can act as any demo user.
Share the link only with the interview panel. All data in `data/` is fictional.

## Option A: Azure Container Apps (matches "Azure preferred")

Azure Container Apps has a monthly free grant on the Consumption plan and can scale to zero.

```bash
az login
az group create -n ailab-demo -l uaenorth
az containerapp up -n ailab-demo -g ailab-demo --source . --ingress external --target-port 8080
```

`az containerapp up` builds the Dockerfile in Azure and prints the public URL.
Set min replicas to 0 so it costs nothing when idle (first request then takes a few seconds).

Cost note: building with `--source` creates an Azure Container Registry, which is billed
(small monthly charge). To stay at zero, build the image yourself, push it to a free public
registry (GitHub Container Registry or Docker Hub), and deploy with
`az containerapp up -n ailab-demo -g ailab-demo --image ghcr.io/<you>/ailab:0.2.0 --ingress external --target-port 8080`.
Check the current free grant on the Azure Container Apps pricing page before you start.

## Option B: Render (no credit card)

`render.yaml` in the repo root is a Render Blueprint: one free Docker web service in
Frankfurt with a `/health` check. Render injects `PORT`; nothing else to set.

1. Push the code to GitHub (the branch you want to deploy, normally `main`).
2. Sign in at https://dashboard.render.com with GitHub and allow access to the repository.
3. New > Blueprint > select the repository and branch > Apply.
4. Wait for the first build (about 3-5 minutes; follow it under the service's Logs tab).
5. Open the `https://ailab-demo-xxxx.onrender.com` URL shown on the service page.
   `/health` should return `{"status": "ok", ...}`.

Every push to that branch redeploys automatically. To deploy without the Blueprint,
use New > Web Service > the repo > Language: Docker > Instance type: Free, and set
Health Check Path to `/health`.

Free services sleep after 15 minutes idle and take about a minute to wake: open the link
a few minutes before the demo. The in-memory audit log restarts with each wake.

## Option C: your laptop + a free tunnel (best for a live interview)

```bash
pip install -r requirements.txt
python main.py serve                      # http://localhost:8080
cloudflared tunnel --url http://localhost:8080   # prints a temporary public https link
```

This also fits the story: the platform runs on your own machine, offline.

## Optional: a real local model

Install Foundry Local (or Ollama), start a small model, then:

```bash
set MODEL_BASE_URL=http://localhost:<port>/v1   # the endpoint Foundry Local prints (use export on macOS/Linux)
python main.py serve
```

Edit `config.json > models > profiles` to the model names you loaded. The header badge
shows which model is answering.
