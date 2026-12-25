# Gemini Desktop MCP Bridge

[简体中文](README.md) · [MIT](LICENSE)

Use local MCP tools from a signed-in Gemini desktop window on Windows. This unofficial **MCP client** uses Windows UI Automation, not a native Gemini plug-in or an API server. It does not require DSH, a browser extension or a Gemini API key.

## Try it

Use an unlocked Windows desktop with Windows PowerShell 5.1, Python 3.12 and Gemini installed under `%LOCALAPPDATA%\Google\Gemini`. Sign in, handle any first-run dialogs and leave the editor empty. Use only one bridge process at a time.

**Without Git:** Download the [main branch ZIP](https://github.com/3434449295/gemini-desktop-mcp-bridge/archive/refs/heads/main.zip). Extract to a fresh folder and double-click [setup.cmd](setup.cmd). It uses the Windows `py` launcher, creates or reuses a local Python 3.12 virtual environment, downloads dependencies and runs offline checks without messaging Gemini. When it says Ready, open a terminal in that folder and run the last line below.

**With Git:**

```powershell
git clone https://github.com/3434449295/gemini-desktop-mcp-bridge.git
cd gemini-desktop-mcp-bridge
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe bridge.py "Use the multiply tool to calculate 17 times 23."
```

The bundled [demo server](demo_server.py) only multiplies integers. Review the proposed arguments and type `yes` to execute. Review the result (391) and type `yes` again to share it with Gemini. Any other input cancels. A direct answer with no confirmation means **no tool ran**.

For a custom server, replace the executable and arguments below. Specify one `--allow` per trusted tool. Put `--server` last. Optional `--model` and `--effort` select an available desktop menu item and thinking level.

```powershell
.\.venv\Scripts\python.exe bridge.py "Use multiply for 6 times 7." --allow multiply --server .\.venv\Scripts\python.exe demo_server.py
```

## Verbatim mode + Gemini native MCP connector (recommended)

If your Gemini account has **Customize → Connectors → Create custom app (Connect to MCP server)**, you can eliminate prompt-injected tool protocols completely:

1. **Verbatim messaging (`--verbatim`)**: sends only your raw prompt to Gemini Desktop with no injected tool rules. Optionally pass `--auto-allow-connector NAME` (off by default) to auto-click `Allow` on Gemini's in-chat confirmation card for that exact trusted connector and return the real follow-up answer.
2. **Streamable HTTP MCP server ([mcp_http_server.py](mcp_http_server.py) + [mcp_local_tools.py](mcp_local_tools.py))**: uses `starlette` and `uvicorn` (already installed with `mcp`), supports MCP `2025-11-25` Streamable HTTP, a 256-bit secret path `/mcp-s/<secret>` (returning `404` on `/.well-known/oauth-*` so Gemini connects cleanly behind public HTTPS reverse proxies), and optional `--oauth` (OAuth 2.1 + PKCE S256 + DCR).

```powershell
# 1) Start the local read-only MCP server (add --enable-write / --enable-pwsh only if needed)
.\.venv\Scripts\python.exe mcp_http_server.py --root D:\workspace

# 2) Expose http://127.0.0.1:18089 behind a publicly trusted HTTPS proxy (e.g. Caddy + Let's Encrypt),
#    then link https://<host>/mcp-s/<secret> in Gemini Connectors (e.g. named "l")

# 3) Send verbatim prompts with zero tool injection
.\.venv\Scripts\python.exe bridge.py "@l list workspace files" --verbatim --new-session work --auto-allow-connector l
```

Read-only tools (`list_dir`, `glob_files`, `grep_text`, `read_file`) are enabled by default and block sensitive paths (`.ssh`, `.env`, `.*key*`, `.pem`, `mcp-oauth.json`). Keep `/mcp-s/<secret>` private.

## Resume a conversation (optional)

```powershell
.\.venv\Scripts\python.exe bridge.py "Use multiply for 17 times 23." --new-session demo
.\.venv\Scripts\python.exe bridge.py "Double that result." --session demo
```

Without either flag each run starts a new chat. Put the case-sensitive name before `--server`. Creation never overwrites a name; resume never creates a missing one. Stay signed in to the original account. The bridge checks the exact URL and turn count, using only a unique matching sidebar link if needed. Open the original chat manually if the check fails.

Files in `%LOCALAPPDATA%\GeminiDesktopMcpBridge\sessions` contain a name digest, URL, count and pending state, not the transcript. A first submission interrupted before its URL is known blocks reuse. Check Gemini history before doing anything else. Long replies report periodic progress only on verified activity. The bridge never automatically resends a disappeared turn.

## Design and limits

The bridge sends the question and allowed tool definitions to Gemini once per invocation. Later steps send only a new marker and the approved result. It checks a per-turn marker, tool name and argument schema before requesting approval. It returns approved text results to the same conversation. Duplicate calls are blocked. The CLI allows up to eight calls and limits each serialized result to 12,000 characters.

- Starting a server runs local code **before approval**. This is not a sandbox. Denying result sharing cannot undo a tool's effects.
- Keep secrets out of prompts, command history and schemas. Shared content may be retained in Gemini history. The worker records local diagnostic metadata and may check Gemini's local turn-completion log. Redact reports before sharing.
- UI labels target English and Chinese. App updates can break detection. A minimized window may briefly restore and widen to recover the model picker. If the app log says an answer is complete but a covered window has not repainted, the window is briefly raised and put back without taking keyboard focus. A page reload before sending is waited out until an empty chat is confirmed. Check for drafts or dialogs before retrying. There is no browser fallback. Respect applicable terms and account limits.

Run `.\.venv\Scripts\python.exe -m unittest -v` for real local stdio with scripted Gemini replies. The [PowerShell tests](README.md#离线测试) simulate desktop states. No model calls are needed.
