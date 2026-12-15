# Theta Edge Node for Hermes Desktop

![Theta Edge Node](assets/cover.png)

A Hermes Desktop plugin that installs, runs, supervises and pays out from a Theta Edge Node. It opens as a page in the workspace and lists in the left sidebar with the other Hermes destinations (Capabilities, Messaging, TEC Launchpad, …).

> Built for the Nous Research Hermes Agent Plugin Hackathon (Nov 2026).
> Not affiliated with or endorsed by Theta Labs.

## Requirements

- Hermes Desktop 1.0.0 or newer (`requires_hermes: >=1.0.0`).
- Windows 10/11. The Edge Node app is Windows/macOS; this plugin targets the Windows build.
- The Edge Node's minimum hardware: 4 CPU cores, 16 GB RAM, 64 GB free disk (256 GB+ recommended). A CUDA GPU is optional.

## Install

From the catalog after the entry is merged:

```bash
hermes plugins install theta-edge-node
```

From this repo:

```bash
hermes plugins install https://github.com/ThetaPollinator/hermes-theta-edge-node
```

Then open **Capabilities → Plugins** and enable **Theta Edge Node**. The desktop half of a unified package is opt-in; without that toggle the sidebar row and page do not appear. After enabling, open **Theta Edge Node** in the left sidebar (or run **Open Theta Edge Node** from ⌘K).

## What it does

- **Node** — first-run setup downloads the official Theta Edge Node installer, verifies its pinned SHA-256 and Theta Labs Authenticode certificate, installs it, and launches it. After that: launch, stop, reinstall/update, version, holder address, sync/peer status, pending/paid TFUEL rewards, a 7-day rewards sparkline, offline notification, node logs and **Copy diagnostics**.
- **Install recovery** — the 5.2.26 installer unpacks to `%LOCALAPPDATA%\Programs\theta-pgn` and writes no `InstallLocation` registry value. The plugin scans `Programs\*`, the Uninstall registry keys (`InstallLocation`, `DisplayIcon`, `UninstallString`) and the usual fixed folders. **Recheck install** rescans on demand; a finished install is detected without restarting Hermes, and install progress is persisted so a restart resumes with the right state. If nothing is found the page tells the user to finish the installer window and recheck, or restart Hermes, which rescans at startup.
- **Uptime** — Hermes supervises the node: with **Keep node running** on, the plugin's supervisor thread checks every 45 seconds and relaunches `Theta Edge Node.exe` if it stopped while Hermes is running. **Start at Windows login** adds or removes `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\ThetaEdgeNode`. **Resume on Hermes launch** starts the node when Hermes opens if it was running at last exit.
- **Wallet** — reads the Edge Node's own internal wallet (`%APPDATA%\Theta Edge Node\ThetaEdgeNode\edgecore\mainnet\key\encrypted\<address>`, no `.json` suffix). Shows the address, liquid TFUEL balance and USD value. **Back up keystore to plugin data** copies the keystore into `plugin-data\theta-edge-node\keystore\` with a user-only ACL through `icacls`.
- **Wallet login** — sign in once with the node wallet password. The plugin verifies it by decrypting the keystore, backs up the keystore, and saves the password as a login item in the **Hermes credential vault** (`agent.vault_store`, encrypted at rest by the local vault key). The password is never written to plugin data, settings, logs or tool results. **Forget saved password** removes the vault item.
- **Auto-send TFUEL to Theta EdgeCloud** — in the Wallet tab, paste the TFUEL deposit address from the Theta EdgeCloud dashboard (Billing), choose a minimum balance and a fee reserve, and turn the toggle on. When the node wallet holds at least the minimum, the supervisor sends `balance − reserve` to that address. The page also has **Send now** and shows the last sweep (amount, destination, transaction hash).
- **Agent tools** — five tools on the `theta_edge_node` toolset:
  - `theta_node_status` — node, service, wallet and vault state (no secrets).
  - `theta_wallet_address` — public address, unlock state and TFUEL balance.
  - `theta_node_control` — `status | start | stop | recheck | install`.
  - `theta_tec_sweep` — `status | configure | sweep_now` for the EdgeCloud sweep.
  - `theta_wallet_send` — guarded TFUEL transfer from the node wallet. Refuses unless **Allow the agent to spend from this wallet** is on, the wallet is unlocked, and the amount is within the per-transfer ceiling. Never returns key material.

## Architecture

```
plugin.yaml                  Hermes plugin manifest (5 tools)
__init__.py                  register(): tool registration
schemas.py                   Tool schemas
tools.py                     Tool handlers (never return a private key)
dashboard/manifest.json      Plugin API manifest (hidden tab, plugin_api.py)
dashboard/plugin_api.py      REST backend at /api/plugins/theta-edge-node
desktop/plugin.js            Desktop page + sidebar nav row + ⌘K command + statusbar chip
theta_core/state.py          Settings and runtime record in plugin-data
theta_core/installer.py      Installer download/verify/run, exe discovery, startup registry, logs
theta_core/keystore.py       Keystore locate/decrypt, plugin backup, Hermes vault login storage
theta_core/chain.py          TFUEL balance and USD price (read-only)
theta_core/edge_rpc.py       Local Edge Node RPC (127.0.0.1:15888 / :17888)
theta_core/tx.py             Pure-Python secp256k1 (RFC 6979) + RLP + EIP-155 TFUEL transfer
theta_core/service.py        Uptime supervisor thread + TEC auto-sweep
tests/                       Python tests + Node desktop smoke test
```

The desktop half registers `ROUTES_AREA` (`/theta-edge-node`), `SIDEBAR_NAV_AREA` (label **Theta Edge Node**, codicon `server`), a ⌘K command and the statusbar chip. It no longer registers a left-hand `panes` contribution; on Hermes 1.0 the control plane is a full workspace page reached from the sidebar.

## How it reads and writes the node

- Local RPC: `http://127.0.0.1:15888/rpc` (`edgelauncher.GetPastJobs`) and `http://127.0.0.1:17888/rpc` (`edgecore.GetVersion`, `GetStatus`, `GetPeers`, `GetEdgeNodeSummary`). A launcher RPC timeout does not mark a running node offline; rewards show as unavailable.
- Node wallet keystore: `%APPDATA%\Theta Edge Node\ThetaEdgeNode\edgecore\mainnet\key\encrypted` (and the older `edgecore\key\encrypted`, `edgeencoder`, `edgerenderer`, `%APPDATA%\Theta Edge Node\edgecore\key\encrypted`, `%USERPROFILE%\.edgelauncher\edgecore\key\encrypted`), plus the plugin's own backup under `plugin-data\theta-edge-node\keystore`.
- TFUEL balance, price, nonce, gas price and broadcast: `https://eth-rpc-api.thetatoken.org/rpc` (chain 361: `eth_getBalance`, `eth_getTransactionCount`, `eth_gasPrice`, `eth_sendRawTransaction`), `https://api.coingecko.com/api/v3/simple/price?ids=theta-fuel&vs_currencies=usd`.

## Security and privacy

**Network calls**

| Destination | Purpose |
|---|---|
| `https://theta-mkt-api.thetatoken.org/v1/downloads/edge-node/windows` | Official installer download, user-initiated |
| `https://s3.us-east-2.amazonaws.com/assets.thetatoken.org/...` | Installer redirect target; host is allowlisted |
| `https://eth-rpc-api.thetatoken.org/rpc` | Public TFUEL balance/nonce/gas reads; signed transaction broadcast when a sweep or agent send runs |
| `https://api.coingecko.com/api/v3/simple/price` | Public TFUEL/USD price |
| `http://127.0.0.1:15888` / `:17888` | Local Edge Node RPC |

**Data that leaves the machine:** the public node wallet address in balance and price queries, and a signed TFUEL transaction when the user (or an enabled agent tool) sends value. No private key, no telemetry, no analytics, no LLM calls.

**Local state:** `%LOCALAPPDATA%\hermes\plugin-data\theta-edge-node\` holds `settings.json`, `runtime.json` (last service event, last sweep, last agent send), `install-progress.json`, `downloads\ThetaEdgeNodeSetup.exe`, `verify_signature.ps1`, `keystore\<address>.json` (plugin backup, user-only ACL) and `keystore\` is restricted to the current user. Wallet passwords live only in the Hermes credential vault (`vault.json.enc` + the local vault key), not in plugin data.

**Windows state:** `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\ThetaEdgeNode` only when **Start at Windows login** is on, pointing at the exact `Theta Edge Node.exe` path.

**Processes:** the plugin starts the downloaded installer after an explicit click, and starts `Theta Edge Node.exe` on Launch, on resume, on Recheck-confirmed install, or from the uptime supervisor when **Keep node running** is on. `Stop node` runs `taskkill /IM "Theta Edge Node.exe" /F`. No `shell=True`, no user-controlled command strings.

**Private key handling:** the recommended export path uses the Edge Node app's own keystore export; the plugin only verifies the exported file's address. The advanced path decrypts the node keystore in memory with the node password, is loopback-only, rate-limits failures, and returns the key only to the local page. The key is never logged and no tool returns it.

**Installer trust:** the download must end on an allowlisted HTTPS host. The S3 redirect is accepted only under the `/assets.thetatoken.org/` path prefix. The installer is pinned in source by version and SHA-256 (`5.2.26` → `6acac6a905cdf74cce703d4b1ada0da18569b32781105ba1557003d10655f4eb`) and must carry the exact `Theta Labs, Inc.` Authenticode subject and certificate thumbprint `D5A10D49B0D0CCC53CDA4F3883AD7E23DB107001`. A mismatch is refused and the downloaded file is deleted; a new Theta build requires a catalog SHA bump, so `/node/update` only installs a reviewed release. The installer is never bundled in this repository.

**Vault coupling:** the plugin reads and writes the local Hermes vault through `agent.vault_store.get_vault_store` (the same store behind `hermes vault`). `hermes plugins validate` lists this as a private-core warning, not a failure; the import is deliberate so the wallet password lands in Hermes's own encrypted login store.

## Legal / IP

- This plugin is **not affiliated with or endorsed by Theta Labs**.
- The Edge Node desktop app is distributed as a binary installer. This repository does **not** bundle, redistribute, repackage or reverse-engineer it. The installer is downloaded at runtime from Theta's official endpoint.
- No Theta icons, fonts or screenshots are shipped in this repository. The page uses a text wordmark and the brand gradient only.
- This repository's MIT license covers the plugin code only. It grants no rights to Theta's software or trademarks.

## Development

```bash
python -m venv %LOCALAPPDATA%\venvs\theta-edge-node
%LOCALAPPDATA%\venvs\theta-edge-node\Scripts\python.exe -m pip install -r requirements-dev.txt

%LOCALAPPDATA%\venvs\theta-edge-node\Scripts\python.exe -m unittest discover -s tests -v
node --check desktop/plugin.js
node tests/desktop_smoke.mjs

hermes plugins validate . --install-deps
hermes plugins doctor . --ci
```

## License

MIT. See `LICENSE`.
