/**
 * 唯一入口：把 adapters/antigravity/brain_bridge.py 拉起来，然后什么都不管。
 *
 * 这里刻意不做任何 transcript 解析 —— 解析全部在 Python 侧（core/transcript.py +
 * brain_bridge.py），JS 只负责「决定用哪个 Python、起进程、必要时重启」，也就是启动器和看门狗。
 *
 * 重复拉起是安全的：brain_bridge.py 自己持有一个内核 Mutex，第二个实例会立刻退出。
 */

const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");

const DEFAULT_COOLDOWN_MS = 45000;

class BridgeLauncher {
  constructor(options = {}) {
    this.repoRoot = options.repoRoot || "";
    this.pythonBin = options.pythonBin || "";
    this.skin = options.skin || "zipzippipe-gemini";
    this.hubPort = options.hubPort || 18765;
    this.log = options.log || (() => {});
    this.cooldownMs = options.cooldownMs || DEFAULT_COOLDOWN_MS;
    this.lastSpawnAt = 0;
    this.child = null;
  }

  bridgeScript() {
    if (!this.repoRoot) return "";
    const candidate = path.join(this.repoRoot, "adapters", "antigravity", "brain_bridge.py");
    return fs.existsSync(candidate) ? candidate : "";
  }

  /** @returns {{ok: boolean, reason?: string, error?: string}} */
  ensure(reason = "start") {
    if (!this.pythonBin) return { ok: false, error: "missing-python" };

    const script = this.bridgeScript();
    if (!script) return { ok: false, error: "missing-bridge" };

    const now = Date.now();
    if (now - this.lastSpawnAt < this.cooldownMs && this.child) {
      return { ok: true, reason: "cooling-down" };
    }

    try {
      const child = spawn(
        this.pythonBin,
        [script, "--port", String(this.hubPort), "--skin", this.skin],
        {
          cwd: this.repoRoot,
          detached: true,
          stdio: "ignore",
          windowsHide: true,
          env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" },
        }
      );
      child.on("error", (err) => this.log(`brain_bridge 启动失败：${err && err.message ? err.message : err}`));
      child.unref();
      this.child = child;
      this.lastSpawnAt = now;
      this.log(`brain_bridge 已拉起（${reason}）`);
      return { ok: true };
    } catch (err) {
      return { ok: false, error: String((err && err.message) || err) };
    }
  }

  stop() {
    if (!this.child) return;
    try {
      this.child.kill();
    } catch (_) {
      /* 已经退了 */
    }
    this.child = null;
  }
}

module.exports = { BridgeLauncher };
