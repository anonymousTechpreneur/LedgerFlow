# LedgerFlow

LedgerFlow is a voice-first ledger for Indian grocery businesses. It turns
Hindi, Hinglish or English requests into reviewable transaction drafts and
provides balances, inventory and reports.

## What you need

- [Git](https://git-scm.com/downloads), [Docker Desktop](https://www.docker.com/products/docker-desktop/)
  with Docker Compose, and internet for the first build and model download.
- For the default **local AI** setup: an NVIDIA GPU available to Docker. The
  tested configuration is Windows, 16 GB RAM and an RTX 4060 with 8 GB VRAM.
  Keep at least 15 GB free for images, the model and build files.
- On Windows, enable Docker Desktop's **WSL 2 backend**, update WSL and install
  a current NVIDIA driver. Follow [Docker's GPU setup guide](https://docs.docker.com/desktop/features/gpu/).
  On Linux, configure the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html).
- No API key, Python, Node.js or separate Ollama installation is required for
  the default local-AI demo. No NVIDIA GPU? See [Run without an NVIDIA GPU](#optional-groq-and-no-gpu-setup).

## Start the demo

Start Docker Desktop and wait until it is running. In Windows PowerShell:

```powershell
git clone https://github.com/anonymousTechpreneur/LedgerFlow.git
cd LedgerFlow
Copy-Item .env.example .env
```

On macOS or Linux, use `cp .env.example .env` instead of `Copy-Item`. If Docker
does not have access to an NVIDIA GPU, continue with
[Run without an NVIDIA GPU](#optional-groq-and-no-gpu-setup) instead.

With an NVIDIA-enabled Docker GPU, build and start everything:

```powershell
docker compose up -d --build
```

Open **http://localhost:8080** and sign in with **`demo` / `demo1234`**.
The first startup downloads container images and the local model, builds the
app, runs database migrations and adds demo data. The website can open while
the model is still downloading; wait for model initialization before trying
AI requests.

To check progress:

```powershell
docker compose ps -a
docker compose logs --tail 20 ollama-init
docker compose exec ollama ollama ps
```

`ollama-init` downloads and warms the model once, then **exits with code 0**;
it is not supposed to stay running. The last command shows the loaded model
and whether it uses the GPU. The app health check is
http://localhost:8080/api/v1/health.

The default model is `qwen3.5:4b-q4_K_M`, downloaded into `.ollama` in the
project folder and reused on later starts. First download and cold startup can
take much longer than subsequent requests. To store models on another drive,
set `OLLAMA_MODELS_DIR` in `.env` before starting, for example
`OLLAMA_MODELS_DIR=D:\LedgerFlowModels` on Windows.

## Try it

1. Select a firm on Home. Demo parties, products and opening stock are already
   available.
2. Type `Shyam Agarwal ko 2 kg chana dal 80 rupaye kilo cash mein becha` and
   press **Send**. The assistant may ask you to select or create a party or
   product, or clarify missing details.
3. Review the draft, its items, total and payment. Edit it if needed, for
   example `change quantity to 3 kg for chana dal`. Nothing is posted until
   you explicitly choose **Confirm & Save**.
4. Try `current stock`, `chana dal ka kitna stock bacha hai`, or
   `pichhle mahine ki total sales batao`. Open **Stock**, **Ledger**,
   **History** and **Reports** to inspect the results.

For a known product, a draft can reuse the most recent posted price for the
same firm and sale/purchase type; it is labelled in the draft and can be
changed using **Change price**, or by typing `change chana dal rate to 90`.
Demo products also have clearly labelled illustrative buy/sell reference prices,
shared across the business's firms. These are sample data, not market prices
or posted transactions. When no suitable posted price exists, a draft may use a
demo reference price instead; review and change it before saving. Without either
price, the assistant asks for one. Clarification fields also accept typed or
dictated sentences, although ambiguous answers may need to be repeated more
explicitly.

Existing demo databases created before reference prices were added can be
enriched after the app starts:

```powershell
docker compose exec api uv run --no-sync python -m app.db.seed.loader --add-reference-prices
```

This only fills missing reference prices for matching, unmodified demo products.
It does not replace existing reference prices or create transactions.

Typing works without speech software. For dictation, install
[Wispr Flow](https://docs.wisprflow.ai/articles/6409258247-starting-your-first-dictation)
separately, focus a text field, dictate, review the text and press Send. Wispr
does not require the Groq key. A Groq transcription API endpoint is available
when configured, but the current chat UI does not expose a recording button.

## Optional: Groq and no-GPU setup

To use Groq for online fallback or the transcription API, add your own
`GROQ_API_KEY` to `.env`. The example file already names the Groq models. Apply
changes with `docker compose up -d --no-deps api`. An unavailable local model
may fall back to Groq; an invalid local response does not. Text or audio sent to
Groq leaves your device, and account limits or charges may apply.

**Without an NVIDIA GPU**, edit `.env` and set `LLM_LOCAL_MODEL=`. Optionally
add a Groq key, then start only these services:

```powershell
docker compose up -d --build db api web
```

Open the same URL and use the same demo login. Without a Groq key, the app still
supports manual workflows and selected rule-based commands, but requests
requiring AI and Groq transcription will be unavailable. This option does not
download or run the local model. On macOS, use this path unless you have a
separately supported NVIDIA Docker setup.

## Troubleshooting

- **Cannot start Ollama / GPU error:** confirm Docker can access the NVIDIA GPU
  using the GPU setup guide above, or use the no-GPU instructions.
- **AI unavailable or slow on first use:** check the initializer logs and
  `ollama ps` above. Internet is required for the initial model download.
  Check disk space and Docker's available memory if loading fails.
- **Port 8080 in use:** set `WEB_PORT=8081` in `.env`, run `docker compose up -d`,
  and open `http://localhost:8081`. In the no-GPU setup, use
  `docker compose up -d --no-deps web` instead.
- **App or demo login fails:** run `docker compose ps -a` and
  `docker compose logs --tail 50 api`. Demo credentials are created only when
  seeding a fresh database; changing `.env` does not replace an existing user.
- **A request is awaiting a response:** retry the same request. If the server
  already received it, check drafts and history before clearing the warning or
  sending another request.

Stop with `docker compose stop`; restart with `docker compose up -d`, or
`docker compose up -d db api web` for the no-GPU setup. Data and generated
application secrets are stored in Docker volumes. Do **not** use
`docker compose down -v` unless you intend to delete that data. Keep `.env`
private and never commit API keys.

## How it works and limitations

The app runs a React frontend, FastAPI backend, PostgreSQL and Ollama in Docker.
Common commands use deterministic rules; other requests use the local model
first. Draft validation and integer-paise accounting remain in application code.
Freeform reports may use validated, scoped read-only AI-generated SQL; check
the interpretation and results before relying on them.

The demo credentials and default settings are for local evaluation, not a
public production deployment. Wispr is a separate application. The local app
can run without internet after its images and model are available, but posting
still requires the running backend; offline transaction synchronization is not
reliable. GST/e-invoicing, multi-user roles and ERP integration are not
implemented.
