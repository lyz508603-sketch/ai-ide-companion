/**
 * JS 侧只测两件事：Python 运行时怎么找、桥进程怎么起。
 * 解析逻辑已经全部搬进 Python（core/transcript.py），这里不该再有解析测试。
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");

const { resolvePython, describeMissingRuntime } = require(path.join(repoRoot, "adapters", "antigravity", "python_runtime.js"));
const { BridgeLauncher } = require(path.join(repoRoot, "adapters", "antigravity", "bridge_launcher.js"));

function tempDir(prefix) {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

test("显式配置的路径存在时优先使用", () => {
  const dir = tempDir("aic-py-");
  const fake = path.join(dir, process.platform === "win32" ? "pythonw.exe" : "python3");
  fs.writeFileSync(fake, "");
  const hit = resolvePython(fake, repoRoot);
  assert.equal(hit.bin, fake);
  assert.equal(hit.source, "配置 pythonPath");
});

test("仓库自带的 runtime/python 排在 PATH 之前", () => {
  const root = tempDir("aic-root-");
  const pyDir = path.join(root, "runtime", "python");
  fs.mkdirSync(pyDir, { recursive: true });
  const bundled = path.join(pyDir, process.platform === "win32" ? "pythonw.exe" : "python3");
  fs.writeFileSync(bundled, "");
  const hit = resolvePython("", root);
  assert.equal(hit.bin, bundled);
  assert.equal(hit.source, "仓库自带 runtime/python");
});

test("找不到 Python 时提示里给出三条可执行的解法", () => {
  const text = describeMissingRuntime([{ label: "PATH", path: "pythonw" }]);
  assert.match(text, /pythonPath/);
  assert.match(text, /runtime\/python/);
  assert.match(text, /已经找过/);
});

test("BridgeLauncher 缺 Python 时明确报 missing-python，不静默失败", () => {
  const launcher = new BridgeLauncher({ repoRoot, pythonBin: "" });
  const result = launcher.ensure("test");
  assert.equal(result.ok, false);
  assert.equal(result.error, "missing-python");
});

test("BridgeLauncher 能定位到 brain_bridge.py", () => {
  const launcher = new BridgeLauncher({ repoRoot, pythonBin: "python" });
  assert.ok(launcher.bridgeScript().endsWith(path.join("adapters", "antigravity", "brain_bridge.py")));
  assert.ok(fs.existsSync(launcher.bridgeScript()));
});
