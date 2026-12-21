# Deploying FourEyes (free, about 10 minutes)

The code is already on GitHub at `thehaniyaakhtar/FourEyes`. You need two free things: an AI key and a
Streamlit Community Cloud app.

> Why not Hugging Face Spaces? As of late 2026, new free accounts report Gradio and Docker Spaces being
> gated behind a paid plan. Streamlit Community Cloud is free and deploys straight from GitHub.

## 1. Get free API keys (no card needed, nothing can bill you)
Get at least one; getting all three means a busy or rate-limited provider never stalls a demo, because
FourEyes switches to the next automatically.

| Provider | Where | Secret name | Keep it free |
|---|---|---|---|
| Groq | https://console.groq.com/keys | `GROQ_API_KEY` | free plan needs no payment method |
| Google Gemini | https://aistudio.google.com/apikey | `GEMINI_API_KEY` | create the key in a project **without billing set up** |
| OpenRouter | https://openrouter.ai/keys | `OPENROUTER_API_KEY` | don't buy credits; FourEyes only calls `openrouter/free` |

## 2. Deploy the web app
1. Go to https://share.streamlit.io and sign in with GitHub.
2. **Create app** → **Deploy a public app from GitHub**.
3. Repository `thehaniyaakhtar/FourEyes`, branch `main`, main file path `app.py`.
4. App URL: choose something like `foureyes`.
5. **Advanced settings**: Python version **3.12**, and under Secrets paste:
   ```toml
   GROQ_API_KEY = "gsk_your_key_here"
   ```
6. **Deploy**. The first build takes a few minutes.
7. Put the URL in the README's "Live demo" line.

### Public demo lock
Because your key is in the app's secrets, the deployed app only runs its built-in examples and the ledgerkit
demo repos, and tells visitors why. That's deliberate: code run on shared hosting can't be fully stopped from
finding the app's key. Leave it on for anything public. For a private deployment that should accept any code,
add `FOUREYES_ALLOW_CUSTOM_CODE = "true"` to the secrets.

## 3. Turn on the Autofix workflow (optional, 1 minute)
1. GitHub repo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**.
2. Add `GROQ_API_KEY` (and optionally `GEMINI_API_KEY`, `OPENROUTER_API_KEY`) with your keys.
3. **Actions** tab → **Autofix (run the agent)** → **Run workflow** → pick a bug.
   The audit report shows up on the run's summary page.

## 4. Record the demos (your safety net for presenting)
```bash
export GROQ_API_KEY=gsk_...
python -m bench.record_demos      # about 3 minutes; paced for the free tier
git add recordings && git commit -m "Record demo runs" && git push
```
Every demo then gets a **Replay recorded run** button. If Groq is slow, rate-limited or down while you present,
replay instead: the tests still run live, and the app labels the replies as recorded.

## 5. Fill in the real numbers
```bash
git clone https://github.com/thehaniyaakhtar/FourEyes && cd FourEyes
pip install -r requirements.txt
export GROQ_API_KEY=gsk_...          # Windows PowerShell: $env:GROQ_API_KEY="gsk_..."
python -m bench.run_eval --sleep 4          # single-file benchmark
python -m bench.run_eval --repos --sleep 10 # repo benchmark: fixed context vs investigating agent
git add bench/results && git commit -m "bench: add agent ablation results" && git push
```
The app's hero and Benchmark tab pick the results up automatically after the push.

## Troubleshooting
| Symptom | Fix |
|---|---|
| "No API key configured" | Secret names must be exactly `GROQ_API_KEY`, `GEMINI_API_KEY` or `OPENROUTER_API_KEY`. Reboot the app after editing secrets. |
| A toast says a provider is unavailable | Expected: FourEyes switched to the next free provider. If all are busy it waits 20 s and tries once more; after that, use **Replay recorded run**. |
| `model ... does not exist` or decommissioned | Groq retires models. Check https://console.groq.com/docs/models and set `FOUREYES_MODEL = "<new id>"` in secrets, or type it in the sidebar. |
| 429 rate limit / slow runs | The free plan allows roughly 8,000 tokens per minute and about 100 requests a day per model (check your account's limits page). FourEyes paces itself, but the full benchmark may need more than one day: use `--limit 7` and run in batches, or set `FOUREYES_TPM` to your real limit. |
| App is asleep | Free Streamlit apps sleep after inactivity. Open the link 5 minutes before you present. |
