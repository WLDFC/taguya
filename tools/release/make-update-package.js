// 更新包打包工具：把「纯代码」收集成更新 zip + version.json（上传 GitHub Releases 用）。
//
// 用法：node tools/release/make-update-package.js [--version x.y.z] [--full]
//   --version 不传时读取项目根 VERSION 文件。
//
// 产物（dist/ 下，已 gitignore）：
//   taguya-update-<版本>.zip  更新包（解压后与项目根对齐，代码文件直接覆盖）
//   version.json              清单：版本号 / 下载直链 / SHA256——与 zip 一起作为
//                             Release 附件上传
//   taguya-full-<版本>.zip    完整包（--full）：更新包范围 + bin/llama 运行时
//
// 范围约定：
//   目录：server web scripts
//   根文件：VERSION requirements.txt constraints-cu130.txt install.bat 启动.bat README.md LICENSE
//   绝不入包：data/（用户数据）、models/（体积大，新用户用 scripts/download_model.py 下载）、
//             venv/、tools/、架构决策/、dist/
//   两个包都会剔除（SKIP_NAMES / SKIP_EXTS）：__pycache__、*.pyc、*.pyo（Python 缓存，
//             里面记录着打包机的本地路径）、.mimosa（安全扫描钩子的状态目录）等本地杂项

'use strict';

const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { execFileSync, spawnSync } = require('child_process');

const ROOT = path.join(__dirname, '..', '..');
const OUT_DIR = path.join(ROOT, 'dist');
const STAGE_DIR = path.join(OUT_DIR, 'staging');
const VERSION_JSON_PATH = path.join(OUT_DIR, 'version.json');

// Windows 系统自带 bsdtar（System32），支持 -a 按扩展名生成 zip；
// 不用 PowerShell Compress-Archive：其 5.1 版对中文条目名按系统代码页编码，
// 跨机器解压有乱码风险。bsdtar 默认同样按系统代码页写文件名且不置 UTF-8 标志位
// （中文系统上是 GBK，其他语言的系统解压会乱码），必须加 TAR_UTF8 才会按 UTF-8 写。
// 路径写死而不取自环境变量：SystemRoot 可以被篡改，等于把打包交给来路不明的程序。
// 系统不在 C 盘时会在打包前明确报错（本工具只在维护者的 Windows 机器上使用）。
const TAR = 'C:\\Windows\\System32\\tar.exe';

const PACKAGE_DIRS = ['server', 'web', 'scripts'];
const PACKAGE_ROOT_FILES = [
  'VERSION', 'requirements.txt', 'constraints-cu130.txt',
  'install.bat', '启动.bat', 'README.md', 'LICENSE',
];
// 完整安装包（--full）在更新包范围之外追加的大体积目录。
// models/ 约 3GB，超过 GitHub Release 单附件 2GB 限制，且可用 scripts/download_model.py 下载，
// 因此不随完整包分发。
const FULL_EXTRA_DIRS = ['bin'];

const SKIP_NAMES = new Set(['__pycache__', '.DS_Store', 'Thumbs.db', '.mimosa']);
const SKIP_EXTS = new Set(['.pyc', '.pyo']);
// 完整包直接从项目根压缩（不经暂存区），用同一份清单生成 tar 的排除参数
const EXCLUDE_ARGS = [
  ...SKIP_NAMES, ...[...SKIP_EXTS].map((ext) => `*${ext}`),
].map((pattern) => `--exclude=${pattern}`);
// 让 zip 里的中文文件名按 UTF-8 写入并置位 UTF-8 标志：任何语言的系统解压都不乱码
const TAR_UTF8 = ['--options', 'hdrcharset=UTF-8'];

function readVersion() {
  const versionArgIdx = process.argv.indexOf('--version');
  const versionOverride = versionArgIdx > -1 ? process.argv[versionArgIdx + 1] : null;
  if (versionOverride) return versionOverride.trim();
  const versionFile = path.join(ROOT, 'VERSION');
  if (fs.existsSync(versionFile)) return fs.readFileSync(versionFile, 'utf8').trim();
  try {
    const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
    if (pkg.version) return String(pkg.version).trim();
  } catch { /* 无 package.json */ }
  return '';
}

// 从 git remote origin / 环境变量解析 GitHub 仓库（owner/repo）
function getRepo() {
  if (process.env.GITHUB_REPOSITORY) return process.env.GITHUB_REPOSITORY;
  const r = spawnSync('git', ['remote', 'get-url', 'origin'], { cwd: ROOT, encoding: 'utf8' });
  const url = (r.stdout || '').trim();
  const m = url.match(/github\.com[:/]([^/]+\/[^/.]+?)(?:\.git)?$/);
  if (m) return m[1];
  return 'WLDFC/taguya';
}

function collectFiles(dir, base, out) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (SKIP_NAMES.has(entry.name)) continue;
    const full = path.join(dir, entry.name);
    const rel = path.relative(base, full);
    if (entry.isDirectory()) collectFiles(full, base, out);
    else if (entry.isFile() && !SKIP_EXTS.has(path.extname(entry.name))) out.push(rel);
  }
}

// 递归删除目录（不用 fs.rmSync：个别 Node 版本在 Windows 上 recursive 删除会静默残留）
function removeDir(dir) {
  if (!fs.existsSync(dir)) return;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) removeDir(full);
    else fs.unlinkSync(full);
  }
  fs.rmdirSync(dir);
}

function removeFile(file) {
  if (fs.existsSync(file)) fs.unlinkSync(file);
}

// dist 里产物的路径：先取文件名部分（丢掉任何目录成分），再确认解析后仍在 dist 内
function outPath(name) {
  const target = path.resolve(OUT_DIR, path.basename(name));
  if (!target.startsWith(path.resolve(OUT_DIR) + path.sep)) {
    fail(`产物路径越出 dist：${name}`);
  }
  return target;
}

// 暂存区里的目标路径：解析后必须仍位于暂存区内，防止相对路径里的 .. 逃逸到别处
function stagePath(rel) {
  const target = path.resolve(STAGE_DIR, rel);
  if (!target.startsWith(path.resolve(STAGE_DIR) + path.sep)) {
    fail(`文件路径越出暂存区：${rel}`);
  }
  return target;
}

function main() {
  if (!fs.existsSync(TAR)) fail(`未找到 Windows 自带的 ${TAR}`);
  const version = readVersion();
  // 版本号会进入 zip 文件名：只允许字母数字和 . _ -，且不能以点开头，杜绝 ../ 之类的路径穿越
  if (!/^[0-9A-Za-z][0-9A-Za-z._-]*$/.test(version)) {
    fail(`无法确定版本号或版本号格式非法：${version || '（空）'}`);
  }
  const repo = getRepo();
  const RELEASE_BASE = `https://github.com/${repo}/releases/latest/download`;
  const ZIP_NAME = `taguya-update-${version}.zip`;
  const ZIP_PATH = outPath(ZIP_NAME);

  // 1. 清空暂存区
  removeDir(STAGE_DIR);
  fs.mkdirSync(STAGE_DIR, { recursive: true });
  fs.mkdirSync(OUT_DIR, { recursive: true });

  // 2. 收集目录文件
  const manifest = [];
  for (const dir of PACKAGE_DIRS) {
    const src = path.join(ROOT, dir);
    if (!fs.existsSync(src)) fail(`打包目录不存在：${dir}`);
    const files = [];
    collectFiles(src, ROOT, files);
    for (const rel of files) {
      const target = stagePath(rel);
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.copyFileSync(path.join(ROOT, rel), target);
      manifest.push(rel.split(path.sep).join('/'));
    }
  }

  // 3. 收集根级文件
  for (const name of PACKAGE_ROOT_FILES) {
    const src = path.join(ROOT, name);
    if (!fs.existsSync(src)) {
      console.warn(`[警告] 根文件缺失，跳过：${name}`);
      continue;
    }
    fs.copyFileSync(src, stagePath(name));
    manifest.push(name);
  }
  manifest.sort();

  // 4. 打 zip（条目相对项目根对齐，tar -C 进暂存区）
  removeFile(ZIP_PATH);
  const entries = [...PACKAGE_DIRS, ...PACKAGE_ROOT_FILES].filter((n) => fs.existsSync(path.join(STAGE_DIR, n)));
  execFileSync(TAR, ['-a', '-cf', ZIP_PATH, ...TAR_UTF8, ...entries],
    { cwd: STAGE_DIR, stdio: 'inherit' });

  // 5. 算 SHA256、写 version.json
  const sha256 = crypto.createHash('sha256').update(fs.readFileSync(ZIP_PATH)).digest('hex');
  const versionJson = {
    version,
    url: `${RELEASE_BASE}/${ZIP_NAME}`,
    sha256,
    fileCount: manifest.length,
    generatedAt: new Date().toISOString(),
  };
  fs.writeFileSync(VERSION_JSON_PATH, JSON.stringify(versionJson, null, 2) + '\n', 'utf8');

  // 6. 清理暂存区
  removeDir(STAGE_DIR);

  const zipSize = (fs.statSync(ZIP_PATH).size / 1024 / 1024).toFixed(2);
  console.log('打包完成：');
  console.log(`  ${ZIP_PATH}  (${zipSize} MB, ${manifest.length} 个文件)`);
  console.log(`  ${VERSION_JSON_PATH}  (version=${version}, repo=${repo})`);

  // ---- 完整安装包（--full）：更新包范围 + 大体积目录，直接从项目根打 tar
  if (process.argv.includes('--full')) {
    const fullZip = outPath(`taguya-full-${version}.zip`);
    removeFile(fullZip);
    console.log(`打包完整安装包（含 ${FULL_EXTRA_DIRS.join('/')}）…`);
    const allEntries = [...PACKAGE_DIRS, ...PACKAGE_ROOT_FILES, ...FULL_EXTRA_DIRS]
      .filter((name) => fs.existsSync(path.join(ROOT, name)));
    for (const d of FULL_EXTRA_DIRS) {
      if (!allEntries.includes(d)) console.warn(`[警告] 完整包目录缺失，跳过：${d}`);
    }
    // 不加排除参数会把项目里的 __pycache__、*.pyc 和 .mimosa 一并压进去
    execFileSync(TAR, ['-a', '-cf', fullZip, ...TAR_UTF8, ...EXCLUDE_ARGS, ...allEntries],
      { cwd: ROOT, stdio: 'inherit' });
    const fullSize = (fs.statSync(fullZip).size / 1024 / 1024).toFixed(1);
    console.log(`  ${fullZip}  (${fullSize} MB)`);
  }

  console.log('下一步：发版面板「上传」或 node tools/release/release-upload.js 上传附件。');
}

function fail(msg) {
  console.error(`[打包失败] ${msg}`);
  process.exit(1);
}

main();
