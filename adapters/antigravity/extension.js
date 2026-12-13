/**
 * AI IDE Companion — 反重力适配层入口（ai-ide-companion.antigravity-adapter）
 *
 * 这一层现在只做三件事，别的不做：
 *   1. 找到 Python，把桌宠进程（engine/main.py）和桥进程（brain_bridge.py）拉起来；
 *   2. 维持心跳，反重力关掉后桌宠自动退出；
 *   3. 暴露两个命令（重开桌宠 / 测试气泡）。
 *
 * 「读 transcript、写任务进度、弹气泡」全部在 Python 侧，唯一解析层是 core/transcript.py。
 * 历史上这里还挂着一个 plan_watcher.js，把同一套解析又写了一遍，已经删掉。
 */

const fs = require("fs");
const http = require("http");
const path = require("path");
const { spawn } = require("child_process");

const { resolvePython, describeMissingRuntime } = require("./python_runtime");
const { BridgeLauncher } = require("./bridge_launcher");

let vscode = null;
try {
  vscode = require("vscode");
} catch (_) {
  vscode = null; // 非 VS Code 系宿主里跑单测时允许缺失
}

const SOURCE_ID = "antigravity";
const PET_ID = "antigravity_main";
const WATCHDOG_MS = 30000;

let heartbeatTimer = null;
let watchdogTimer = null;
let bridgeLauncher = null;
let hubPort = 18765;
let runtimeInfo = null;

function log(message) {
  const line = `[ai-ide-companion] ${message}`;
  // eslint-disable-next-line no-console
  console.log(line);
  if (vscode && vscode.window && typeof vscode.window.showInformationMessage === "function" && message.startsWith("!")) {
    vscode.window.showInformationMessage(line);
  }
}

function getConfig() {
  if (!vscode || !vscode.workspace) {
    return { hubPort: 18765, pythonPath: "", engineScript: "", skin: "zipzippipe-gemini" };
  }
  const cfg = vscode.workspace.getConfiguration("aiIdeCompanion");
  return {
    hubPort: cfg.get("hubPort", 18765),
    pythonPath: cfg.get("pythonPath", ""),
    engineScript: cfg.get("engineScript", ""),
    skin: cfg.get("skin", "zipzippipe-gemini"),
  };
}

function httpRequest(method, urlPath, payload = null, timeoutMs = 2000) {
  return new Promise((resolve) => {
    try {
      const bodyStr = payload ? JSON.stringify(payload) : "";
      const req = http.request(
        {
          hostname: "127.0.0.1",
          port: hubPort,
          path: urlPath,
          method,
          timeout: timeoutMs,
          headers: payload
            ? {
                "Content-Type": "application/json; charset=utf-8",
                "Content-Length": Buffer.byteLength(bodyStr),
              }
            : {},
        },
        (res) => {
          let data = "";
          res.on("data", (chunk) => (data += chunk));
          res.on("end", () => resolve({ ok: res.statusCode >= 200 && res.statusCode < 300, data }));
        }
      );
      req.on("error", () => resolve({ ok: false, data: "" }));
      req.on("timeout", () => {
        req.destroy();
        resolve({ ok: false, data: "" });
      });
      if (bodyStr) req.write(bodyStr);
      req.end();
    } catch (_) {
      resolve({ ok: false, data: "" });
    }
  });
}

function postBusEvent(fields) {
  const appName = vscode && vscode.env && vscode.env.appName ? vscode.env.appName : "Antigravity";
  return httpRequest("POST", "/event", {
    source: SOURCE_ID,
    pet_id: PET_ID,
    window_hint: {
      pid: process.ppid || process.pid,
      title_keywords: ["Antigravity", appName],
    },
    timestamp: Math.floor(Date.now() / 1000),
    ...fields,
  });
}

function resolveRepoRoot(context) {
  // adapters/antigravity -> 仓库根
  const base = context && context.extensionPath ? context.extensionPath : __dirname;
  return path.resolve(base, "..", "..");
}

function resolveEngineScript(repoRoot, explicitPath) {
  if (explicitPath && fs.existsSync(explicitPath)) return explicitPath;
  const candidate = path.join(repoRoot, "engine", "main.py");
  return fs.existsSync(candidate) ? candidate : "";
}

async function waitForHub(attempts = 24, intervalMs = 250) {
  for (let i = 0; i < attempts; i++) {
    const health = await httpRequest("GET", "/health", null, 800);
    if (health.ok) return true;
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  return false;
}

async function ensureEngineRunning(repoRoot, cfg) {
  const health = await httpRequest("GET", "/health", null, 1200);
  if (health.ok) return true;

  const engineScript = resolveEngineScript(repoRoot, cfg.engineScript);
  if (!engineScript) {
    log("!找不到 engine/main.py，桌宠起不来");
    return false;
  }

  runtimeInfo = resolvePython(cfg.pythonPath, repoRoot);
  if (!runtimeInfo.bin) {
    log(`!${describeMissingRuntime(runtimeInfo.tried)}`);
    return false;
  }
  log(`使用 Python：${runtimeInfo.bin}（来源：${runtimeInfo.source}）`);

  try {
    const child = spawn(
      runtimeInfo.bin,
      [engineScript, "--port", String(cfg.hubPort), "--skin", cfg.skin],
      {
        cwd: path.dirname(path.dirname(engineScript)),
        detached: true,
        stdio: "ignore",
        windowsHide: true,
        env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" },
      }
    );
    child.on("error", (err) => log(`!桌宠进程启动失败：${err && err.message ? err.message : err}`));
    child.unref();
  } catch (err) {
    log(`!桌宠进程启动失败：${err && err.message ? err.message : err}`);
    return false;
  }

  return waitForHub();
}

function ensureBridge(repoRoot, cfg, reason) {
  if (!bridgeLauncher) {
    bridgeLauncher = new BridgeLauncher({
      repoRoot,
      pythonBin: runtimeInfo && runtimeInfo.bin ? runtimeInfo.bin : "",
      skin: cfg.skin,
      hubPort: cfg.hubPort,
      log,
    });
  }
  if (runtimeInfo && runtimeInfo.bin) bridgeLauncher.pythonBin = runtimeInfo.bin;
  const result = bridgeLauncher.ensure(reason);
  if (!result.ok && result.error && result.error !== "missing-python") {
    log(`桥没拉起来：${result.error}`);
  }
  return result;
}

async function startSession(context) {
  const cfg = getConfig();
  hubPort = cfg.hubPort;
  const repoRoot = resolveRepoRoot(context);

  const ready = await ensureEngineRunning(repoRoot, cfg);
  if (!ready) return false;

  await postBusEvent({
    type: "register",
    status: "idle",
    message: "反重力已连接，我会一直在桌面上陪你哦~",
    sticker: "sparkle",
    notify: false,
  });

  ensureBridge(repoRoot, cfg, "session-start");

  if (heartbeatTimer) clearInterval(heartbeatTimer);
  heartbeatTimer = setInterval(() => {
    postBusEvent({ type: "heartbeat" });
  }, 5000);

  // 看门狗：桌宠或桥意外退出时，30 秒内重新拉起来（Mutex 保证不会拉起第二个桥）
  if (watchdogTimer) clearInterval(watchdogTimer);
  watchdogTimer = setInterval(() => {
    ensureEngineRunning(repoRoot, cfg)
      .then((alive) => {
        if (alive) ensureBridge(repoRoot, cfg, "watchdog");
      })
      .catch(() => {});
  }, WATCHDOG_MS);

  return true;
}

function activate(context) {
  startSession(context).catch((err) => log(`激活失败：${err && err.message ? err.message : err}`));

  if (!vscode || !vscode.commands) return;

  context.subscriptions.push(
    vscode.commands.registerCommand("aiIdeCompanion.restartPet", () => {
      startSession(context).catch(() => {});
    }),
    vscode.commands.registerCommand("aiIdeCompanion.testBubble", () => {
      postBusEvent({
        type: "bubble",
        status: "waiting_confirm",
        message: "测试气泡：点我即可把反重力窗口唤回前台！",
        sticker: "plan",
        notify: true,
      });
    })
  );
}

async function deactivate() {
  if (heartbeatTimer) clearInterval(heartbeatTimer);
  if (watchdogTimer) clearInterval(watchdogTimer);
  heartbeatTimer = null;
  watchdogTimer = null;
  if (bridgeLauncher) {
    bridgeLauncher.stop();
    bridgeLauncher = null;
  }
  await postBusEvent({ type: "unregister" });
}

module.exports = { activate, deactivate };
