/**
 * Python 运行时定位 —— 「换一台机器也能跑」的关键。
 *
 * 解析顺序（先到先得）：
 *   1. 扩展配置里的显式路径
 *   2. 环境变量 AI_IDE_COMPANION_PYTHON
 *   3. 仓库自带的便携运行时 runtime/python/pythonw.exe（可选，带上就能免装）
 *   4. PATH 上的 pythonw / python / python3
 *   5. 常见安装位置（Miniconda / Anaconda / 官网 Python / 用户级安装）
 * 全都找不到就返回空串，由调用方提示用户去装或配路径，而不是悄悄硬编码一个 C 盘路径。
 */

const fs = require("fs");
const path = require("path");

const WINDOWS_NAMES = ["pythonw.exe", "python.exe"];
const POSIX_NAMES = ["python3", "python"];

function isFile(p) {
  try {
    return Boolean(p) && fs.statSync(p).isFile();
  } catch (_) {
    return false;
  }
}

function which(bin, pathDirs) {
  if (!bin) return "";
  if (path.isAbsolute(bin)) return isFile(bin) ? bin : "";
  const exts = process.platform === "win32" ? [".exe", ".cmd", ".bat", ""] : [""];
  const dirs = (pathDirs || process.env.PATH || process.env.Path || "")
    .split(path.delimiter)
    .filter(Boolean);
  for (const dir of dirs) {
    for (const ext of exts) {
      const candidate = path.join(dir, bin.endsWith(ext) ? bin : bin + ext);
      if (isFile(candidate)) return candidate;
    }
  }
  return "";
}

function userLevelPythons() {
  const out = [];
  if (process.platform !== "win32") return out;
  const root = process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA, "Programs", "Python") : "";
  if (!root) return out;
  try {
    for (const name of fs.readdirSync(root)) {
      out.push(path.join(root, name, "pythonw.exe"));
      out.push(path.join(root, name, "python.exe"));
    }
  } catch (_) {
    /* 没装就没装 */
  }
  return out;
}

function commonInstalls() {
  if (process.platform !== "win32") return ["/usr/bin/python3", "/usr/local/bin/python3", "/opt/homebrew/bin/python3"];
  return [
    "C:\\ProgramData\\Miniconda3\\pythonw.exe",
    "C:\\ProgramData\\Anaconda3\\pythonw.exe",
    "C:\\Python313\\pythonw.exe",
    "C:\\Python312\\pythonw.exe",
    "C:\\Python311\\pythonw.exe",
    ...userLevelPythons(),
  ];
}

/**
 * @param {string} explicitPath 配置里的 pythonPath
 * @param {string} repoRoot     仓库根目录（用于发现自带便携运行时）
 * @returns {{bin: string, source: string, tried: Array<{label: string, path: string}>}}
 */
function resolvePython(explicitPath = "", repoRoot = "") {
  const tried = [];
  const accept = (label, candidate) => {
    if (!candidate) return "";
    tried.push({ label, path: candidate });
    return isFile(candidate) ? candidate : "";
  };

  if (explicitPath) {
    const hit = which(explicitPath) || accept("配置 pythonPath", explicitPath);
    if (hit) return { bin: hit, source: "配置 pythonPath", tried };
  }

  const fromEnv = which(process.env.AI_IDE_COMPANION_PYTHON || "");
  tried.push({ label: "环境变量", path: process.env.AI_IDE_COMPANION_PYTHON || "" });
  if (fromEnv) return { bin: fromEnv, source: "环境变量 AI_IDE_COMPANION_PYTHON", tried };

  if (repoRoot) {
    for (const name of process.platform === "win32" ? WINDOWS_NAMES : POSIX_NAMES) {
      const bundled = path.join(repoRoot, "runtime", "python", name);
      if (isFile(bundled)) return { bin: bundled, source: "仓库自带 runtime/python", tried };
      tried.push({ label: "仓库自带", path: bundled });
    }
  }

  for (const name of process.platform === "win32" ? WINDOWS_NAMES : POSIX_NAMES) {
    const hit = which(name);
    if (hit) return { bin: hit, source: "PATH", tried };
    tried.push({ label: "PATH", path: name });
  }

  for (const candidate of commonInstalls()) {
    tried.push({ label: "常见安装位置", path: candidate });
    if (isFile(candidate) && (process.platform !== "win32" || candidate.toLowerCase().endsWith(".exe"))) {
      return { bin: candidate, source: "常见安装位置", tried };
    }
  }

  return { bin: "", source: "", tried };
}

/** 给用户看的提示：找不到 Python 时该做什么。 */
function describeMissingRuntime(tried) {
  const lines = [
    "没找到可用的 Python，桌宠没法启动。",
    "任选一种解决方式：",
    "  1. 装 Python 3.10+ 并使用官方安装包（自带 pythonw）",
    "  2. 在扩展设置 aiIdeCompanion.pythonPath 里直接填 pythonw.exe 的完整路径",
    "  3. 把便携运行时放到 <仓库>/runtime/python/pythonw.exe，扩展会自动用它",
  ];
  if (tried && tried.length) {
    lines.push("已经找过这些位置：");
    for (const item of tried.slice(0, 8)) lines.push(`  - ${item.label}: ${item.path || "(空)"}`);
  }
  return lines.join("\n");
}

module.exports = { resolvePython, describeMissingRuntime, isFile };
