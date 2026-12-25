# Gemini Web & Desktop MCP Bridge

**Turn Gemini Web (default, via Edge/Chrome extension — faster and more stable) or Gemini Desktop on Windows (`--transport desktop` fallback) into a full local MCP agent with batched tool calls, multi-MCP aggregation, Markdown long-term memory, and automatic fresh-chat rollover.** No Gemini API key required. Supports both **Verbatim + Gemini Native MCP Connector Gateway (recommended)** and **local stdio step-by-step approval**.

[简体中文](README.md) · [MIT](LICENSE) · Edge/Chrome MV3 Extension · Windows PowerShell 5.1 · Python 3.12

> Unofficial bridge driving signed-in **Gemini Web** (`https://gemini.google.com/app`) by default via a local MV3 browser extension, with Windows UI Automation for **Gemini Desktop** kept as an opt-in fallback (not a Google project).
>
> **Why Web mode is now the default (Desktop 4-hour stall note):**
> Gemini Desktop on Windows (e.g. `v1.29.3`) hardcodes a **4-hour stale-reload** (`Hs = 14400 * 1e3`): once 4 hours have passed since the last load, the next window `focus` event silently calls `webContents.reloadIgnoringCache()` with no loading screen, which leaves a solid black window for up to several minutes (especially over proxies). **Web mode (`--transport web`, default)** uses normal browser caching without the 4-hour black-screen stall while keeping full support for `@<connector>` native MCP, auto-allow banners, and chat rollover. Pass `--transport desktop` whenever you want the desktop app fallback.

## Feature Overview

| Feature | What it does | Entry / Flags |
|---|---|---|
| **Web default + Desktop fallback** | Drives `gemini.google.com` via Edge/Chrome MV3 extension by default (avoids Desktop's 4-hour uncached reload stall); Windows Desktop UIA kept as fallback | `--transport web` (default), `--transport desktop`, `--init-ext` |
| **Verbatim messaging** | Sends your raw prompt directly with zero injected tool protocol or JSON wrapper | `bridge.py --verbatim` |
| **Native Streamable HTTP MCP gateway** | Supports MCP `2025-11-25`, 256-bit secret path `/mcp-s/<secret>` (`404` on `/.well-known/oauth-*` for reverse proxies), plus optional OAuth 2.1 + PKCE S256 + DCR | [mcp_http_server.py](mcp_http_server.py) |
| **Local workspace & shell tools** | Read-only by default (`list_dir`, `glob_files`, `grep_text`, `read_file`) with sensitive path denylist (`.ssh`, `.env`, `.*key*`, `.pem`, `mcp-oauth.json`); opt-in write/edit/PowerShell | `--root`, `--enable-write`, `--enable-pwsh` |
| **`batch_calls` (5–10× call budget)** | Bundles up to **20 sequential tool calls in ONE MCP invocation** across local & proxied tools (preserving text + `image` blocks) to stretch Google's per-chat tool limit | Built-in `batch_calls` |
| **Multi-server stdio MCP proxy** | Aggregates Playwright, Windows UI, Codex, or any local stdio MCP behind a single Gemini connector | [mcp_proxy.py](mcp_proxy.py), `--upstreams`, [mcp-config.example.json](mcp-config.example.json) |
| **Custom `@<connector>` naming** | Use any connector name (`@l`, `@mypc`, `@dev`, etc.) across prompts, auto-allow, and rollover | `--connector NAME`, `--auto-allow-connector NAME` |
| **Auto-allow banner (up to 600 hops)** | Opt-in auto-click on 2-button (`Decline / Allow`) and 3-button (`Don't allow / Allow once / Always allow`, preferring `Always allow`) cards only for your named connector | `--auto-allow-connector NAME` (off by default) |
| **Auto/manual chat rollover + anti-amnesia** | On per-chat tool quota exhaustion (or `/newchat`), opens a fresh chat carrying the original goal, cumulative `rolling_summary` (survives multiple rollovers), recent history, and `@<connector>`, with pre-submit rollback on UI errors | `--auto-rollover`, `--rollover-budget` |
| **Markdown long-term memory loop** | Combines Gemini **Saved Info** with `--memory-file` / `--memory-write-file` so fresh chats read rules/memory `.md` on first call and append durable lessons/decisions back | `--memory-file`, `--memory-write-file` |
| **Unified JSON config, helper script & `/healthz`** | Configure roots, memory files, and upstreams in one JSON file with a ready-to-use launcher and health check | [mcp-config.example.json](mcp-config.example.json), [start_mcp.ps1](start_mcp.ps1), `/healthz` |
| **Reliable background automation (Web + Desktop)** | Web extension reuses a **single Edge/Chrome window** and switches chats in-tab (never spawns extra browser windows; supports `close_slot` cleanup for concurrent tabs), prevents early truncation during long thinking/MCP calls, and auto-allows banners; Desktop fallback supports covered/minimized windows (note: Desktop forces an uncached reload every ~4h on focus) | [extension/](extension/), [gemini_web.py](gemini_web.py), [gemini_desktop.ps1](gemini_desktop.ps1) |
| **Local stdio manual-approval mode** | Run trusted local stdio MCP servers with terminal confirmation (`yes`) before each call and before sending results back | `bridge.py --allow TOOL --server CMD` |

## Try it

**Without Git:** Download the [main branch ZIP](https://github.com/3434449295/gemini-desktop-mcp-bridge/archive/refs/heads/main.zip). Extract to a fresh folder and double-click [setup.cmd](setup.cmd). It uses the Windows `py` launcher, creates or reuses a local Python 3.12 virtual environment, downloads dependencies and runs offline checks without messaging Gemini.

**With Git:**

```powershell
git clone https://github.com/3434449295/gemini-desktop-mcp-bridge.git
cd gemini-desktop-mcp-bridge
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**One-time browser extension setup (default Web mode):**
1. Generate a local random pairing token and `extension/config.js` (binds `127.0.0.1:18766` by default; gitignored):
   ```powershell
   .\.venv\Scripts\python.exe bridge.py --init-ext
   ```
2. Open `edge://extensions` or `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, and select the `extension` folder.
3. Sign into `https://gemini.google.com/app` in that browser and keep it open, then run:
   ```powershell
   .\.venv\Scripts\python.exe bridge.py "Use the multiply tool to calculate 17 times 23."
   ```

> **Desktop fallback (`--transport desktop`):** Install and sign into Gemini Desktop under `%LOCALAPPDATA%\Google\Gemini` on Windows and pass `--transport desktop` (or set `GEMINI_BRIDGE_TRANSPORT=desktop`). Note that Gemini Desktop forces an uncached `reloadIgnoringCache()` every ~4 hours on focus (causing a 1–3 minute black-screen stall), so default `--transport web` is recommended for daily use.

The bundled [demo server](demo_server.py) only multiplies integers. Review the proposed arguments and type `yes` to execute. Review the result (391) and type `yes` again to share it with Gemini. Any other input cancels. A direct answer with no confirmation means **no tool ran**.

For a custom server, replace the executable and arguments below. Specify one `--allow` per trusted tool. Put `--server` last. Optional `--model` and `--effort` select an available desktop menu item and thinking level.

```powershell
.\.venv\Scripts\python.exe bridge.py "Use multiply for 6 times 7." --allow multiply --server .\.venv\Scripts\python.exe demo_server.py
```

## Verbatim mode + Gemini native MCP connector (recommended)

If your Gemini account has **Customize → Connectors → Create custom app (Connect to MCP server)**, you can eliminate prompt-injected tool protocols completely:

1. **Verbatim messaging (`--verbatim`)**: sends only your raw prompt to Gemini Desktop with no injected tool rules. Supports any custom connector name via `--connector NAME` (no hardcoded `@l`) and optional `--auto-allow-connector NAME` (off by default) to auto-click both 2-button (`Decline / Allow`) and 3-button (`Don't allow / Allow once / Always allow`) cards for that exact trusted connector (up to 600 hops per turn).
2. **Streamable HTTP MCP gateway ([mcp_http_server.py](mcp_http_server.py) + [mcp_local_tools.py](mcp_local_tools.py) + [mcp_proxy.py](mcp_proxy.py))**:
   - **`batch_calls` (5–10× effective tool-call budget)**: executes up to **20 sequential calls in ONE MCP invocation** across both local tools and proxied stdio MCP servers (preserving text and `image` blocks) to work around Google's per-conversation MCP call limit.
   - **Multi-server stdio MCP aggregation**: mount Playwright, Windows UI, Codex, or any local stdio MCP server behind the same connector via `--upstreams` or [mcp-config.example.json](mcp-config.example.json).
   - **Markdown long-term memory loop**: configure `--memory-file` and `--memory-write-file` together with Gemini's **Saved Info** so Gemini automatically reads your `AGENTS.md` / `memories.md` on the first call and appends durable lessons/decisions back.
   - **Auto/manual fresh-chat rollover with anti-amnesia rolling summary (`--auto-rollover`)**: when Gemini reaches its per-conversation tool-call limit (or you send `/newchat`), the bridge opens a fresh chat carrying the original goal, cumulative `rolling_summary` (survives multiple consecutive rollovers without losing early decisions), recent history, and `@<connector>`, with automatic pre-submit rollback on UI errors.
   - **Secret-path auth + `/healthz` + helper script**: uses a 256-bit secret path `/mcp-s/<secret>` (returning `404` on `/.well-known/oauth-*`), optional `--oauth` (OAuth 2.1 + PKCE S256 + DCR), `/healthz` diagnostics, and [start_mcp.ps1](start_mcp.ps1).

### Step-by-step setup

1. **Start the local MCP gateway** (read-only by default; add `--enable-write` / `--enable-pwsh` only if needed):
   ```powershell
   .\.venv\Scripts\python.exe mcp_http_server.py --root D:\workspace `
     --memory-file D:\workspace\AGENTS.md --memory-file D:\workspace\memories.md
   # Or use a unified JSON config (copy mcp-config.example.json -> mcp-config.json):
   # .\start_mcp.ps1 -Config .\mcp-config.json -PublicBaseUrl https://mcp.example.com
   ```
   Copy the printed private route `/mcp-s/<secret>` and verify `http://127.0.0.1:18089/healthz`.
2. **Expose `http://127.0.0.1:18089` behind a publicly trusted HTTPS certificate** (self-signed certs are rejected by Google):
   - **Quick test (Cloudflare Tunnel)**: `cloudflared tunnel --url http://127.0.0.1:18089` → use `https://<assigned>.trycloudflare.com/mcp-s/<secret>`.
   - **Fixed URL (VPS + Caddy)**: forward local `18089` via SSH `-R` or `frp` and add `mcp.example.com { reverse_proxy 127.0.0.1:18089 }` to your `Caddyfile` → use `https://mcp.example.com/mcp-s/<secret>`.
3. **Link in Gemini (custom `@<name>`)**: open **Customize → Connectors → Create custom app**, paste `https://<host>/mcp-s/<secret>`, leave **Client ID / Client Secret blank**, click **Continue**, accept the risk dialog, click **Connect**, give it any short name you like (e.g. `l`, `mypc`, `dev` → `@l`, `@mypc`, `@dev`), and save. Open the saved connector card and switch action permissions from **Always ask** to **Allow**.
4. **Add Gemini Saved Info so Gemini automatically reads & updates your Markdown memory** (without this, fresh chats will not read your `.md` files automatically):
   Open **Settings → Instructions for Gemini (Saved Info)** and add (replacing `@mypc` and paths with your own):
   ```text
   Whenever I mention @mypc:
   1. On the first tool call of a new conversation, use @mypc batch_calls to read my workspace rules and memory Markdown files in ONE call (e.g. D:\workspace\AGENTS.md and D:\workspace\memories.md) before acting.
   2. To conserve per-conversation tool-call quota, always bundle multiple reads, searches, edits, or commands into ONE batch_calls invocation (up to 20 steps) or ONE run_pwsh script instead of calling tools one by one.
   3. When I state a durable preference, finalize a decision, or you discover a reusable lesson, append a concise dated note back to D:\workspace\memories.md using edit_file (never store secrets or ephemeral chatter).
   ```
5. **Run with custom `@connector`, `batch_calls`, and automatic fresh-chat rollover**:
   ```powershell
   .\.venv\Scripts\python.exe bridge.py "@mypc list workspace files" `
     --verbatim --new-session work --connector mypc --auto-allow-connector mypc --auto-rollover
   # Subsequent turns (or manual rollover with "/newchat ..."):
   .\.venv\Scripts\python.exe bridge.py "continue and record key findings" `
     --verbatim --session work --connector mypc --auto-allow-connector mypc --auto-rollover
   ```

**Troubleshooting**: if Gemini says *"This MCP server is not supported"*, check that (a) your TLS certificate is issued by a public CA with a full chain, (b) `/.well-known/oauth-*` returns `404` (omit `--oauth` in secret-path mode), and (c) the HTTPS URL is reachable from Google Cloud. After enabling `--enable-write`, `--enable-pwsh`, or new `--upstreams`, open the connector card in Gemini to re-sync tools and set permissions to **Allow**. Keeping Gemini Desktop open **behind other windows** (covered, not minimized) gives the fastest and most reliable background automation.

Read-only tools (`batch_calls`, `list_dir`, `glob_files`, `grep_text`, `read_file`) are enabled by default and block sensitive paths (`.ssh`, `.env`, `.*key*`, `.pem`, `mcp-oauth.json`). Keep `/mcp-s/<secret>` private.

## Resume a conversation (optional)

```powershell
.\.venv\Scripts\python.exe bridge.py "Use multiply for 17 times 23." --new-session demo
.\.venv\Scripts\python.exe bridge.py "Double that result." --session demo
```

Without either flag each run starts a new chat. Put the case-sensitive name before `--server`. Creation never overwrites a name; resume never creates a missing one. Stay signed in to the original account. The bridge checks the exact URL and turn count, using only a unique matching sidebar link if needed. Open the original chat manually if the check fails.

Files in `%LOCALAPPDATA%\GeminiDesktopMcpBridge\sessions` store a name digest, URL, turn count, pending state, and (when using `--verbatim` sessions / `--auto-rollover`) truncated recent history plus cumulative `rolling_summary` for anti-amnesia chat rollovers. A first submission interrupted before its URL is known blocks reuse. Check Gemini history before doing anything else. Long replies report periodic progress only on verified activity. The bridge never automatically resends a disappeared turn.

## Design and limits

The bridge sends the question and allowed tool definitions to Gemini once per invocation. Later steps send only a new marker and the approved result. It checks a per-turn marker, tool name and argument schema before requesting approval. It returns approved text results to the same conversation. Duplicate calls are blocked. The CLI allows up to eight calls and limits each serialized result to 12,000 characters.

- Starting a server runs local code **before approval**. This is not a sandbox. Denying result sharing cannot undo a tool's effects.
- Keep secrets out of prompts, command history and schemas. Shared content may be retained in Gemini history. The worker records local diagnostic metadata and may check Gemini's local turn-completion log. Redact reports before sharing.
- Web mode requires Edge/Chrome to stay open with the unpacked `extension/` loaded. Desktop fallback (`--transport desktop`) uses Windows UI Automation (targeting English and Chinese labels); note that Gemini Desktop triggers an uncached reload every ~4 hours on focus (temporary black window stall), and lock screens or app updates can interrupt desktop UI automation. Respect applicable terms and account limits.

Run `.\.venv\Scripts\python.exe -m unittest -v` for real local stdio with scripted Gemini replies. The [PowerShell tests](README.md#离线测试) simulate desktop states. No model calls are needed.
