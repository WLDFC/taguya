// 发版面板独立服务：不依赖 Taguya 主后端，双击「发版面板.bat」即用。
// 只用 Node 内置模块（不需要 npm install express），挂载本目录 releaseTools.js
// + panel.html，监听 127.0.0.1:8130（与主服务 8765 互不干扰），起服后自动开浏览器。
// 已有实例在跑时（端口占用）不开第二个服务，直接再开一次浏览器页面。

'use strict';

const http = require('http');
const fs = require('fs');
const path = require('path');
const { execFile } = require('child_process');
const createReleaseToolsApi = require('./releaseTools');

const PORT = 8130;
const PANEL = path.join(__dirname, 'panel.html');
const PANEL_URL = `http://localhost:${PORT}`;

const api = createReleaseToolsApi();

const server = http.createServer((req, res) => {
  const url = new URL(req.url, PANEL_URL);
  if (req.method === 'GET' && (url.pathname === '/' || url.pathname === '/panel.html')) {
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    fs.createReadStream(PANEL).pipe(res);
    return;
  }
  if (url.pathname.startsWith('/api/release-tools')) {
    Promise.resolve(api(req, res, url)).catch((e) => {
      if (!res.headersSent) {
        res.writeHead(500, { 'Content-Type': 'application/json; charset=utf-8' });
        res.end(JSON.stringify({ error: e.message }));
      } else {
        res.end();
      }
    });
    return;
  }
  res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
  res.end('Not found');
});

// 用参数数组直接调用系统命令，不经 shell 拼接命令行
function openBrowser() {
  const [cmd, args] = process.platform === 'win32'
    ? ['rundll32', ['url.dll,FileProtocolHandler', PANEL_URL]]
    : process.platform === 'darwin'
      ? ['open', [PANEL_URL]]
      : ['xdg-open', [PANEL_URL]];
  execFile(cmd, args, () => { /* 打不开浏览器也不影响服务 */ });
}

server.listen(PORT, '127.0.0.1', () => {
  console.log(`发版面板运行中: ${PANEL_URL}（关闭本窗口即退出）`);
  openBrowser();
}).on('error', (e) => {
  if (e.code === 'EADDRINUSE') {
    console.log('面板已在运行，直接打开页面…');
    openBrowser();
  } else {
    console.error('启动失败:', e.message);
    process.exit(1);
  }
});
