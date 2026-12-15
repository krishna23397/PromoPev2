# Deploying ShelfGuard on an Azure VM

One Linux VM runs one process: `demo/server.py` serves the built app and its API on
`127.0.0.1:8765`. nginx in front adds HTTPS and a sign-in. Nothing else is needed: no
database server, no container runtime.

```
browser ──HTTPS──> nginx :443 (sign-in) ──> demo/server.py 127.0.0.1:8765 ──> data/, research/, runs/
                                                         └──> the model API in .env (optional)
```

## 1. The VM

| Setting | Value |
|---|---|
| Image | Ubuntu Server 22.04 or 24.04 LTS (uv installs the Python 3.12 the repo asks for) |
| Size | Standard_B2s (2 vCPU, 4 GB) is enough for one team; B4ms for 1,000 retailers × 5 years |
| Disk | 64 GB Premium SSD |
| Inbound ports (NSG) | 443 and 80 from your users (80 only for the certificate); 22 from your own IP only |
| Never open | 8765. The app has no sign-in of its own: nginx is the only way in |

## 2. Install

```bash
sudo apt update && sudo apt install -y git nginx apache2-utils certbot python3-certbot-nginx
# Node 20.19 or newer, for building the app
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash - && sudo apt install -y nodejs
# A user for the service, and the code
sudo useradd --system --create-home --shell /bin/bash shelfguard
sudo mkdir -p /opt/shelfguard && sudo chown shelfguard: /opt/shelfguard
sudo -iu shelfguard
curl -LsSf https://astral.sh/uv/install.sh | sh && source ~/.local/bin/env
git clone https://github.com/mickstich2606-pixel/PromoPe.git /opt/shelfguard
cd /opt/shelfguard && git checkout shelfguard-checklist
uv sync --all-extras                      # Python and its packages (no database drivers)
cd frontend/roizor-studio && npm ci && npm run build && cd ../..
```

## 3. Settings and data

```bash
cp .env.example .env && chmod 600 .env    # then fill MODEL_PROVIDER and its keys, or leave it empty
```

Put the data in `data/out/` (copy your folder with `scp -r`, or make the sample data),
then run the pipeline once so the pages have results:

```bash
uv run python data/generate.py --seed 42 --out data/out     # sample data only
uv run python -m research.eval --data-dir data/out          # writes research/results.json
```

Database connectors need their driver installed by hand on the VM, for example
`uv pip install "psycopg[binary]"` for PostgreSQL. Folder connectors need nothing.

## 4. Run it as a service

```bash
exit                                        # back to your own user
sudo cp /opt/shelfguard/deploy/shelfguard.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now shelfguard
curl -s http://127.0.0.1:8765/api/health    # {"ok": true, ...}
```

## 5. nginx, sign-in and HTTPS

```bash
sudo htpasswd -c /etc/nginx/shelfguard.htpasswd analyst1   # one line per person; -c only the first time
sudo cp /opt/shelfguard/deploy/nginx-shelfguard.conf /etc/nginx/sites-available/shelfguard
sudo sed -i 's/shelfguard.example.com/YOUR.DNS.NAME/' /etc/nginx/sites-available/shelfguard
sudo ln -s /etc/nginx/sites-available/shelfguard /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d YOUR.DNS.NAME       # HTTPS, renewed automatically
```

## 6. Check it end to end

1. Open `https://YOUR.DNS.NAME`, sign in, open ShelfGuard → Overview.
2. Pick a retailer in the filter (top right): the counts narrow. Clear it.
3. Analyst queue: click a row; the panel opens on the right; the arrows step through lines.
4. Playground: ten ready-made answers show; ask one question; the counter shows 19 of 20 left.
5. Rules: change *Questions per chat*, save, and see it in the Playground's counter.
6. AI metrics: today's and this month's AI budget.
7. Run pipeline with the model off: it ends with PASS when the data has an answer key.

## Updating

```bash
sudo -iu shelfguard /opt/shelfguard/deploy/update.sh
sudo systemctl restart shelfguard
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

## Operating notes

- **Logs:** `journalctl -u shelfguard -f`.
- **Cost controls:** questions per chat, the daily and monthly AI budget, rules first and
  the FAQ count are on the Rules page (`usecase/rules.yaml`, `chat:` section). Past a
  budget the assistant keeps answering with its rules, at no cost, until the next day or month.
- **Back up** `research/` (chat memory and results), `usecase/rules.yaml`, `runs/connectors.json`
  and your data folder. `.env` holds keys: keep it out of backups that others can read.
- **One process, one VM:** it keeps its state in files, so run one copy. For more users,
  use a bigger VM rather than several copies behind a load balancer.
