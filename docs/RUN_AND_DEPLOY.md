# Running and deploying ShelfGuard

This guide is for anyone evaluating ShelfGuard. It covers four ways to run it:

| Path | Time | What you get |
| --- | --- | --- |
| [A. The scored run](#a-the-scored-run-no-browser) | 5 min | The pipeline on the data, `research/results.json` and a scorecard with PASS or FAIL |
| [B. The app on your computer](#b-the-app-on-your-computer) | 10 min | The full app (every page plus the chat) at `http://127.0.0.1:8765` |
| [C. A cloud VM](#c-a-cloud-vm-azure-aws-or-google-cloud) | 30 min | The same app on Azure, AWS or Google Cloud, behind HTTPS and a sign-in |
| [D. With an AI model](#d-turning-on-an-ai-model-optional) | +2 min | Turns on the AI agent, the AI matching methods and the chat's AI planner |

Paths A to C need no API key, cost nothing and work offline. Every step below was run from a fresh clone before this guide was written.

## What you need

| Tool | Version | Used for |
| --- | --- | --- |
| Python | 3.11 or newer | Everything on the server. `uv` installs it for you if it is missing |
| [uv](https://docs.astral.sh/uv/) | any recent | Creates `.venv` and installs the exact versions in `uv.lock` |
| Node.js | 20.19 or newer | Building the web app (paths B and C only) |
| git | any | Getting the code |
| make | optional | Shortcuts. Each `make` target below is followed by the plain command it runs |

The supported operating systems are Linux, macOS and Windows; on Windows, use Git Bash or PowerShell. You don't need a database server, Docker or a GPU. To install uv:

```bash
# Linux / macOS
curl -LsSf https://astral.sh/uv/install.sh | sh
# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

## Get the code and install

```bash
git clone https://github.com/mickstich2606-pixel/PromoPe.git
cd PromoPe
git checkout shelfguard-checklist
uv sync --all-extras          # or: make setup
```

`--all-extras` matters. A plain `uv sync` leaves out the model SDKs, and then path D can't work.

---

## A. The scored run (no browser)

```bash
uv run python data/generate.py --seed 42 --out data/out                 # make data
uv run python -m research.eval --data-dir data/out --offline            # make eval
```

Expected output, in about 40 seconds:

```
seed 42: 600 deductions, 8091 visits, 122 agreements, auto-file 105, ...
[1/9] sources ... [9/9] outcomes   ok
Filed automatically: 105 deductions, INR 8,605,000. Analyst queue: 40. Valid, left alone: 455.
Run ok: 9/9 steps, 0 model calls, $0.0000
match 100.0%  finding 100.0%  auto 87.5%  valid filed 0  PASS
```

| File | What it holds |
| --- | --- |
| `research/results.json` | Every deduction's finding with its evidence, plus cost, runtime and model calls |
| `research/scorecard.md` | The pass test against the answer key, the matching methods side by side, the injection test |
| `runs/<timestamp>.json` | The run record: per step, what it read and wrote, its decisions, model calls and cost |

**On your own data.** Point `--data-dir` at any folder that follows `data/SCHEMA.md`:

```bash
uv run python -m research.eval --data-dir path/to/their/data --offline
```

`results.json` is written whether or not the folder has an answer key (`_key/`). The system itself never reads `_key/`; only the scorer does.

**Other options**

| Command | What it does |
| --- | --- |
| `uv run python -m research.eval --data-dir data/out --gate on` | Turns on the data-quality gate: lines that rest on bad data go to REVIEW DATA |
| `uv run python -m shelfguard.run --data-dir data/out` (`make demo`) | Same pipeline as a dry run, printing the report |
| `uv run python -m research.benchmark --data-dir data/out` (`make benchmark`) | Exact, fuzzy, normalized and model matching measured side by side |
| `uv run python -m shelfguard.rules_config show` (`make rules`) | The rules the system runs on |
| `make check` | Format, lint, strict types and the 343 tests (no model needed) |

---

## B. The app on your computer

Do path A first, so the pages have a run to show. Then build the web app once and start the server:

```bash
cd frontend/roizor-studio && npm ci && npm run build && cd ../..
uv run python demo/server.py --data-dir data/out --ui frontend/roizor-studio/dist
```

1. Open **http://127.0.0.1:8765/shelfguard**.
2. Sign in with any email address. There is no password; the email only names your account in this browser. You come back to ShelfGuard.

**Checks that take five minutes**

| Where | What to do | What you should see |
| --- | --- | --- |
| Overview | Look at the top row | Filed automatically 105, Needs a person 40, Valid 455; "Passes the test" in the top bar |
| Filter (top right) | Pick one retailer, then Clear | Every count narrows to that retailer, then comes back |
| Analyst queue | Press a row, then the arrows in the panel | The line opens on the right with its rule checks, brief and visits; the arrows step through lines |
| Agreements | Press an agreement with amendment chips | The signed terms, what each amendment changed, and the deductions that cite it |
| Playground | Press "See the rows" on a ready-made answer | A chart and a table at $0; "20 of 20 questions left" (FAQs are not counted) |
| Playground | Type a question, for example "Top stores where compliance is not met" | Answered by the rules ("sure, no model"); the counter drops to 19 |
| Rules | Change *Questions per chat* and save | The Playground's counter uses the new number |
| Run pipeline | Start a run with the model off | Nine steps finish one by one; it ends with PASS |
| Research & proof | Read the method table | Normalized matching at 100% for $0, and why the model is held back for the uncertain tail |
| AI metrics | Look at the budget tiles | Today's and this month's AI spend against the caps |

**For frontend development:** `npm run dev` in `frontend/roizor-studio` serves the app with live reload at `http://127.0.0.1:5173`. It sends `/api` to the Python server on port 8765, so start that server without `--ui`.

---

## C. A cloud VM (Azure, AWS or Google Cloud)

ShelfGuard is one Python process that serves both the API and the built app, and it keeps its state in files. Any Linux VM can run it, and the steps are the same on every cloud. Only creating the VM differs.

```
browser --HTTPS--> nginx :443 (sign-in) --> demo/server.py 127.0.0.1:8765 --> data/, research/, runs/
                                                    \--> the model API in .env (optional)
```

### C1. Create the VM

| Setting | Azure | AWS | Google Cloud |
| --- | --- | --- | --- |
| Service | Virtual machines | EC2 | Compute Engine |
| Image | Ubuntu Server 22.04 or 24.04 LTS | Ubuntu Server 22.04 or 24.04 LTS | Ubuntu 22.04 or 24.04 LTS |
| Size (2 vCPU, 4 GB or more) | Standard_B2s | t3.medium | e2-medium |
| Disk | 64 GB SSD | 64 GB gp3 | 64 GB balanced PD |
| Sign-in | SSH public key, user `azureuser` | Key pair, user `ubuntu` | SSH key, your user |
| Open ports | 22 (your IP only), 80, 443 | Security group: 22 (your IP), 80, 443 | Firewall: 22 (your IP), 80, 443 |

Never open port 8765. The app has no sign-in of its own, so nginx must be the only way in.

To make an SSH key:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/shelfguard-vm -C shelfguard-vm
cat ~/.ssh/shelfguard-vm.pub        # paste this line into the cloud's "public key" field
ssh -i ~/.ssh/shelfguard-vm <user>@<vm-public-ip>
```

### C2. Install on the VM

```bash
sudo apt update && sudo apt install -y git nginx apache2-utils certbot python3-certbot-nginx
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash - && sudo apt install -y nodejs
sudo useradd --system --create-home --shell /bin/bash shelfguard
sudo mkdir -p /opt/shelfguard && sudo chown shelfguard: /opt/shelfguard

sudo -iu shelfguard
curl -LsSf https://astral.sh/uv/install.sh | sh && source ~/.local/bin/env
git clone https://github.com/mickstich2606-pixel/PromoPe.git /opt/shelfguard
cd /opt/shelfguard && git checkout shelfguard-checklist
uv sync --all-extras
cd frontend/roizor-studio && npm ci && npm run build && cd ../..
cp .env.example .env && chmod 600 .env        # leave MODEL_PROVIDER empty, or see path D
uv run python data/generate.py --seed 42 --out data/out   # or copy your data in with scp -r
uv run python -m research.eval --data-dir data/out --offline
exit
```

### C3. Run it as a service

```bash
sudo cp /opt/shelfguard/deploy/shelfguard.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now shelfguard
curl -s http://127.0.0.1:8765/api/health      # {"ok": true, "results": true, ...}
```

The unit file (`deploy/shelfguard.service`) runs as the `shelfguard` user, listens on 127.0.0.1 only, restarts on failure, and can write only inside `/opt/shelfguard`.

### C4. nginx, sign-in and HTTPS

```bash
sudo htpasswd -c /etc/nginx/shelfguard.htpasswd evaluator     # -c only for the first user
sudo cp /opt/shelfguard/deploy/nginx-shelfguard.conf /etc/nginx/sites-available/shelfguard
sudo sed -i 's/shelfguard.example.com/YOUR.DNS.NAME/' /etc/nginx/sites-available/shelfguard
sudo ln -s /etc/nginx/sites-available/shelfguard /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d YOUR.DNS.NAME
```

To get a DNS name:

| Cloud | Where |
| --- | --- |
| Azure | The VM's public IP → Configuration → DNS name label (`<label>.<region>.cloudapp.azure.com`) |
| AWS | An Elastic IP plus a Route 53 record, or any DNS you control |
| Google Cloud | A static external IP plus a Cloud DNS record, or any DNS you control |

**Without a DNS name** (for a quick evaluation only): skip certbot and open `http://<vm-public-ip>`. The sign-in still applies, but the traffic is not encrypted.

### C5. Check it

Open `https://YOUR.DNS.NAME/shelfguard`, enter the nginx user and password, then sign in to the app with any email. Run the five-minute checks from path B.

### Updating, logs and backups

```bash
sudo -iu shelfguard /opt/shelfguard/deploy/update.sh
sudo systemctl restart shelfguard
journalctl -u shelfguard -f          # logs
```

Use the script, not a plain `git pull`. The app rewrites files that git tracks:
`research/scorecard.md` on every run, and `usecase/rules.yaml` from the Rules page. A
plain pull stops with "local changes would be overwritten". The script handles both:

- **Results** are put back to the committed copy; the next run writes them again.
- **Rules changed on this server are kept**, with the update's own rule changes merged in.
  If both changed the same line, the server's file is kept and the update's is left beside
  it as `usecase/rules.yaml.new`.
- **Tools are checked first:** if Node.js is older than 20.19, or uv is missing, it stops
  before changing anything.

Back up `research/` (chat memory and results), `usecase/rules.yaml`, `runs/` and the data folder. Keep `.env` private. Run a single copy: the app keeps its state in files, so scale up to a bigger VM rather than out to several. More detail is in `docs/DEPLOY_AZURE.md`.

---

## D. Turning on an AI model (optional)

```bash
cp .env.example .env
# then set, for example:
#   MODEL_PROVIDER=azure
#   AZURE_OPENAI_ENDPOINT=...       (as given; a trailing /responses is fine)
#   AZURE_OPENAI_API_KEY=...
#   MODEL_PRICE_PER_MTOK=<in>,<out> (US$ per million tokens, from the provider's price page)
```

| Provider | `MODEL_PROVIDER` | Settings |
| --- | --- | --- |
| Azure AI (GPT-6.2-Sol) | `azure` | `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY` |
| AWS Bedrock (Claude Sonnet 5.5) | `bedrock` | `AWS_REGION`, plus a credentials file or the access-key lines |
| Microsoft Foundry (Claude) | `foundry` | `ANTHROPIC_FOUNDRY_RESOURCE`, `ANTHROPIC_FOUNDRY_API_KEY` |
| Anthropic or OpenAI direct | `anthropic` / `openai` | `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` |

Commands run through `make` read `.env` on their own. Plain commands need `--env-file .env`:

```bash
uv run --env-file .env python -m research.eval --data-dir data/out
uv run --env-file .env python demo/server.py --data-dir data/out --ui frontend/roizor-studio/dist
uv run --env-file .env python -m research.benchmark --data-dir data/out --with-model
```

**Cost guard rails**

| Guard rail | Where it is set |
| --- | --- |
| Spending cap per pipeline run (default $2.00) | `MODEL_BUDGET_USD` in `.env` |
| Daily and monthly AI budget for the chat ($1 and $20) | The app's Rules page |
| Question limit per chat (default 20) | The app's Rules page |
| Answers already paid for are replayed at $0 | `runs/model_cache.sqlite` |

On the VM, put the same lines in `/opt/shelfguard/.env` and run `sudo systemctl restart shelfguard`.

---

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| Pages say there are no results yet | No run has happened on this data. Run `research.eval` (path A), or press Run pipeline in the app |
| `ModuleNotFoundError: openai` or `anthropic` | Installed with a plain `uv sync`. Run `uv sync --all-extras` |
| The model toggle is greyed out in the chat | `MODEL_PROVIDER` is empty, or the server was started without `--env-file .env` |
| `Address already in use` on 8765 | Another copy is running. Stop it, or pass `--port 8766` |
| Blank page after `git pull` | The app wasn't rebuilt. Run `npm ci && npm run build`, then restart the server |
| 502 Bad Gateway from nginx | The service is down. Check `sudo systemctl status shelfguard` and `journalctl -u shelfguard` |
| A database connector says its driver is missing | Drivers aren't in the default install. Run the command the message shows, for example `uv pip install "psycopg[binary]"` |
| The browser shows an error after an update | An old page is still open. Reload it |
