# Gemini Desktop MCP Bridge

**让 Windows 上的 Gemini 桌面版调用本地 MCP 工具。** 桌面版提出请求，终端展示参数；你确认后，本地工具才执行。结果发回 Gemini 前，还可以再看一遍并拒绝发送。

[English](README.en.md) · [MIT](LICENSE) · Windows PowerShell 5.1 · Python 3.12

这是从个人 DSH 工作流中拆出的独立版本。它使用 Windows UI Automation 操作已登录的 Gemini 窗口，通过官方 MCP Python SDK 连接一个 stdio 服务。**不是 Gemini 原生插件，不是 Google 官方项目，也不是供其他客户端调用 Gemini 的 MCP Server。** 无需安装 DSH、浏览器扩展或配置 Gemini API Key。

## 先跑一个乘法示例

在交互式 Windows 桌面登录 Gemini，确认输入框为空，没有附件、生成中的回复或首次使用提示。应用应安装在 `%LOCALAPPDATA%\Google\Gemini`。请关闭其他正在控制同一窗口的程序。

**不想用 Git？** [下载 main 分支 ZIP](https://github.com/3434449295/gemini-desktop-mcp-bridge/archive/refs/heads/main.zip)，解压后双击 [setup.cmd](setup.cmd)。需要 Python 3.12 和 Windows 的 `py` 启动器。脚本在项目内创建或复用 `.venv`，联网安装依赖并运行本地测试，不会向 Gemini 发消息。看到 Ready 后，在解压目录打开终端，运行下方最后一行。若已有其他版本的虚拟环境，请换一个空目录解压。

**使用 Git 和命令行：**

```powershell
git clone https://github.com/3434449295/gemini-desktop-mcp-bridge.git
cd gemini-desktop-mcp-bridge
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe bridge.py "请务必调用 multiply 工具计算 17 乘以 23，再告诉我结果。"
```

示例只启动随仓库提供的 [乘法服务](demo_server.py)。若 Gemini 提出调用，先检查工具名和两个参数，再输入 `yes`。看到工具结果 `391` 后，再输入一次 `yes` 将其发回原对话。其他输入会取消。**如果直接看到了答案，没有出现确认提示，说明模型自行回答了，没有执行工具。**

## 跨进程续聊（可选）

```powershell
.\.venv\Scripts\python.exe bridge.py "请用 multiply 算 17 乘以 23。" --new-session demo
.\.venv\Scripts\python.exe bridge.py "把上次的结果再乘以 2。" --session demo
```

不加选项时仍然每次新建。创建和续聊分开：`--new-session` 不覆盖已有名称，`--session` 不会因为拼错名字而新建。名称区分大小写，放在 `--server` 前。续聊前确认 Gemini 登录的是原账号。桥接器只核对保存的完整地址和问答数；如当前页面不同，只尝试唯一匹配该地址的侧栏链接，不按标题猜测。核对失败请手动打开原对话再试。

`%LOCALAPPDATA%\GeminiDesktopMcpBridge\sessions` 下保存名称摘要、地址、轮次和待确认状态，不保存对话正文。首次发送中断且地址未知时，该名称会被锁定。先检查 Gemini 历史，不要重复提交。长回复期间只有确认界面仍在处理时才定期报告进度；回复消失不会自动重发。

## 原话转述 + Gemini 原生自定义 MCP 连接器（推荐）

如果你的账号已开放 Gemini「自訂 → 連接器 → 建立自訂應用程式（連線至 MCP 伺服器）」，可以彻底去掉提示词工具注入，改为两条线解耦：

1. **发消息只原话转述**：给 `bridge.py` 加上 `--verbatim`，不再往输入框塞入工具协议或 JSON 包装，只发送你的原文；若希望自动放行指定受信任连接器的「拒絕 / 允許」卡片并续读真实回答，可显式加上 `--auto-allow-connector <连接器名>`（默认关闭）。
2. **工具走 Gemini 原生 Streamable HTTP MCP 服务端**：仓库附带 [mcp_http_server.py](mcp_http_server.py) 与 [mcp_local_tools.py](mcp_local_tools.py)（基于 `starlette`/`uvicorn`，无需额外依赖），支持 MCP `2025-11-25` Streamable HTTP、256 位随机密钥路径 `/mcp-s/<secret>`（默认对 `/.well-known/oauth-*` 返回 `404`，避免纯 IP/自建反代触发 Google OAuth 校验失败）以及可选 `--oauth`（OAuth 2.1 + PKCE S256 + DCR）。

### 详细接入步骤

**第 1 步：启动本机 MCP 服务**

```powershell
# 默认仅开放只读工具（list_dir / glob_files / grep_text / read_file），可重复传多个 --root
.\.venv\Scripts\python.exe mcp_http_server.py --root D:\workspace

# 如需写/改文件或运行 PowerShell，按需显式追加（请谨慎评估风险）：
# .\.venv\Scripts\python.exe mcp_http_server.py --root D:\workspace --enable-write --enable-pwsh
```

启动后终端会打印一条专属随机路径，记下它（不要泄露给他人）：
`Secret-path MCP route: /mcp-s/<你的随机密钥>`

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

**第 3 步：在 Gemini 桌面版 / 网页版绑定连接器**

1. 打开左侧 **自訂 → 連接器**（`https://gemini.google.com/customize/connectors`），点击 **建立自訂應用程式**。
2. **MCP 伺服器網址** 填入第 2 步拼好的 `https://.../mcp-s/<你的随机密钥>`；**「其他設定」里的用戶端 ID 和用戶端密鑰全部留空**。
3. 点击 **繼續** → 勾选「我瞭解並接受連結這個自訂應用程式的安全性和隱私權風險」→ 点击 **連結**。
4. 等待同步完成后，在「儲存自訂應用程式」页把 **應用程式名稱** 改成一个简短好打的名字（例如 `l`，对应識別碼 `@l`）→ 点击 **連結** 保存。
5. 点开刚建好的连接器卡片，在 **可執行的動作** 下把 **唯讀**（以及已开启的 **寫入/刪除**）从「一律詢問」改为 **允許**。

**第 4 步：原话发消息实测**

```powershell
.\.venv\Scripts\python.exe bridge.py "@l 列出工作区目录" --verbatim --new-session work --auto-allow-connector l
```

### 常见连接排查

- **提示「目前不支援這個 MCP 伺服器」**：常见原因有三条——① 证书为自签或缺少中间证书链；② `/.well-known/oauth-*` 返回了 `302` 跳转或对外公告了纯 IP/非 443 端口的 OAuth 端点（请确认不要加 `--oauth`，且反代未拦截 `/.well-known/*`）；③ 公网 HTTPS 入口无法从海外（Google Cloud）访问。
- **在对话里仍弹出「拒絕 / 允許」卡片**：Gemini 对自定义 MCP 工具在部分会话仍会弹一次确认，加上 `--auto-allow-connector <连接器名>` 可仅对该名称自动点「允許」并续读最终回答。
- **服务端加了 `--enable-write` / `--enable-pwsh` 但 Gemini 说没权限**：打开 Gemini 連接器卡片刷新一次同步（或重新触发 `tools/list`），并把新出现的「寫入/刪除」分组也设为 **允許**。

> **安全边界**：`mcp_http_server.py` 默认仅暴露只读工具且硬屏蔽 `.ssh`、`.env`、`.*key*`、`.pem`、`mcp-oauth.json` 等敏感文件；`--enable-write` 与 `--enable-pwsh` 会让持有密钥路径的云端请求操作指定 `--root` 目录，请务必仅在受信任 HTTPS 后按需开启，绝不公开 `/mcp-s/<secret>` 地址。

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
- UI 自动化依赖桌面布局与控件名称，主要匹配简中、繁中及英文。锁屏、应用更新、多个用户并发操作都可能导致失败。没有网页回退。

## 离线测试

```powershell
.\.venv\Scripts\python.exe -m unittest -v
Get-ChildItem test_desktop_*.ps1 | ForEach-Object {
    powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File $_.FullName
    if ($LASTEXITCODE) { throw $_.Name }
}
```

Python 测试使用真实的本地 stdio 子进程和模拟的 Gemini 回复；PowerShell 测试回放控件状态。均不发送真实 Gemini 消息。报告问题时请附系统版本、界面语言、失败阶段及脱敏复现步骤。
