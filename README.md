# Kick Drop Miner (Updated / Fixed)

> **Last Updated: 2026-12-19** | Windows pre-built `.exe` available in **[Releases](https://github.com/lucioussing/KickDropMiner-Updated/releases/latest)**

A maintained & fixed fork of Kick Drop Miner — a desktop app for automatically farming and claiming drops on [Kick.com](https://kick.com).

本仓库为 Kick 掉宝挂机工具的维护修复版（更新日期：**2026-12-19**），可直接前往右侧 **[Releases](https://github.com/lucioussing/KickDropMiner-Updated/releases/latest)** 下载免安装 Windows 压缩包，无需配置 Python 环境。

![screenshot](screenshot.png)

---

## What's Fixed (2026-12-19)

- **Auto Windows System Proxy**: Automatically detects Windows system proxy / environment proxy for `curl_cffi` HTTP & WebSocket requests (fixes `curl (28) timeout` when using system proxy).
- **HTTP/1.1 Fallback & Retry**: Extended API timeout with automatic HTTP/2 → HTTP/1.1 fallback on flaky connections.
- **Updated TLS Fingerprint**: Updated `curl_cffi` impersonation (`chrome`) to avoid mismatched User-Agent / TLS fingerprint blocks.
- **Stability & Thread Safety**:
  - Switched Windows miner loop to `SelectorEventLoop` and replaced forced `ws.recv()` cancellation with native timeouts and proper `ws.close()`.
  - Added thread locks and atomic writes (`os.replace`) for `drops_state.json` and `session.json`.
  - Added null-safe API parsing and UI exception guards to prevent silent crashes.
- **Persistent Crash Logging**: Logs runtime events, unhandled exceptions, Qt fatal errors, and `faulthandler` traces to `crash.log` in the app folder.
- **GitHub Actions CI**: Automated Windows builds for both `KickDropMiner.exe` and `_browser_login_helper.exe`.

---

## Download & Usage

### Option 1: Windows Executable (No Python required)

1. Go to **[Releases](https://github.com/lucioussing/KickDropMiner-Updated/releases/latest)** and download `KickDropMiner-Windows.zip`.
2. Extract the zip to a clean folder and run **`KickDropMiner.exe`**.
3. Click **File → Login…** to sign in to Kick.com via the built-in WebView2 window.
4. Click **Refresh** to load active drop campaigns, then click **Start**.

> If you encounter any issue, check `crash.log` in the same folder and open an Issue with the relevant log lines (remove any personal tokens if present).

### Option 2: Run from Source (Python 3.11+)

```bash
pip install -r requirements.txt
python main.py






## Features
Auto-discovers drops — fetches all active drop campaigns from the Kick API

Browser login — sign in via the built-in WebView2 window; supports Google, Apple, and email

Auto-mines — watches streams via WebSocket to accumulate drop progress

Auto-claims — automatically claims drops as soon as they're complete

Priority queue — reorder drops with up/down buttons or set an exact position

Enable / disable — skip specific drops without removing them

Live status panel — shows the current stream, progress bar, and upcoming queue

Persistent state — drop list and progress survive restarts

##Credits
WebSocket mining logic based on kickautodrops by @PBA4EVSKY.

Maintained & patched with Windows proxy support, stability fixes, and automated builds.
