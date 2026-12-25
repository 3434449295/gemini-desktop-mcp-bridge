# Gemini Web & Desktop MCP Bridge

**把 Gemini 网页版（默认，经 Edge/Chrome 扩展，更稳更快）或 Windows 桌面版（`--transport desktop` 备用）升级为可调用全套本地 MCP 工具、自带长期记忆与自动换窗续命的本地代理桥。** 无需 Gemini API Key，支持 **纯原话转述 + Gemini 原生 MCP 连接器网关（推荐）** 与 **本地 stdio 逐步审批** 两种工作模式。

[English](README.en.md) · [MIT](LICENSE) · Edge/Chrome MV3 Extension · Windows PowerShell 5.1 · Python 3.12

> 本项目默认通过本机浏览器扩展驱动已登录的 **Gemini 网页版**（`https://gemini.google.com/app`），同时保留 Windows UI Automation 驱动 **Gemini 桌面版**作为备用（非 Google 官方项目）。
>
> **为什么默认改用网页版（桌面版已知坑备注）？**
> 实测 Windows Gemini 桌面版（如 `v1.29.3`）内部硬编码了 **4 小时自动过期重载机制**（`Hs = 14400 * 1e3`）：只要距离上次加载满 4 小时，下一次窗口重新获得焦点时就会在**无任何加载提示**的情况下强制执行无缓存硬刷新（`reloadIgnoringCache()`），走代理时可能直接**卡黑屏长达数分钟**。网页版走浏览器正常缓存，不会触发该 4 小时无缓存黑屏，且同样完整支持 `@<连接器>` 原生 MCP、确认横幅自动放行与自动换窗续命；如确实需要走桌面客户端，传 `--transport desktop` 即可切回。

## 核心功能一览

| 功能模块 | 说明 | 对应入口 / 参数 |
|---|---|---|
| **默认网页版 + 桌面版备用** | 默认经 Edge/Chrome MV3 扩展驱动 `gemini.google.com`（复用浏览器缓存、规避桌面版 4 小时强制清缓存黑屏）；保留 Windows 桌面版 UIA 驱动作备用 | `--transport web`（默认）、`--transport desktop`、`--init-ext` |
| **纯原话转述** | 不再往输入框塞长段工具协议或 JSON 包装，只发送你的原文，彻底消除草稿冲突和工具协议误触发 | `bridge.py --verbatim` |
| **原生 Streamable HTTP MCP 网关** | 支持 MCP `2025-11-25`、256 位随机密钥路径 `/mcp-s/<secret>`（默认对 `/.well-known/oauth-*` 返回 `404` 规避反代报错），亦支持可选 OAuth 2.1 + PKCE S256 + DCR | [mcp_http_server.py](mcp_http_server.py) |
| **本地文件与命令工具** | 默认仅开放只读工具（`list_dir` / `glob_files` / `grep_text` / `read_file`），并硬屏蔽 `.ssh`、`.env`、`.*key*`、`.pem`、`mcp-oauth.json`；按需显式开启写/改与 PowerShell | `--root`、`--enable-write`、`--enable-pwsh` |
| **`batch_calls` 打包放大额度（5–10×）** | 1 次 MCP 调用顺序打包最多 **20 步**操作（可混排本地工具与上游代理工具，原样保留文本与截图 `image` 块），大幅突破 Google 对单条对话的 MCP 调用次数上限 | 内置首位工具 `batch_calls` |
| **多路本地 stdio MCP 聚合** | 将 Playwright、Windows UI 操控、Codex 等任意本地 stdio MCP 服务聚合挂载到同一个 Gemini 连接器下，统一带前缀暴露 | [mcp_proxy.py](mcp_proxy.py)、`--upstreams` 或 [mcp-config.example.json](mcp-config.example.json) |
| **自定义 `@<连接器名>`** | 连接器名称完全自由（如 `@l`、`@mypc`、`@dev`），不写死固定名称，换新对话与横幅放行统一联动 | `--connector <名>`、`--auto-allow-connector <名>` |
| **确认横幅自动放行（最高 600 次）** | 仅对指定的受信任连接器自动点击 2 键（`拒絕 / 允許`）与 3 键（`不允許 / 允許一次 / 一律允許`，优先 `一律允許`）确认卡片，续跟并回传最终真实回答 | `--auto-allow-connector <名>`（默认关闭） |
| **自动 / 手动换新对话续命 + 防失忆** | 单条对话工具调用额度耗尽（或发送 `/newchat`、`换新对话：...`）时，自动携带「原始目标 + 累计进展 `rolling_summary` + 最近历史摘要 + `@<连接器名>`」开新对话续跑；连续换多次也不丢早期决策，发送前失败自动回滚不丢原会话 | `--auto-rollover`、`--rollover-budget` |
| **Markdown 长期记忆读写闭环** | 配合 Gemini「給 Gemini 的說明」与服务端 `--memory-file` / `--memory-write-file`，新对话自动读取规则/记忆 `.md`，并在获得新决策、偏好或踩坑结论时自动追加写回记忆 `.md` | `--memory-file`、`--memory-write-file` |
| **一键启动、配置化与健康检查** | 支持单个 JSON 文件统一管理目录、记忆文件与上游 MCP，提供 `/healthz` 自检接口与 PowerShell 一键启动脚本 | [mcp-config.example.json](mcp-config.example.json)、[start_mcp.ps1](start_mcp.ps1)、`/healthz` |
| **后台稳健交互（网页版 + 桌面版）** | 网页版全程复用**同一个 Edge/Chrome 窗口**内的 Gemini 标签页切换对话（绝不乱弹新浏览器窗口，支持扩展 `close_slot` 并发按需开页与空闲回收），修复长思考中途截断与占位短文误判并支持确认横幅自动放行；桌面版备用模式支持覆盖/最小化与非 `/app` 恢复（注意桌面版每 4 小时切焦会触发官方无缓存重载黑屏） | [extension/](extension/)、[gemini_web.py](gemini_web.py)、[gemini_desktop.ps1](gemini_desktop.ps1) |
| **本地 stdio 人工逐步审批模式** | 不使用公网连接器时，也可直接连接本机 stdio MCP，由终端逐次展示参数与结果、输入 `yes` 后才执行与回传 | `bridge.py --allow <工具> --server <命令>` |

## 快速开始（默认网页版 / 备用桌面版）

**安装依赖（任选其一）：**
- **不想用 Git**：[下载 main 分支 ZIP](https://github.com/3434449295/gemini-desktop-mcp-bridge/archive/refs/heads/main.zip)，解压后双击 [setup.cmd](setup.cmd)（需要 Python 3.12 与 Windows `py` 启动器，自动创建 `.venv` 并跑离线自测，不会向 Gemini 发消息）。
- **使用 Git**：
  ```powershell
  git clone https://github.com/3434449295/gemini-desktop-mcp-bridge.git
  cd gemini-desktop-mcp-bridge
  py -3.12 -m venv .venv
  .\.venv\Scripts\python.exe -m pip install -r requirements.txt
  ```

**初始化并加载浏览器扩展（默认网页版，一次性操作）：**
1. 生成本机随机配对 Token 与 `extension/config.js`（默认监听 `127.0.0.1:18766`，已加入 `.gitignore` 不入库）：
   ```powershell
   .\.venv\Scripts\python.exe bridge.py --init-ext
   ```
2. 打开 Edge（`edge://extensions`）或 Chrome（`chrome://extensions`），开启**开发人员模式** → 点击**加载解压缩的扩展** → 选择本仓库的 `extension` 目录。
3. 在该浏览器中登录 `https://gemini.google.com/app` 并保持浏览器打开即可。

> **备用桌面版模式（`--transport desktop`）**：若不方便装扩展，可在 Windows 安装登录 Gemini 桌面版（`%LOCALAPPDATA%\Google\Gemini`），在命令行加上 `--transport desktop`（或设环境变量 `GEMINI_BRIDGE_TRANSPORT=desktop`）。注意：Gemini 桌面版每隔 **4 小时**切回焦点时会触发官方强制 `reloadIgnoringCache()` 无提示黑屏（可能卡 1–3 分钟），日常仍优先建议默认网页版。

- 想用**原生 MCP + 纯原话 + 长期记忆 + 自动换新对话**：直接看下一节「[原话转述 + Gemini 原生自定义 MCP 连接器（推荐）](#原话转述--gemini-原生自定义-mcp-连接器推荐)」。
- 想零配置先体验**本地 stdio 人工审批模式**，运行随仓库附带的 [乘法服务](demo_server.py)：
  ```powershell
  .\.venv\Scripts\python.exe bridge.py "请务必调用 multiply 工具计算 17 乘以 23，再告诉我结果。"
  ```
  若 Gemini 提出调用，先检查工具名和两个参数再输入 `yes`；看到工具结果 `391` 后再输入一次 `yes` 发回原对话（其他输入会取消；直接出答案说明模型未调工具）。

## 跨进程续聊（可选）

```powershell
.\.venv\Scripts\python.exe bridge.py "请用 multiply 算 17 乘以 23。" --new-session demo
.\.venv\Scripts\python.exe bridge.py "把上次的结果再乘以 2。" --session demo
```

不加选项时仍然每次新建。创建和续聊分开：`--new-session` 不覆盖已有名称，`--session` 不会因为拼错名字而新建。名称区分大小写，放在 `--server` 前。续聊前确认 Gemini 登录的是原账号。桥接器只核对保存的完整地址和问答数；如当前页面不同，只尝试唯一匹配该地址的侧栏链接，不按标题猜测。核对失败请手动打开原对话再试。

`%LOCALAPPDATA%\GeminiDesktopMcpBridge\sessions` 下保存会话名称摘要、绑定 URL、轮次与待确认状态；启用 `--verbatim` 续聊与 `--auto-rollover` 时，还会保存截断后的精简对话历史与累计进展 `rolling_summary`（用于换新对话防失忆）。首次发送中断且地址未知时该名称会被锁定，请先检查 Gemini 历史，不要重复提交。长回复期间只有确认界面仍在处理时才定期报告进度；回复消失不会自动重发。

## 原话转述 + Gemini 原生自定义 MCP 连接器（推荐）

如果你的账号已开放 Gemini「自訂 → 連接器 → 建立自訂應用程式（連線至 MCP 伺服器）」，可以彻底去掉提示词工具注入，改为两条线解耦：

1. **发消息只原话转述**：给 `bridge.py` 加上 `--verbatim`，不再往输入框塞入工具协议或 JSON 包装，只发送你的原文；支持自定义连接器名（`--connector <名>`，不绑死 `@l`），并可显式加 `--auto-allow-connector <名>` 自动放行该受信任连接器的 2 键（`拒絕 / 允許`）与 3 键（`不允許 / 允許一次 / 一律允許`）确认卡片，单轮最多连跳 **600 次**。
2. **全能 Streamable HTTP MCP 网关**：仓库附带 [mcp_http_server.py](mcp_http_server.py)、[mcp_local_tools.py](mcp_local_tools.py) 与 [mcp_proxy.py](mcp_proxy.py)（基于 `starlette`/`uvicorn`，无需额外依赖），内置：
   - **`batch_calls` 打包调用（放大单对话额度 5–10 倍）**：1 次 MCP 调用顺序打包最多 **20 步**操作（可混排本地读写/命令与上游代理工具，原样保留文本和截图 `image` 块），大幅突破 Google 对单条对话的 MCP 调用总次数限制；
   - **多路本地 stdio MCP 聚合**：通过 `--upstreams` 或统一配置文件 [mcp-config.example.json](mcp-config.example.json) 把 Playwright、Windows UI、Codex 等任意本地 stdio MCP 一键汇入同一个连接器；
   - **Markdown 长期记忆读写闭环**：通过 `--memory-file` / `--memory-write-file` 配合 Gemini「給 Gemini 的說明」，首次调用自动读取规则/记忆 `.md`，并在获得新决策/踩坑/偏好时写回记忆 `.md`；
   - **自动/手动换新对话续命 + 滚动摘要防失忆**：`bridge.py --auto-rollover` 在单条对话工具次数耗尽（或发送 `/newchat`、`换新对话：...`）时，自动携带「原始目标 + 累计进展（连续多次换窗不失忆）+ 最近历史摘要 + `@<连接器名>`」切到新对话续跑，发送前失败自动回滚不丢原会话；
   - **256 位随机密钥路径 + 健康检查**：默认 `/mcp-s/<secret>` 并对 `/.well-known/oauth-*` 返回 `404`（规避纯 IP/自建反代触发 Google OAuth 失败），提供 `/healthz` 自检接口、可选 `--oauth`（OAuth 2.1 + PKCE S256 + DCR）和一键启动脚本 [start_mcp.ps1](start_mcp.ps1)。

### 详细接入步骤

**第 1 步：启动本机 MCP 网关**

方式 1（命令行快速启动）：

```powershell
# 默认仅开放只读工具（batch_calls / list_dir / glob_files / grep_text / read_file），可重复传多个 --root
.\.venv\Scripts\python.exe mcp_http_server.py --root D:\workspace `
  --memory-file D:\workspace\AGENTS.md `
  --memory-file D:\workspace\memories.md

# 如需写/改文件、写回记忆 md 或运行 PowerShell，按需显式追加（请谨慎评估风险）：
# .\.venv\Scripts\python.exe mcp_http_server.py --root D:\workspace `
#   --enable-write --enable-pwsh `
#   --memory-file D:\workspace\AGENTS.md --memory-file D:\workspace\memories.md `
#   --memory-write-file D:\workspace\memories.md
```

方式 2（统一配置文件 + 一键脚本，推荐多目录/聚合多路 stdio MCP 时使用）：

复制 [mcp-config.example.json](mcp-config.example.json) 为 `mcp-config.json`，按需填好 `roots`、`memory_files`、`memory_write_file` 和 `upstreams`（如 Playwright、其他本地 stdio MCP，将 `"disabled": false` 启用），然后运行：

```powershell
.\start_mcp.ps1 -Config .\mcp-config.json -PublicBaseUrl https://mcp.example.com
```

启动后终端会打印专属随机路径与健康检查地址（**绝不泄露 `/mcp-s/<secret>`**）：
- `Secret-path MCP route: /mcp-s/<你的随机密钥>`
- `Health endpoint: http://127.0.0.1:18089/healthz`

**第 2 步：把 `http://127.0.0.1:18089` 暴露成公网受信任 HTTPS**

Google 云端会直接访问该地址，必须使用**公开受信任 CA 签发的完整 HTTPS 证书**（不能用自签证书）：

- **方式 A（零服务器快速体验：Cloudflare Tunnel）**
  ```powershell
  cloudflared tunnel --url http://127.0.0.1:18089
  ```
  记下分配的 `https://<随机子域>.trycloudflare.com`，拼上第 1 步的路径即得到完整地址：
  `https://<随机子域>.trycloudflare.com/mcp-s/<你的随机密钥>`（重启 `cloudflared` 后临时域名会变；固定域名可用 Cloudflare Named Tunnel）。
- **方式 B（自有 VPS + Caddy 固定地址）**
  用 SSH 反向隧道（`ssh -NT -R 127.0.0.1:18089:127.0.0.1:18089 user@vps`）或 `frp` 将本机 `18089` 映到 VPS，在 VPS 的 `Caddyfile` 配一段反向代理（Caddy 会自动申请 Let's Encrypt 证书）：
  ```caddyfile
  mcp.example.com {
      reverse_proxy 127.0.0.1:18089
  }
  ```
  完整地址为 `https://mcp.example.com/mcp-s/<你的随机密钥>`。

**第 3 步：在 Gemini 桌面版 / 网页版绑定连接器（支持自定义 `@<名称>`）**

1. 打开左侧 **自訂 → 連接器**（`https://gemini.google.com/customize/connectors`），点击 **建立自訂應用程式**。
2. **MCP 伺服器網址** 填入第 2 步拼好的 `https://.../mcp-s/<你的随机密钥>`；**「其他設定」里的用戶端 ID 和用戶端密鑰全部留空**。
3. 点击 **繼續** → 勾选「我瞭解並接受連結這個自訂應用程式的安全性和隱私權風險」→ 点击 **連結**。
4. 等待同步完成后，在「儲存自訂應用程式」页把 **應用程式名稱** 改成你喜欢的简短名字（不限 `l`，例如 `l`、`mypc`、`dev`，对应識別碼 `@l`、`@mypc`、`@dev`）→ 点击 **連結** 保存。
5. 点开刚建好的连接器卡片，在 **可執行的動作** 下把 **唯讀**（以及已开启的 **寫入/刪除**）从「一律詢問」改为 **允許**。

**第 4 步（关键）：给 Gemini 写入长期记忆规则，实现自动读取 + 写回 `.md`**

如果不配置这一条，Gemini 在新对话里**不会自动读取你的项目规则和记忆 `.md`**，也就没有跨对话长期记忆。

打开 Gemini 左侧 **設定 → 給 Gemini 的說明（Saved Info / 长期记忆）**，新增下面这条规则（把 `@mypc` 替换成你在第 3 步起的实际连接器名，把路径替换成你自己的 `.md` 路径）：

```text
当我使用 @mypc 时：
1. 在新对话首次调用工具前，优先用 @mypc 的 batch_calls 一次性读取我的工作区规则与长期记忆 Markdown（如 D:\workspace\AGENTS.md、D:\workspace\memories.md），再开始执行任务。
2. 为节省单对话工具调用次数，凡是需要多次读取、搜索、修改或命令执行的步骤，优先合并成一次 batch_calls（最多 20 步）或一次 run_pwsh 脚本完成，不要零碎单步调用。
3. 当我明确纠正你的做法、敲定长期架构决策、说明个人偏好，或你排查出可复用的踩坑经验时，顺手用 edit_file 追加一条简短带日期的记录写回 D:\workspace\memories.md（绝不写入密钥、Token 或一次性闲聊）。
```

**第 5 步：原话发消息、打包提效与自动换新对话续命**

```powershell
# 新建会话并绑定自定义连接器名（例如 mypc，不限 @l）
.\.venv\Scripts\python.exe bridge.py "@mypc 列出工作区目录并检查最近改动" `
  --verbatim --new-session work --connector mypc --auto-allow-connector mypc --auto-rollover

# 续聊同一会话：若本条对话 MCP 工具调用次数用完，自动带「原始目标 + 累计进展 + 最近摘要 + @mypc」开新对话续跑
.\.venv\Scripts\python.exe bridge.py "继续排查并把结论写回记忆" `
  --verbatim --session work --connector mypc --auto-allow-connector mypc --auto-rollover

# 也可以随时手动触发换新对话（保留累计进展防失忆）
.\.venv\Scripts\python.exe bridge.py "/newchat 接着做第二步重构" `
  --verbatim --session work --connector mypc --auto-allow-connector mypc --auto-rollover
```

> **为什么需要 `batch_calls` + `--auto-rollover` 双保险？**
> Google 服务端对**单条 Gemini 对话**的 MCP 工具调用总次数设有硬上限（与账号总配额无关）。先用 `batch_calls` 把 5–20 步合并为 1 次调用把单对话产能放大 5–10 倍；真碰到超长任务把单对话次数耗尽时，`--auto-rollover` 会自动新开对话重置额度，并把**累计进展（`rolling_summary`）**持久化在本地 session JSON 中，哪怕连续换 3–4 次新对话也不会丢掉最早的决策与目标。

### 常见连接排查

- **提示「目前不支援這個 MCP 伺服器」**：常见原因有三条——① 证书为自签或缺少中间证书链；② `/.well-known/oauth-*` 返回了 `302` 跳转或对外公告了纯 IP/非 443 端口的 OAuth 端点（请确认不要加 `--oauth`，且反代未拦截 `/.well-known/*`）；③ 公网 HTTPS 入口无法从海外（Google Cloud）访问。先访问 `http://127.0.0.1:18089/healthz` 确认本地服务正常。
- **在对话里仍弹出确认卡片（2 键「拒絕 / 允許」或 3 键「不允許 / 允許一次 / 一律允許」）**：Gemini 对第三方自定义 MCP 在部分会话仍会弹确认。加上 `--auto-allow-connector <你的连接器名>` 可仅对该名称自动点 `一律允許 / 允許` 并续读真实回答（上限 600 次）。
- **新增了 `--enable-write` / `--enable-pwsh` 或挂载了新的 `--upstreams` 但 Gemini 看不到**：打开 Gemini 連接器卡片刷新同步一次，并把新出现的动作设为 **允許**。
- **窗口覆盖与最小化**：推荐让 Gemini 窗口保持打开并被其他窗口**遮挡在后台**（最快最稳，不抢焦点）；最小化到任务栏也可用，但 Chromium 会被系统节流，响应与横幅弹出通常会慢几秒。

> **安全边界**：`mcp_http_server.py` 默认仅暴露只读工具且硬屏蔽 `.ssh`、`.env`、`.*key*`、`.pem`、`mcp-oauth.json` 等敏感文件；`--enable-write`、`--enable-pwsh` 与 `--upstreams` 会让持有密钥路径的云端请求操作本机，请务必仅在受信任 HTTPS 后按需开启，绝不公开 `/mcp-s/<secret>` 地址。

### 常用命令行参数速查

**`bridge.py`（发消息与会话控制）**
- `--transport web|desktop`：传输后端，默认 `web`（Edge/Chrome 扩展驱动网页版，推荐）；`desktop` 为 Windows 桌面版备用（注意桌面版每 4 小时切焦会触发一次官方强制无缓存重载黑屏）。也可用环境变量 `GEMINI_BRIDGE_TRANSPORT` 指定。
- `--init-ext`：生成本地配对 Token 与 `extension/config.js` 并打印浏览器加载步骤。
- `--ext-port <端口>` / `--ext-connect-timeout <秒>`：网页版扩展桥接端口（默认 `18766`）与等待连接超时（默认 `15` 秒）。
- `--verbatim`：纯原话转述，不注入任何工具协议。
- `--connector <名>`：自定义 Gemini 原生连接器名（如 `mypc` / `@mypc`），用于换新对话自动补前缀。
- `--auto-allow-connector <名>`：仅对该连接器自动点 2 键/3 键确认横幅（上限 600 次，默认关闭；网页版与桌面版均支持）。
- `--auto-rollover` / `--rollover-budget <字数>`：单对话工具次数耗尽（或发送 `/newchat`、`换新对话：...`）时自动带滚动摘要开新对话续命。
- `--new-session <名>` / `--session <名>`：新建或精确续聊命名会话。
- `--model <菜单名>` / `--effort low|medium|high`：指定模型与思考强度。

**`mcp_http_server.py`（本地 Streamable HTTP MCP 网关）**
- `--config <json>`：使用统一配置文件（参考 [mcp-config.example.json](mcp-config.example.json)）。
- `--root <目录>`：允许访问的本地根目录（可多次指定，默认当前目录）。
- `--enable-write` / `--enable-pwsh`：显式开放 `write_file` / `edit_file` 与 `run_pwsh`。
- `--upstreams <json>`：挂载多个本地 stdio MCP 服务（自动带 `<prefix>__` 命名空间）。
- `--memory-file <md>` / `--memory-write-file <md>`：向 MCP `initialize.instructions` 注入首次必读规则/记忆 `.md` 与写回目标 `.md`。
- `--public-url <https://...>` / `--oauth`：打印可直接粘贴的完整接入网址，或开启 OAuth 2.1 模式。

## 换成自己的 MCP 服务（本地 stdio 注入模式）

```powershell
.\.venv\Scripts\python.exe bridge.py "调用 multiply 计算 6 乘以 7" --allow multiply --server .\.venv\Scripts\python.exe demo_server.py
```

- 将 `--server` 后面换成可信服务的启动程序与参数。它必须放在最后；每个允许的工具写一次 `--allow 工具名`。服务使用标准输入输出传输 MCP，日志请写到 stderr。
- 默认沿用桌面当前模型。可在 `--server` 前加 `--model` 指定桌面菜单里实际可用的名称，或用 `--effort low|medium|high` 指定思考强度。选项取决于账户和界面版本。
- 工具定义只在每次命令开始时发送一次，之后每步只发新的标记和获批结果。`--allow` 越少，发给 Gemini 的内容越短。
- 只接受文本工具结果，最多调用 8 次；重复调用、超大结果、会话变化或无效参数会中止。一次只运行一个实例。

## 如何工作

```text
问题 + 允许的工具定义 → Gemini 桌面版
                       ↓ 带本轮随机标记的调用提议
             名称与 JSON Schema 校验
                       ↓ 人工确认参数
               本地 MCP 服务（stdio）
                       ↓ 人工确认结果
                 原对话 → 最终回答
```

[桌面适配器](gemini_desktop.py) 启动 [PowerShell 工作进程](gemini_desktop.ps1)，[工具协议](dsh_gemini_protocol.py) 解析完整回复，[命令行入口](bridge.py) 负责审批和调用。若最小化的新对话持续缺少模型选择器，工作进程会在确认空闲后尝试一次非激活还原，必要时临时加宽窗口。恢复失败时不提交。若应用日志显示回答已完成、窗口却因被遮挡而没有刷新，会把 Gemini 窗口短暂移到最前再放回原位，不抢键盘焦点。发送前遇到整页重载，会等页面恢复并确认是空对话再写入。遇到卡顿先看窗口是否有草稿、登录提示或模型菜单变更，不要盲目重发。

## 隐私与限制

- **启动服务本身就是运行本机代码**，发生在工具确认之前。只使用可信服务，无沙箱。工具执行后拒绝回传不能撤销已发生的操作。
- 问题和允许的工具描述、参数定义会发送给 Gemini；获批的结果也会进入 Gemini 对话，可能保留在账户历史中。不要在参数、提示词或结果中放密钥。终端命令也可能进入本机历史。
- 本地工作进程记录阶段、时间等诊断信息，可能读取应用日志中的本轮完成事件。不要公开上传自己的日志、配置或会话。请遵守服务条款及账户使用限制。
- 网页版依赖 Edge/Chrome 浏览器保持打开并启用 `extension/` 扩展；桌面版备用模式（`--transport desktop`）依赖 Windows UI 自动化与桌面版布局（主要匹配简中、繁中及英文），且桌面版存在每 4 小时切焦强制清缓存重载导致短暂黑屏卡顿的官方行为，锁屏或应用更新也可能导致桌面模式失败。

## 离线测试

```powershell
.\.venv\Scripts\python.exe -m unittest -v
Get-ChildItem test_desktop_*.ps1 | ForEach-Object {
    powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File $_.FullName
    if ($LASTEXITCODE) { throw $_.Name }
}
```

Python 测试使用真实的本地 stdio 子进程和模拟的 Gemini 回复；PowerShell 测试回放控件状态。均不发送真实 Gemini 消息。报告问题时请附系统版本、界面语言、失败阶段及脱敏复现步骤。
