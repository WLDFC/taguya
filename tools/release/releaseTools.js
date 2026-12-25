// 发版工具后端（tools/release/panel.html 发版面板的数据端）。
// 零依赖（只用 Node 内置模块，不需要 npm install express）。
// 复用同目录两个命令行工具（打包/上传），把它们的输出流式转发给本地页面。
// 端点：
//   GET  /status          当前版本号 / 工作区脏文件清单 / dist 产物状态
//   POST /package         打更新包（?full=1 打完整包，结束时返回全部输出）
//   GET  /upload?tag=vX   上传附件到 GitHub Release（SSE 流式转发工具输出，含上传进度）

'use strict';

const { spawn, execSync } = require('child_process');
const path = require('path');
const fs = require('fs');

const ROOT = path.join(__dirname, '..', '..');
const TOOLS_DIR = __dirname;

function readVersion() {
  try {
    return fs.readFileSync(path.join(ROOT, 'VERSION'), 'utf8').trim();
  } catch {
    try {
      const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
      return String(pkg.version || '');
    } catch {
      return '';
    }
  }
}

function isGitRepo() {
  try {
    const out = execSync('git rev-parse --is-inside-work-tree', { cwd: ROOT, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] });
    return out.trim() === 'true';
  } catch {
    return false;
  }
}

function gitDirty() {
  try {
    const out = execSync('git status --porcelain', { cwd: ROOT, encoding: 'utf8' });
    return out.trim().split('\n').filter(Boolean);
  } catch {
    return [];
  }
}

// dist 里按文件名模式取最新一份 zip（同名类产物可能有历史版本号的多个）
function latestZip(dir, re) {
  if (!fs.existsSync(dir)) return null;
  const found = fs.readdirSync(dir)
    .filter((n) => re.test(n))
    .map((n) => {
      const p = path.join(dir, n);
      return { name: n, exists: true, size: fs.statSync(p).size, mtime: fs.statSync(p).mtimeMs };
    })
    .sort((a, b) => b.mtime - a.mtime);
  return found[0] || null;
}

function readPackagedVersion(dir) {
  const vj = path.join(dir, 'version.json');
  if (!fs.existsSync(vj)) return '';
  try { return String(JSON.parse(fs.readFileSync(vj, 'utf8')).version || ''); } catch { return ''; }
}

function distState() {
  const dir = path.join(ROOT, 'dist');
  return {
    updateZip: latestZip(dir, /^taguya-update-.+\.zip$/),
    fullZip: latestZip(dir, /^taguya-full-.+\.zip$/),
    packagedVersion: readPackagedVersion(dir),
  };
}

function runTool(script, args, onLine) {
  return new Promise((resolve) => {
    const child = spawn(process.execPath, [path.join(TOOLS_DIR, script), ...args], { cwd: ROOT });
    let buffer = '';
    const feed = (chunk) => {
      buffer += chunk.toString('utf8');
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop();
      for (const line of lines) if (line) onLine(line);
    };
    child.stdout.on('data', feed);
    child.stderr.on('data', feed);
    child.on('close', (code) => {
      if (buffer) onLine(buffer);
      resolve(code);
    });
    child.on('error', (e) => { onLine(`[异常] ${e.message}`); resolve(-1); });
  });
}

function sendJson(res, status, obj) {
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' });
  res.end(JSON.stringify(obj));
}

// 创建 API 处理器：serve.js 把 /api/release-tools/* 请求交给它
module.exports = function createReleaseToolsApi() {
  // 打包/上传互斥（同一时刻只允许一个跑，避免 dist 读写打架）
  let busy = false;

  return async function handle(req, res, url) {
    const sub = url.pathname.replace(/^\/api\/release-tools/, '');
    if (req.method === 'GET' && sub === '/status') {
      return sendJson(res, 200, {
        version: readVersion(),
        isGitRepo: isGitRepo(),
        dirty: gitDirty(),
        busy,
        ...distState(),
      });
    }

    if (req.method === 'POST' && sub === '/package') {
      if (busy) return sendJson(res, 409, { error: '已有打包/上传任务在运行' });
      busy = true;
      const full = url.searchParams.get('full') === '1';
      const lines = [];
      let code = -1;
      try {
        code = await runTool('make-update-package.js', full ? ['--full'] : [], (line) => lines.push(line));
      } finally {
        busy = false;
      }
      return sendJson(res, 200, { ok: code === 0, code, output: lines });
    }

    if (req.method === 'GET' && sub === '/upload') {
      const tag = String(url.searchParams.get('tag') || '').trim();
      if (!/^v?[0-9A-Za-z._-]+$/.test(tag)) return sendJson(res, 400, { error: 'tag 格式非法' });
      if (busy) return sendJson(res, 409, { error: '已有打包/上传任务在运行' });
      busy = true;

      res.writeHead(200, {
        'Content-Type': 'text/event-stream',
        'Cache-Control': 'no-cache',
        Connection: 'keep-alive',
      });
      const send = (type, text) => {
        res.write(`data: ${JSON.stringify({ type, text })}\n\n`);
      };

      const zip = latestZip(path.join(ROOT, 'dist'), /^taguya-update-.+\.zip$/);
      if (!zip) {
        send('error', 'dist 里没有更新包（taguya-update-*.zip），请先打包。');
        busy = false;
        return res.end();
      }

      let code = -1;
      try {
        const files = [`dist/${zip.name}`, 'dist/version.json'];
        if (url.searchParams.get('full') === '1') {
          const full = latestZip(path.join(ROOT, 'dist'), /^taguya-full-.+\.zip$/);
          if (!full) {
            send('error', 'dist 里没有完整安装包（taguya-full-*.zip），请先点「打包完整安装包」。');
            busy = false;
            return res.end();
          }
          files.push('dist/' + full.name);
        }
        code = await runTool('release-upload.js', [tag, ...files, '--replace'], (line) => {
          send('line', line);
        });
      } finally {
        busy = false;
      }
      send(code === 0 ? 'done' : 'error', code === 0 ? '上传完成，附件已核验。' : `上传失败（退出码 ${code}），可重试。`);
      return res.end();
    }

    return sendJson(res, 404, { error: '未知接口' });
  };
};
