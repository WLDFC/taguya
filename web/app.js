/* Taguya 前端逻辑（Vue 3，本地 vendor，无构建步骤）
   M0/M1：图片库 + 标签编辑 + WD14 自动打标
   M2：Canvas 识别框绘制 + YOLO 检测 + YOLO 数据集导出 */
const { createApp } = Vue;

const CLS_COLORS = ['#4f8cff', '#3fb950', '#f85149', '#d29922', '#bc8cff',
  '#ff7b72', '#7ee787', '#ffa657', '#58a6ff', '#39c5cf'];

const app = {
  data() {
    return {
      folder: '',
      recentFolders: [],
      images: [],
      filter: 'all',
      scope: 'filtered',
      selectedPath: null,
      selPaths: [],
      selAnchor: null,
      tags: [],
      scores: {},
      tagInput: '',
      autoSave: true,
      pendingTagLayout: null,  // 'comma'：打标结果下次保存强制逗号，保存后清空
      dirty: false,
      // 打标器（WD14）
      models: [],
      model: '',
      provider: '',
      taggerLoaded: false,
      recognizing: false,
      oneClicking: false,
      jobDone: 0,
      jobTotal: 0,
      genTh: 0.35,
      charTh: 0.85,
      excludeRating: true,
      replaceUnderscores: true,
      triggerWords: '',
      triggerPos: 'front',
      policy: 'fill_empty',
      // 识别框 / YOLO 检测
      bboxMode: false,
      boxes: [],
      classes: [],
      currentCls: 0,
      newCls: '',
      selectedBox: -1,
      bboxDirty: false,
      detModels: [],
      detModel: '',
      detConf: 0.25,
      detPolicy: 'fill_empty',
      // AI 定位引导描述（GGUF 粗框）
      vlSaveBbox: false,
      vlBusy: false,
      aiBoxes: [],   // 当前图最近一次 AI 定位框（仅叠加显示；是否落 bbox.json 由 vlSaveBbox 决定）
      aiBoxCache: {}, // 路径 → AI 定位框（本次会话内切换图片时恢复显示）
      exportIncludeVl: false,
      zoom: 1,
      pan: { x: 0, y: 0 },
      drag: null,
      // 批量任务
      job: null,
      jobId: null,
      pollTimer: null,
      showPreview: false,
      previews: [],
      previewTotal: 0,
      lastBatchPaths: [],
      lastBatchType: 'tagger',
      pollBusy: false,
      batchStarting: false,
      // WD14 审阅结果按页读取，勾选与删标签状态跨页保存
      showReview: false,
      reviewJobId: null,
      reviewRows: [],
      reviewTotal: 0,
      reviewPage: 1,
      reviewPageSize: 20,
      reviewSelected: {},
      reviewRemoved: {},
      reviewOutcomes: {},
      reviewSummary: null,
      reviewPolicy: 'fill_empty',
      reviewModel: '',
      reviewLoading: false,
      reviewApplying: false,
      reviewError: '',
      reviewRequest: 0,
      // M3：标签筛选 / 批量编辑 / 统计
      allTags: {},
      tagSplit: 'comma',       // comma（逗号标签）| paragraph（整段自然语言）
      splitModes: {},          // 文件夹 → 分割方式（来自 config）
      tagFormat: 'auto',       // auto（有 .caption 就用）| txt | caption
      formatModes: {},         // 文件夹 → 标注存储格式（来自 config）
      scannedFolder: '',       // /api/scan 返回的真实文件夹路径
      tagFilterQuery: '',
      tagFilterMode: 'any',
      showSummary: false,
      summary: [],
      statsTag: '',
      // 重复与损坏检查（全屏页）
      showChecker: false,
      checkRunning: false,
      checkJobId: null,
      checkPollTimer: null,
      checkDone: 0,
      checkTotal: 0,
      checkThreshold: 6,
      checkResult: null,
      checkTab: 'dup',
      checkKeep: {},
      checkCorruptSel: {},
      checkError: '',
      checkDeleting: false,
      checkPollBusy: false,
      summaryZh: {},
      summaryTranslating: false,
      summaryTrDone: 0,
      summaryTrTotal: 0,
      // 批量标签编辑子页签：搜索与替换 / 移除 / 常见标签（直接写入，不备份）
      batchSubTab: 'replace',
      batchSearch: '',
      batchReplaceText: '',
      batchRegex: false,
      batchWhere: 'each',
      batchSelTags: '',
      batchRemoveMode: 'exact',
      batchRemoveValue: '',
      batchEdited: '',
      batchPutFirst: false,
      // M4：翻译
      trProvider: 'dict',
      trMode: 'append',
      zhMap: {},
      zhCache: {},
      tagTranslating: false,
      dictEntries: 0,
      msKey: '',
      // M5：视觉描述 / 模型管理
      ggufStatus: {},
      capStatus: {},
      ggufStarting: false,
      ggufStopping: false,
      ggufExtraPath: '',   // 模型管理里待添加的额外模型路径
      ggufPicking: false,  // 系统文件夹选择框打开中
      ggufCtx: 8192,
      ggufNgl: 99,        // GPU 卸载层数（-ngl，99=全部卸载；0=纯 CPU）
      ggufThreads: 0,     // CPU 线程数（-t，0=自动）
      ggufSelected: '',   // 模型管理下拉框当前选中的 GGUF 模型
      showModels: false,
      descEngine: 'gguf',
      descPrompt: '',
      descPolicy: 'fill_empty',
      descThink: true,   // GGUF 描述思考模式（更详细，较慢）
      descResult: '',
      vlLocate: true,     // 描述前是否先生成 bbox（关闭则直接描述，更快）
      descDirectWrite: true, // 批量描述边生成边写入（跳过预览，避免应用时重跑模型）
      vlPrompt: '',       // 自定义输出 bbox 的定位提示词（空=内置默认）
      vlPromptDefault: '',
      vlPromptEdit: '',
      showVlPrompt: false,
      // 内部
      panelTab: 'tags',
      busy: false,
      toasts: [],
      toastSeq: 1,
      saveTimer: null,
      saveBboxTimer: null,
      cfgTimer: null,
      confirmBox: null,
    };
  },

  computed: {
    counts() {
      const tagged = this.images.filter(i => i.has_tag).length;
      return { all: this.images.length, tagged, untagged: this.images.length - tagged };
    },
    selSet() {
      return new Set(this.selPaths);
    },
    selectedCount() {
      return this.selPaths.length;
    },
    commonTags() {
      // 范围内所有图片共有标签（按第一张图的顺序）；无 txt 的图视为空集
      const paths = this.batchPaths();
      if (!paths.length) return [];
      let acc = null;
      for (const p of paths) {
        const tags = this.allTags[p] || [];
        if (acc === null) { acc = [...tags]; continue; }
        acc = acc.filter(t => tags.includes(t));
        if (!acc.length) break;
      }
      return acc || [];
    },
    statsMatches() {
      if (!this.statsTag) return [];
      return this.images.filter(i => (this.allTags[i.path] || []).includes(this.statsTag));
    },
    filteredImages() {
      let list = this.images;
      if (this.filter === 'tagged') list = list.filter(i => i.has_tag);
      else if (this.filter === 'untagged') list = list.filter(i => !i.has_tag);
      else if (this.filter === 'selected') list = list.filter(i => this.selSet.has(i.path));
      const q = this.tagFilterQuery;
      if (!q) return list;
      if (this.tagFilterMode === 'regex') {
        let rx;
        try { rx = new RegExp(q, 'i'); } catch (e) { return list; }
        return list.filter(i => (this.allTags[i.path] || []).some(t => rx.test(t)));
      }
      const terms = q.split(/[,，]/).map(s => s.trim().toLowerCase()).filter(Boolean);
      if (!terms.length) return list;
      return list.filter(i => {
        const tags = (this.allTags[i.path] || []).map(t => t.toLowerCase());
        if (this.tagFilterMode === 'any') return terms.some(t => tags.includes(t));
        if (this.tagFilterMode === 'all') return terms.every(t => tags.includes(t));
        return !terms.some(t => tags.includes(t));  // none
      });
    },
    imageUrl() {
      return this.selectedPath
        ? '/api/image?path=' + encodeURIComponent(this.selectedPath) : '';
    },
    imgwrapStyle() {
      return { transform: `translate(${this.pan.x}px, ${this.pan.y}px) scale(${this.zoom})` };
    },
    progressPct() {
      if (!this.job || !this.job.total) return 0;
      return Math.round(this.job.done / this.job.total * 100);
    },
    ggufPct() {
      return Math.floor(this.ggufStatus.progress || 0);
    },
    ggufSelectedModel() {
      return (this.ggufStatus.models || []).find(m => m.name === this.ggufSelected) || null;
    },
    ggufNoVision() {
      return this.ggufStatus.state === 'ready' && this.ggufStatus.has_mmproj === false;
    },
    ggufNoVisionMsg() {
      return `当前 GGUF 模型「${this.ggufStatus.model || ''}」不支持图片输入（缺少 mmproj），`
        + '请在模型管理切换带「含视觉」标记的模型';
    },
    ggufLoadHint() {
      const s = this.ggufStatus;
      const used = s.elapsed != null ? `已用 ${Math.floor(s.elapsed)} 秒` : '';
      if (s.slow) return `${used}，比平时慢（首次读取或磁盘较忙时会这样），仍在加载`;
      if (s.eta != null) return `${used} · 预计还需 ${Math.max(1, Math.ceil(s.eta))} 秒`;
      return used;
    },
    statusText() {
      const sel = this.selectedPath ? '　当前：' + this.selectedPath.split(/[\\/]/).pop() : '';
      return `${this.folder || '未打开文件夹'} — 筛选 ${this.filteredImages.length} / 共 ${this.images.length} 张${sel}`;
    },
    jobStatusText() {
      return { done: '完成', error: '失败', cancelled: '已取消' }[this.job?.status] || '';
    },
    reviewPageCount() {
      return Math.max(1, Math.ceil(this.reviewTotal / this.reviewPageSize));
    },
    reviewSelectedCount() {
      return Object.values(this.reviewSelected).filter(Boolean).length;
    },
    reviewPolicyText() {
      return { fill_empty: '仅写入未打标', append: '追加到原文末尾（空一行）', overwrite: '完全覆盖' }[this.reviewPolicy] || this.reviewPolicy;
    },
    taskRunning() {
      return this.batchStarting || this.job?.status === 'running';
    },
    tagStoreLabel() {
      return { auto: '自动识别格式', txt: '同名 txt', caption: '同名 .caption' }[this.tagFormat] || '自动识别格式';
    },
    checkDupDeleteCount() {
      if (!this.checkResult) return 0;
      let n = 0;
      (this.checkResult.groups || []).forEach((g, gi) => {
        const keep = this.checkKeep[gi];
        if (keep === null) return;
        n += (g.items || []).filter(it => it.path !== keep).length;
      });
      return n;
    },
    checkCorruptSelectedCount() {
      return Object.values(this.checkCorruptSel).filter(Boolean).length;
    },
    checkDeletePaths() {
      const paths = [];
      if (!this.checkResult) return paths;
      (this.checkResult.groups || []).forEach((g, gi) => {
        const keep = this.checkKeep[gi];
        if (keep === null) return;
        for (const it of g.items || []) {
          if (it.path !== keep) paths.push(it.path);
        }
      });
      for (const c of this.checkResult.corrupted || []) {
        if (this.checkCorruptSel[c.path]) paths.push(c.path);
      }
      return paths;
    },
  },

  watch: {
    model() { this.saveCfgSoon(); },
    genTh() { this.saveCfgSoon(); },
    charTh() { this.saveCfgSoon(); },
    excludeRating() { this.saveCfgSoon(); },
    replaceUnderscores() { this.saveCfgSoon(); },
    triggerWords() { this.saveCfgSoon(); },
    triggerPos() { this.saveCfgSoon(); },
    detModel() { this.saveCfgSoon(); },
    detConf() { this.saveCfgSoon(); },
    vlSaveBbox() { this.saveCfgSoon(); },
    vlLocate(v) {
      this.saveCfgSoon();
      if (!v) {
        this.aiBoxes = [];
      } else {
        this.aiBoxes = this.aiBoxCache[this.selectedPath] || [];
      }
      this.$nextTick(() => this.renderCanvas());
    },
    exportIncludeVl() { this.saveCfgSoon(); },
    trProvider() { this.saveCfgSoon(); },
    trMode() { this.saveCfgSoon(); },
    msKey() { this.saveCfgSoon(); },
    descEngine() { this.saveCfgSoon(); },
    descPrompt() { this.saveCfgSoon(); },
    descPolicy() { this.saveCfgSoon(); },
    descThink() { this.saveCfgSoon(); },
    descDirectWrite() { this.saveCfgSoon(); },
    ggufCtx() { this.saveCfgSoon(); },
    ggufNgl() { this.saveCfgSoon(); },
    ggufThreads() { this.saveCfgSoon(); },
  },

  methods: {
    // ---- 基础设施 ----
    toast(msg, type = 'ok') {
      const id = this.toastSeq++;
      this.toasts.push({ id, msg, type });
      setTimeout(() => { this.toasts = this.toasts.filter(t => t.id !== id); }, 3800);
    },
    async req(path, opts = {}) {
      const r = await fetch(path, opts);
      if (!r.ok) {
        let msg = 'HTTP ' + r.status;
        try { const j = await r.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail || j); } catch (e) { /* keep */ }
        throw new Error(msg);
      }
      return r.json();
    },
    async post(path, body) {
      return this.req(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
    },
    // 应用内确认框（替代原生 confirm：原生弹窗可能被浏览器"阻止更多对话框"拦截导致静默失败）
    askConfirm(msg, fn) {
      this.confirmBox = { msg, fn };
    },
    confirmYes() {
      const fn = this.confirmBox && this.confirmBox.fn;
      this.confirmBox = null;
      if (fn) fn();
    },
    confirmNo() {
      this.confirmBox = null;
    },
    saveCfgSoon() {
      clearTimeout(this.cfgTimer);
      this.cfgTimer = setTimeout(() => {
        this.post('/api/config', {
          patch: {
            tagger: {
              model: this.model,
              general_threshold: this.genTh,
              character_threshold: this.charTh,
              exclude_rating: this.excludeRating,
              keep_underscores: !this.replaceUnderscores,
              replace_underscores: this.replaceUnderscores,
              trigger_words: this.triggerWords,
              trigger_pos: this.triggerPos,
            },
            detector: { model: this.detModel, conf: this.detConf,
                        vl_save_bbox: this.vlSaveBbox,
                        export_include_vl: this.exportIncludeVl },
            translator: { provider: this.trProvider, tr_mode: this.trMode, ms_key: this.msKey },
            describe: { engine: this.descEngine, prompt: this.descPrompt,
                        policy: this.descPolicy, thinking: this.descThink,
                        vl_prompt: this.vlPrompt, vl_locate: this.vlLocate,
                        direct_write: this.descDirectWrite },
            gguf: { ctx: Math.max(512, Math.min(131072, Number(this.ggufCtx) || 8192)),
                    n_gpu_layers: Math.max(0, Math.min(999, Number(this.ggufNgl) || 0)),
                    threads: Math.max(0, Math.min(64, Number(this.ggufThreads) || 0)) },
          },
        }).catch(() => {});
      }, 500);
    },

    // ---- 图片库 ----
    thumbUrl(it) {
      return '/api/thumb?path=' + encodeURIComponent(it.path) + '&size=256';
    },
    previewBoxStyle(b, i) {
      return {
        left: ((b.x - b.w / 2) * 100) + '%',
        top: ((b.y - b.h / 2) * 100) + '%',
        width: (b.w * 100) + '%',
        height: (b.h * 100) + '%',
        borderColor: this.clsColor(i),
      };
    },
    thumbClick(it, e) {
      // 普通点击=查看；Ctrl/Cmd=切换选中；Shift=从上次点击处范围选
      if (e.ctrlKey || e.metaKey) { e.preventDefault(); this.toggleSel(it); return; }
      if (e.shiftKey) { e.preventDefault(); this.rangeSel(it); return; }
      this.selAnchor = it.path;
      this.select(it);
    },
    toggleSel(it) {
      this.selAnchor = it.path;
      const i = this.selPaths.indexOf(it.path);
      if (i >= 0) this.selPaths.splice(i, 1);
      else this.selPaths.push(it.path);
      if (!this.selPaths.length && this.filter === 'selected') this.filter = 'all';
    },
    rangeSel(it) {
      const order = this.filteredImages.map(i => i.path);
      const a = order.indexOf(this.selAnchor ?? it.path);
      const b = order.indexOf(it.path);
      if (a < 0 || b < 0) { this.toggleSel(it); return; }
      const [lo, hi] = a <= b ? [a, b] : [b, a];
      const set = this.selSet;
      for (let i = lo; i <= hi; i++) {
        if (!set.has(order[i])) this.selPaths.push(order[i]);
      }
    },
    selectAllFiltered() {
      const set = this.selSet;
      for (const it of this.filteredImages) {
        if (!set.has(it.path)) this.selPaths.push(it.path);
      }
    },
    clearSelection() {
      this.selPaths = [];
      if (this.filter === 'selected') this.filter = 'all';
    },
    async openFolder() {
      if (!this.folder) { this.toast('请输入文件夹路径', 'err'); return; }
      let restore = null;
      try { restore = localStorage.getItem('tagger.lastImage'); } catch (e) { /* ignore */ }
      this.busy = true;
      try {
        const d = await this.req('/api/scan?path=' + encodeURIComponent(this.folder));
        this.images = d.items;
        this.scannedFolder = d.folder;
        this.tagSplit = this.splitModeFor(d.folder);
        this.tagFormat = this.formatModeFor(d.folder);
        const alive = new Set(d.items.map(i => i.path));
        this.selPaths = this.selPaths.filter(p => alive.has(p));
        this.recentFolders = (await this.req('/api/config')).recent_folders || [];
        this.selectedPath = null;
        this.tags = [];
        this.scores = {};
        this.boxes = [];
        this.classes = [];
        this.dirty = false;
        this.bboxDirty = false;
        await this.loadAllTags();
        const last = restore ? d.items.find(i => i.path === restore) : null;
        if (last) await this.select(last);   // 刷新后恢复上次查看的图片
        this.toast(`已打开：${d.folder}（${d.total} 张图片）`);
      } catch (e) {
        this.toast(e.message, 'err');
      } finally {
        this.busy = false;
      }
    },
    async loadAllTags() {
      try {
        const d = await this.req('/api/all_tags?path=' + encodeURIComponent(this.folder));
        this.allTags = d.tags || {};
      } catch (e) {
        this.allTags = {};
      }
    },
    splitModeFor(folder) {
      const key = (folder || '').toLowerCase();
      const hit = Object.keys(this.splitModes).find(k => k.toLowerCase() === key);
      return hit ? (this.splitModes[hit] || 'comma') : 'comma';
    },
    formatModeFor(folder) {
      const key = (folder || '').toLowerCase();
      const hit = Object.keys(this.formatModes).find(k => k.toLowerCase() === key);
      return hit ? (this.formatModes[hit] || 'auto') : 'auto';
    },
    openRecent(e) {
      const f = e.target.value;
      e.target.value = '';   // 选完恢复显示“最近...”，避免窄下拉框里显示一长串路径
      if (!f) return;
      this.folder = f;
      this.openFolder();
    },
    async openInExplorer() {
      if (!this.folder) { this.toast('请输入文件夹路径', 'err'); return; }
      try {
        await this.post('/api/open_folder', { path: this.folder });
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    async select(it) {
      if (this.dirty && this.autoSave) await this.saveNow(true);
      if (this.bboxDirty && this.autoSave) await this.saveBboxesNow(true);
      this.selectedPath = it.path;
      this.aiBoxes = this.vlLocate ? (this.aiBoxCache[it.path] || []) : [];
      try { localStorage.setItem('tagger.lastImage', it.path); } catch (e) { /* ignore */ }
      this.selectedBox = -1;
      this.drag = null;
      this.zoom = 1;
      this.pan = { x: 0, y: 0 };
      this.zhMap = {};
      try {
        const d = await this.req('/api/tags?path=' + encodeURIComponent(it.path));
        this.tags = d.tags || [];
        this.scores = {};
        this.dirty = false;
        this.zhMap = this.zhFor(this.tags);   // 恢复已缓存的中文译文
      } catch (e) {
        this.toast('读取标签失败：' + e.message, 'err');
      }
      try {
        const d = await this.req('/api/bbox?path=' + encodeURIComponent(it.path));
        this.classes = (d.data && d.data.classes) || [];
        this.boxes = (d.data && d.data.boxes) || [];
        this.bboxDirty = false;
        if (this.currentCls >= this.classes.length) this.currentCls = 0;
        this.$nextTick(() => this.renderCanvas());
      } catch (e) {
        this.classes = [];
        this.boxes = [];
        this.bboxDirty = false;
      }
    },

    // ---- 标签编辑 ----
    touch() {
      this.dirty = true;
      this.scheduleSave();
    },
    scheduleSave() {
      clearTimeout(this.saveTimer);
      if (this.autoSave) this.saveTimer = setTimeout(() => this.saveNow(), 700);
    },
    addFromInput() {
      const raw = this.tagInput.trim();
      if (!raw) return;
      // 整段模式：整个输入作为一段；逗号模式：按逗号拆成标签
      const parts = this.tagSplit === 'paragraph'
        ? [raw]
        : raw.split(/[,，]/).map(s => s.trim()).filter(Boolean);
      if (!parts.length) return;
      for (const p of parts) {
        if (this.tags.includes(p)) continue;
        this.tags.push(p);
        if (this.zhCache[p]) this.zhMap[p] = this.zhCache[p];  // 已有译文直接显示
      }
      this.tagInput = '';
      this.touch();
    },
    onTagInputKeydown(e) {
      if (e.key === 'Backspace' && !this.tagInput && this.tags.length) {
        this.tags.pop();
        this.touch();
      }
    },
    removeTag(i) {
      this.tags.splice(i, 1);
      this.touch();
    },
    async saveNow(silent = false) {
      clearTimeout(this.saveTimer);
      if (!this.selectedPath || !this.dirty) return;
      try {
        const body = { path: this.selectedPath, tags: [...this.tags] };
        if (this.pendingTagLayout) body.layout = this.pendingTagLayout;
        await this.post('/api/tags', body);
        this.pendingTagLayout = null;
        this.dirty = false;
        const it = this.images.find(x => x.path === this.selectedPath);
        if (it) it.has_tag = true;
        if (!silent) this.toast('已保存');
      } catch (e) {
        this.toast('保存失败：' + e.message, 'err');
      }
    },
    copyTags() {
      const text = this.tagSplit === 'paragraph' ? this.tags.join('\n\n') : this.tags.join(', ');
      if (!text) return;
      navigator.clipboard.writeText(text)
        .then(() => this.toast('已复制到剪贴板'))
        .catch(() => this.toast('复制失败（浏览器限制）', 'err'));
    },
    async changeTagSplit() {
      const mode = this.tagSplit;
      if (this.dirty) {
        await this.saveNow(true);   // 先用旧模式把当前内容落盘
        if (this.dirty) { this.toast('当前标签保存失败，已取消切换', 'err'); return; }
      }
      const folder = this.scannedFolder || this.folder;
      if (!folder) { this.toast('请先打开文件夹', 'err'); return; }
      try {
        await this.post('/api/config', {
          patch: { tags: { split_by_folder: { [folder]: mode } } },
        });
        this.splitModes = { ...this.splitModes, [folder]: mode };
      } catch (e) {
        this.toast(e.message, 'err');
        return;
      }
      const it = this.images.find(i => i.path === this.selectedPath);
      if (it) await this.select(it);   // 按新模式重新解析当前图
      await this.loadAllTags();
      this.toast(mode === 'paragraph'
        ? '已切换为整段模式：该文件夹不再按逗号分割'
        : '已切换为逗号分割模式');
    },
    async changeTagFormat() {
      const mode = this.tagFormat;
      if (this.dirty) {
        await this.saveNow(true);   // 先用旧格式把当前内容落盘
        if (this.dirty) { this.toast('当前标签保存失败，已取消切换', 'err'); return; }
      }
      const folder = this.scannedFolder || this.folder;
      if (!folder) { this.toast('请先打开文件夹', 'err'); return; }
      try {
        await this.post('/api/config', {
          patch: { tags: { format_by_folder: { [folder]: mode } } },
        });
        this.formatModes = { ...this.formatModes, [folder]: mode };
      } catch (e) {
        this.toast(e.message, 'err');
        return;
      }
      try {
        const d = await this.req('/api/scan?path=' + encodeURIComponent(folder));
        this.images = d.items;   // 重新判定每张图的 has_tag
      } catch (e) { /* 保留旧列表 */ }
      const it = this.images.find(i => i.path === this.selectedPath);
      if (it) await this.select(it);
      await this.loadAllTags();
      const label = mode === 'caption' ? '同名 .caption（每张图一个文件）'
        : mode === 'txt' ? '同名 txt（每张图一个文件）'
        : '自动识别（有 .caption 就用它，否则用 txt）';
      this.toast(`已切换为 ${label}；不会自动迁移另一种格式里的已有标注`);
    },
    async translateTagsGGUF() {
      if (this.tagTranslating) return;
      if (!this.tags.length) { this.toast('当前没有标签', 'err'); return; }
      if (!this.ggufStatus.ready) {
        this.toast('GGUF 模型未就绪，请先在「模型管理」加载', 'err');
        return;
      }
      this.tagTranslating = true;
      const todo = [...this.tags];
      const map = {};
      try {
        // 分批翻译，避免一次超过模型上下文；每批完成立即刷新 chip 上的中文
        const CHUNK = 40;
        for (let i = 0; i < todo.length; i += CHUNK) {
          const part = todo.slice(i, i + CHUNK);
          const d = await this.post('/api/translate/texts', { texts: part, provider: 'llm' });
          (d.zh || []).forEach((z, j) => { if (z) map[part[j]] = z; });
          this.zhMap = { ...map };
          this.rememberZh(map);   // 每批落盘，刷新或切图后可恢复
        }
        const miss = todo.filter(t => !map[t]).length;
        this.toast(miss ? `翻译完成，${miss} 个标签未返回译文` : `已翻译 ${todo.length} 个标签`,
          miss ? 'err' : 'ok');
      } catch (e) {
        this.toast(e.message, 'err');
      } finally {
        this.tagTranslating = false;
      }
    },

    // ---- WD14 自动打标 ----
    async loadConfig() {
      try {
        const c = await this.req('/api/config');
        this.folder = c.last_folder || '';
        this.recentFolders = c.recent_folders || [];
        const t = c.tagger || {};
        if (t.model) this.model = t.model;
        if (t.general_threshold != null) this.genTh = t.general_threshold;
        if (t.character_threshold != null) this.charTh = t.character_threshold;
        if (t.exclude_rating != null) this.excludeRating = t.exclude_rating;
        if (t.replace_underscores != null) this.replaceUnderscores = t.replace_underscores;
        if (t.trigger_words != null) this.triggerWords = t.trigger_words;
        if (t.trigger_pos) this.triggerPos = t.trigger_pos;
        const d = c.detector || {};
        if (d.model) this.detModel = d.model;
        if (d.conf != null) this.detConf = d.conf;
        if (d.vl_save_bbox != null) this.vlSaveBbox = !!d.vl_save_bbox;
        if (d.export_include_vl != null) this.exportIncludeVl = !!d.export_include_vl;
        const tr = c.translator || {};
        if (tr.provider) this.trProvider = tr.provider;
        if (tr.tr_mode) this.trMode = tr.tr_mode;
        if (tr.ms_key) this.msKey = tr.ms_key;
        const ds = c.describe || {};
        if (ds.engine) this.descEngine = ds.engine;
        if (ds.prompt) this.descPrompt = ds.prompt;
        if (ds.policy) this.descPolicy = ds.policy;
        if (ds.thinking != null) this.descThink = !!ds.thinking;
        if (ds.vl_prompt != null) this.vlPrompt = ds.vl_prompt || '';
        if (ds.vl_locate != null) this.vlLocate = !!ds.vl_locate;
        if (ds.direct_write != null) this.descDirectWrite = !!ds.direct_write;
        const g = c.gguf || {};
        if (g.ctx != null) this.ggufCtx = g.ctx;
        if (g.n_gpu_layers != null) this.ggufNgl = g.n_gpu_layers;
        if (g.threads != null) this.ggufThreads = g.threads;
        this.splitModes = (c.tags && c.tags.split_by_folder) || {};
        this.formatModes = (c.tags && c.tags.format_by_folder) || {};
      } catch (e) { /* 首次运行无配置 */ }
    },
    async loadTagger() {
      try {
        const s = await this.req('/api/tagger/status');
        this.models = s.models;
        if (!this.model && s.models.length) this.model = s.models[0];
        if (s.loaded) { this.provider = s.provider; this.taggerLoaded = true; }
      } catch (e) { /* ignore */ }
    },
    async warmModel() {
      if (!this.model) { this.toast('没有可用模型，请先下载', 'err'); return; }
      this.toast('模型加载中...');
      try {
        const s = await this.post('/api/tagger/load', { model: this.model });
        this.provider = s.provider;
        this.taggerLoaded = true;
        this.toast(`模型已加载（推理后端：${s.provider}）`);
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    taggerPayload() {
      return {
        model: this.model,
        general_threshold: this.genTh,
        character_threshold: this.charTh,
        exclude_rating: this.excludeRating,
        keep_underscores: !this.replaceUnderscores,
        trigger_words: this.parseTagsInput(this.triggerWords),
        trigger_pos: this.triggerPos,
      };
    },
    async recognizeOne() {
      if (!this.selectedPath) { this.toast('请先点击左侧缩略图选择图片', 'err'); return; }
      if (this.recognizing) return;
      this.recognizing = true;
      this.toast('识别中（首次需加载模型，几秒钟）...');
      try {
        const d = await this.post('/api/tagger/one',
          { path: this.selectedPath, ...this.taggerPayload() });
        this.provider = d.provider;
        this.taggerLoaded = true;
        let added = 0;
        for (const t of d.tags) {
          this.scores[t.name] = t.score;
          if (!this.tags.includes(t.name)) { this.tags.push(t.name); added++; }
        }
        if (this.triggerPos === 'front') {
          // 置顶：把触发词移到标签列表最前
          const trg = this.parseTagsInput(this.triggerWords);
          this.tags = [...trg.filter(t => this.tags.includes(t)),
                       ...this.tags.filter(t => !trg.includes(t))];
        }
        this.dirty = true;
        this.pendingTagLayout = 'comma';   // 打标结果固定逗号分隔，不跟随编辑面板分割方式
        this.scheduleSave();
        this.panelTab = 'tags';  // 跳到标签页签查看识别结果
        this.toast(`识别完成：新增 ${added} 个标签（后端 ${d.provider}）`);
      } catch (e) {
        this.toast(e.message, 'err');
      } finally {
        this.recognizing = false;
      }
    },
    batchPaths() {
      let list;
      if (this.scope === 'filtered') list = this.filteredImages;
      else if (this.scope === 'untagged') list = this.filteredImages.filter(i => !i.has_tag);
      else if (this.scope === 'selected') list = this.images.filter(i => this.selSet.has(i.path));
      else list = this.images;
      return list.map(i => i.path);
    },
    parseTagsInput(text) {
      return String(text).split(/[,，]/).map(s => s.trim()).filter(Boolean);
    },

    // ---- M3：批量标签编辑 / 统计（dataset-tag-editor 风格，直接写入不备份） ----
    runBatchEdit(op, body, label) {
      const paths = this.batchPaths();
      if (!paths.length) { this.toast('范围内没有图片', 'err'); return; }
      this.askConfirm(
        `${label}：将直接写入 ${paths.length} 张图片的标签（不创建备份、无法撤销），确认？`,
        async () => {
          try {
            const d = await this.post('/api/tags/batch_edit', { op, paths, ...body });
            this.toast(`${label}完成：更新 ${d.changed} / ${d.affected} 张`);
            const cur = this.selectedPath;
            await this.openFolder();
            if (cur) {
              const it = this.images.find(x => x.path === cur);
              if (it) this.select(it);
            }
          } catch (e) {
            this.toast(e.message, 'err');
          }
        });
    },
    applyReplace() {
      const search = this.batchSearch;
      if (!search) { this.toast('搜索文本为空', 'err'); return; }
      if (this.batchRegex) {
        try { new RegExp(search); } catch (e) { this.toast('正则无效：' + e.message, 'err'); return; }
      }
      const selectedTags = this.parseTagsInput(this.batchSelTags);
      if (this.batchWhere === 'selected' && !selectedTags.length) {
        this.toast('请填写「选中的标签」', 'err'); return;
      }
      this.runBatchEdit('replace', {
        search, replace: this.batchReplaceText, use_regex: this.batchRegex,
        where: this.batchWhere, selected_tags: selectedTags,
      }, '搜索与替换');
    },
    applyRemove() {
      if (!this.batchRemoveValue) { this.toast('移除内容为空', 'err'); return; }
      if (this.batchRemoveMode === 'regex') {
        try { new RegExp(this.batchRemoveValue); }
        catch (e) { this.toast('正则无效：' + e.message, 'err'); return; }
      }
      this.runBatchEdit('remove', {
        remove_mode: this.batchRemoveMode, value: this.batchRemoveValue,
      }, '移除标签');
    },
    applyCommon() {
      const edited = this.parseTagsInput(this.batchEdited);
      if (!this.commonTags.length && !edited.length) {
        this.toast('没有要修改的内容（范围内无共有标签，编辑框也为空）', 'err'); return;
      }
      this.runBatchEdit('common', {
        common: [...this.commonTags], edited, put_first: this.batchPutFirst,
      }, '常见标签编辑');
    },
    undoBatchOp() {
      this.askConfirm('撤销最近一次批量标签操作（恢复所有受影响文件的原始内容）？',
        () => this._doUndoBatchOp());
    },
    async _doUndoBatchOp() {
      try {
        const d = await this.post('/api/tags/undo', {});
        this.toast(`已撤销：恢复 ${d.restored} 张图片的标签`);
        await this.openFolder();
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    async cleanupTxt() {
      if (!this.folder) { this.toast('请先打开文件夹', 'err'); return; }
      try {
        const d = await this.post('/api/tags/cleanup_txt', { folder: this.folder, dry_run: true });
        if (!d.count) { this.toast('当前文件夹没有可清理的标注（同名 txt / .caption）'); return; }
        const parts = [];
        if (d.txt_count) parts.push(`${d.txt_count} 个同名 txt`);
        if (d.caption_count) parts.push(`${d.caption_count} 个同名 .caption`);
        this.askConfirm(
          `将删除${parts.join(' 与 ')}（含空文件），且无法撤销。确认清理？`,
          () => this._doCleanupTxt());
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    async _doCleanupTxt() {
      try {
        const d = await this.post('/api/tags/cleanup_txt', { folder: this.folder });
        this.images.forEach(i => { i.has_tag = false; });
        this.allTags = {};
        this.tags = [];
        this.scores = {};
        this.dirty = false;
        const failed = (d.errors || []).length;
        this.toast(`已清理 ${d.deleted} 项标注` + (failed ? `，失败 ${failed} 项` : ''),
                   failed ? 'err' : 'ok');
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    // ---- 重复与损坏检查 ----
    fmtBytes(n) {
      n = Number(n) || 0;
      if (n < 1024) return `${n} B`;
      if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
      if (n < 1024 ** 3) return `${(n / 1024 / 1024).toFixed(2)} MB`;
      return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
    },
    async openChecker() {
      if (!this.folder) { this.toast('请先打开文件夹', 'err'); return; }
      if (!this.images.length) { this.toast('当前文件夹没有图片', 'err'); return; }
      this.showChecker = true;
      this.checkTab = 'dup';
      await this.runCheck();
    },
    closeChecker() {
      if (this.checkRunning && this.checkJobId) {
        this.post('/api/job/' + this.checkJobId + '/cancel', {}).catch(() => {});
      }
      clearInterval(this.checkPollTimer);
      this.checkPollTimer = null;
      this.checkRunning = false;
      this.checkJobId = null;
      this.showChecker = false;
    },
    async runCheck() {
      if (this.checkRunning || !this.folder) return;
      clearInterval(this.checkPollTimer);
      this.checkPollTimer = null;
      this.checkRunning = true;
      this.checkError = '';
      this.checkResult = null;
      this.checkKeep = {};
      this.checkCorruptSel = {};
      this.checkDone = 0;
      this.checkTotal = 0;
      try {
        const d = await this.post('/api/library/check',
          { folder: this.folder, threshold: this.checkThreshold });
        this.checkJobId = d.job_id;
        this.checkTotal = d.total || 0;
        this.checkPollTimer = setInterval(() => this._pollCheck(), 500);
      } catch (e) {
        this.checkRunning = false;
        this.checkError = e.message;
        this.toast(e.message, 'err');
      }
    },
    async _pollCheck() {
      const id = this.checkJobId;
      if (!id || this.checkPollBusy) return;
      this.checkPollBusy = true;
      try {
        const j = await this.req('/api/job/' + id);
        if (id !== this.checkJobId) return;
        this.checkDone = j.done || 0;
        this.checkTotal = j.total || 0;
        if (j.status === 'running') return;
        clearInterval(this.checkPollTimer);
        this.checkPollTimer = null;
        this.checkRunning = false;
        if (j.status === 'error') {
          this.checkError = j.message || '检查失败';
          return;
        }
        const r = j.result || { groups: [], corrupted: [], total: 0 };
        const keep = {};
        (r.groups || []).forEach((g, gi) => {
          keep[gi] = g.items && g.items.length ? g.items[0].path : null;
        });
        this.checkKeep = keep;
        this.checkResult = r;
        if (!(r.groups || []).length && (r.corrupted || []).length) this.checkTab = 'corrupt';
        const groups = (r.groups || []).length;
        const bad = (r.corrupted || []).length;
        this.toast(`检查完成：${groups} 组重复/相似，${bad} 张损坏`, bad ? 'err' : 'ok');
      } catch (e) {
        clearInterval(this.checkPollTimer);
        this.checkPollTimer = null;
        this.checkRunning = false;
        this.checkError = '进度查询失败：' + e.message;
      } finally {
        this.checkPollBusy = false;
      }
    },
    setCheckKeep(gi, path) {
      this.checkKeep = { ...this.checkKeep, [gi]: path };
    },
    toggleSkipGroup(gi) {
      const g = this.checkResult && this.checkResult.groups[gi];
      if (!g) return;
      if (this.checkKeep[gi] === null) {
        this.setCheckKeep(gi, g.items[0] ? g.items[0].path : null);
      } else {
        this.setCheckKeep(gi, null);
      }
    },
    toggleCorruptSel(path) {
      this.checkCorruptSel = { ...this.checkCorruptSel, [path]: !this.checkCorruptSel[path] };
    },
    deleteChecked() {
      const paths = this.checkDeletePaths;
      if (!paths.length || this.checkDeleting) return;
      this.askConfirm(
        `将永久删除 ${paths.length} 张图片及其同名 .txt / .caption / .bbox.json（无法撤销）。确认删除？`,
        () => this._doDeleteChecked(paths));
    },
    async _doDeleteChecked(paths) {
      this.checkDeleting = true;
      try {
        const d = await this.post('/api/library/delete', { paths });
        const deleted = d.deleted || [];
        const failed = d.failed || [];
        const gone = new Set(deleted.map(x => x.path));
        if (this.checkResult) {
          const groups = [];
          for (const g of this.checkResult.groups || []) {
            const items = (g.items || []).filter(it => !gone.has(it.path));
            if (items.length >= 2) {
              const saved = items.slice(1).reduce((s, it) => s + (it.size || 0), 0);
              groups.push({ ...g, items, saved_bytes: saved });
            }
          }
          const keep = {};
          groups.forEach((g, gi) => { keep[gi] = g.items[0].path; });
          this.checkKeep = keep;
          const corrupted = (this.checkResult.corrupted || []).filter(c => !gone.has(c.path));
          const total = Math.max(0, (this.checkResult.total || 0) - deleted.length);
          const totalSaved = groups.reduce((s, g) => s + (g.saved_bytes || 0), 0);
          this.checkResult = { ...this.checkResult, groups, corrupted, total, total_saved_bytes: totalSaved };
          const sel = {};
          for (const [k, v] of Object.entries(this.checkCorruptSel)) {
            if (v && !gone.has(k)) sel[k] = true;
          }
          this.checkCorruptSel = sel;
        }
        await this.refreshAfterDelete();
        const errN = failed.length;
        this.toast(`已删除 ${deleted.length} 张图片` + (errN ? `，失败 ${errN} 张：${failed[0].error}` : ''),
                   errN ? 'err' : 'ok');
      } catch (e) {
        this.toast(e.message, 'err');
      } finally {
        this.checkDeleting = false;
      }
    },
    async refreshAfterDelete() {
      if (!this.folder) return;
      try {
        const d = await this.req('/api/scan?path=' + encodeURIComponent(this.folder));
        this.images = d.items;
        this.scannedFolder = d.folder;
        const alive = new Set(d.items.map(i => i.path));
        this.selPaths = this.selPaths.filter(p => alive.has(p));
        if (this.selectedPath && !alive.has(this.selectedPath)) {
          this.selectedPath = null;
          this.tags = [];
          this.scores = {};
          this.boxes = [];
          this.classes = [];
          this.dirty = false;
          this.bboxDirty = false;
        }
        await this.loadAllTags();
      } catch (e) { /* 列表刷新失败不阻塞删除结果 */ }
    },
    async showSummaryModal() {
      try {
        const d = await this.req('/api/tag_summary?path=' + encodeURIComponent(this.folder));
        this.summary = d.summary || [];
        await this.loadAllTags();   // 刷新标签→图片映射，保证左侧缩略图与磁盘一致
        this.summaryZh = this.zhFor(this.summary.map(r => r[0]));  // 恢复缓存译文
        this.statsTag = '';
        this.showSummary = true;
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    selectStatsTag(tag) {
      this.statsTag = this.statsTag === tag ? '' : tag;
    },
    statsOpenImage(it) {
      this.showSummary = false;
      this.panelTab = 'tags';   // 从统计页打开图片时直接回到标签编辑，避免停在别的页签
      this.select(it);
    },
    async translateSummary() {
      if (this.summaryTranslating || !this.summary.length) return;
      if (!this.ggufStatus.ready) {
        this.toast('GGUF 模型未就绪，请先在「模型管理」加载', 'err');
        return;
      }
      const todo = this.summary.map(r => r[0]).filter(t => !this.summaryZh[t]);
      if (!todo.length) { this.toast('当前标签已全部翻译'); return; }
      this.summaryTranslating = true;
      this.summaryTrDone = 0;
      this.summaryTrTotal = todo.length;
      const map = { ...this.summaryZh };
      try {
        // 分批调用，避免一次灌进超出上下文的标签量；每批完成即刷新界面
        const CHUNK = 40;
        for (let i = 0; i < todo.length; i += CHUNK) {
          const part = todo.slice(i, i + CHUNK);
          const d = await this.post('/api/translate/texts', { texts: part, provider: 'llm' });
          (d.zh || []).forEach((z, j) => { if (z) map[part[j]] = z; });
          this.summaryZh = { ...map };
          this.rememberZh(map);
          this.summaryTrDone = Math.min(todo.length, i + part.length);
        }
        const miss = todo.filter(t => !map[t]).length;
        this.toast(miss ? `翻译完成，${miss} 个标签未返回译文` : `已翻译 ${todo.length} 个标签`,
          miss ? 'err' : 'ok');
      } catch (e) {
        this.toast(`翻译中断（已完成 ${this.summaryTrDone}/${todo.length}）：${e.message}`, 'err');
      } finally {
        this.summaryTranslating = false;
      }
    },
    filterByTag(tag) {
      this.tagFilterQuery = tag;
      this.tagFilterMode = 'any';
      this.filter = 'all';
      this.showSummary = false;
      this.toast(`已筛选含「${tag}」的图片：${this.filteredImages.length} 张`);
    },
    removeTagEverywhere(tag) {
      const paths = this.images
        .filter(i => (this.allTags[i.path] || []).includes(tag))
        .map(i => i.path);
      if (!paths.length) { this.toast('没有图片包含该标签', 'err'); return; }
      this.askConfirm(`从 ${paths.length} 张图片中删除标签「${tag}」？（自动备份，可撤销）`,
        () => this._doRemoveTagEverywhere(tag, paths));
    },
    async _doRemoveTagEverywhere(tag, paths) {
      try {
        const d = await this.post('/api/tags/batch_op',
          { paths, op: 'remove', tags: [tag], dry_run: false });
        this.toast(`已从 ${d.affected} 张图片删除「${tag}」`);
        await this.loadAllTags();
        const ds = await this.req('/api/tag_summary?path=' + encodeURIComponent(this.folder));
        this.summary = ds.summary || [];
        if (this.statsTag === tag) this.statsTag = '';
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    runBatch(mode) {
      const paths = this.batchPaths();
      if (!paths.length) { this.toast('没有符合条件的图片', 'err'); return; }
      if (mode === 'apply' && this.policy === 'overwrite') {
        this.askConfirm(
          `将完全覆盖 ${paths.length} 张图片的现有标签（无法撤销），确认？`,
          () => this._startTaggerBatch(paths, mode));
        return;
      }
      this._startTaggerBatch(paths, mode);
    },
    async startBatchTask(url, body) {
      if (this.taskRunning) { this.toast('请先等待当前批量任务完成', 'err'); return null; }
      this.batchStarting = true;
      try {
        const d = await this.post(url, body);
        if (!d.job_id) throw new Error('服务未返回任务编号，请刷新后重试');
        this.jobId = d.job_id;
        this.job = { id: d.job_id, status: 'running', done: 0, total: d.total };
        this.jobDone = 0;
        this.jobTotal = d.total;
        this.startPolling();
        return d;
      } finally {
        this.batchStarting = false;
      }
    },
    async _startTaggerBatch(paths, mode) {
      if (this.taskRunning) return;
      this.lastBatchPaths = paths;
      this.lastBatchType = 'tagger';
      try {
        await this.startBatchTask('/api/tagger/batch',
          { paths, mode, policy: this.policy, ...this.taggerPayload() });
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    oneClickTag() {
      // 一键打标：有未打标图时只处理它们；全部已有标注时改为重新识别并追加到原文末尾
      if (!this.model) { this.toast('没有可用打标模型', 'err'); return; }
      const paths = this.images.filter(i => !i.has_tag).map(i => i.path);
      if (paths.length) {
        this.askConfirm(
          `一键打标：自动识别 ${paths.length} 张图片，并写入${this.tagStoreLabel}。\n` +
          `（已有标注的图片不覆盖；阈值：通用 ${this.genTh.toFixed(2)} / 角色 ${this.charTh.toFixed(2)}）`,
          () => this._startOneClick(paths));
        return;
      }
      const all = this.images.map(i => i.path);
      if (!all.length) { this.toast('当前没有图片', 'err'); return; }
      this.askConfirm(
        `当前 ${all.length} 张图片都已有标注。\n` +
        `是否重新识别并把新标签追加到原文末尾？（保留原内容、空一行分隔，无法撤销）`,
        () => this._startOneClick(all, 'append'));
    },
    async _startOneClick(paths, policy = 'fill_empty') {
      if (this.taskRunning) return;
      this.lastBatchPaths = paths;
      this.lastBatchType = 'tagger';
      this.oneClicking = true;
      try {
        await this.startBatchTask('/api/tagger/batch',
          { paths, mode: 'apply', policy, ...this.taggerPayload() });
      } catch (e) {
        this.oneClicking = false;
        this.toast(e.message, 'err');
      }
    },
    startPolling() {
      this.stopPolling();
      this.pollTimer = setInterval(() => this.poll(), 600);
    },
    stopPolling() {
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    },
    async poll() {
      if (!this.jobId || this.pollBusy) return;
      const id = this.jobId;
      this.pollBusy = true;
      try {
        const j = await this.req('/api/job/' + id);
        if (id !== this.jobId) return;
        this.job = j;
        this.jobDone = j.done;
        this.jobTotal = j.total;
        if (j.status !== 'running') {
          this.stopPolling();
          this.jobId = null;
          await this.onJobDone(j);
        }
      } catch (e) {
        this.stopPolling();
        this.reviewApplying = false;
        this.oneClicking = false;
        if (this.job) this.job.message = '进度查询失败：' + e.message;
        this.toast('进度查询失败，请点击“重试查询”。' + e.message, 'err');
      } finally {
        this.pollBusy = false;
      }
    },
    retryJobPolling() {
      if (!this.jobId) return;
      this.startPolling();
      this.poll();
    },
    async cancelJob() {
      if (!this.jobId) return;
      try { await this.post('/api/job/' + this.jobId + '/cancel', {}); } catch (e) { /* ignore */ }
    },
    async onJobDone(j) {
      this.oneClicking = false;
      const r = j.result || {};
      if (j.type === 'tagger_review_apply' || r.review_job_id) {
        this.reviewApplying = false;
        this.reviewSummary = {
          written: r.written || 0, skipped: r.skipped || 0,
          conflicts: r.conflict_count || 0, errors: r.errors || 0,
          cancelled: j.status === 'cancelled',
        };
        for (const outcome of r.outcomes || []) {
          this.reviewOutcomes[outcome.row_id] = outcome;
          delete this.reviewSelected[outcome.row_id];
        }
        if (r.review_job_id === this.reviewJobId) await this.loadReviewPage(this.reviewPage);
        this.toast(
          `${j.status === 'cancelled' ? '已取消' : '审阅应用完成'}：写入 ${r.written || 0} 张，跳过 ${r.skipped || 0} 张，` +
          `冲突 ${r.conflict_count || 0} 张，失败 ${r.errors || 0} 张`,
          (r.conflict_count || r.errors || j.status === 'error') ? 'err' : 'ok');
        await this.refreshReviewTags(r.outcomes || []);
        return;
      }
      if (j.status === 'error') { this.toast('批量任务失败：' + j.message, 'err'); return; }
      const errN = (j.errors || []).length;
      if (r.mode === 'preview' && r.review_available) {
        this.reviewJobId = j.id;
        this.reviewTotal = r.review_total || 0;
        this.reviewPolicy = r.review_policy || 'fill_empty';
        this.reviewModel = r.review_model || '';
        this.reviewSelected = {};
        this.reviewRemoved = {};
        this.reviewOutcomes = {};
        this.reviewSummary = null;
        this.reviewRows = [];
        this.showPreview = false;
        this.showReview = true;
        await this.loadReviewPage(1);
        this.toast(j.status === 'cancelled' ? '已取消，可审阅已完成的结果' : '预览完成，请勾选需要写入的图片');
      } else if (j.type === 'tagger_batch' && r.mode === 'preview' && j.status === 'cancelled') {
        this.toast(`预览已取消：已处理 ${j.done}/${j.total} 张，请重新预览后审阅`);
      } else if (r.mode === 'preview') {
        this.previews = r.previews || [];
        this.previewTotal = j.total;
        if (this.lastBatchType === 'describe_localized') {
          const cache = { ...this.aiBoxCache };
          for (const p of this.previews) {
            if (p.path && p.boxes) cache[p.path] = p.boxes;
          }
          this.aiBoxCache = cache;
        }
        this.showPreview = true;
        this.toast('预览完成，请检查结果后应用');
      } else {
        if (r.boxes_map) {
          const cache = { ...this.aiBoxCache };
          for (const [p, boxes] of Object.entries(r.boxes_map)) cache[p] = boxes || [];
          this.aiBoxCache = cache;
        }
        this.toast(
          `批量应用完成：写入 ${r.written || 0} 张，跳过 ${r.skipped || 0} 张` +
          (errN ? `，出错 ${errN} 张` : ''), errN ? 'err' : 'ok');
        if (this.folder) this.openFolder();
      }
    },
    // ---- WD14 批量审阅 ----
    async loadReviewPage(page) {
      if (!this.reviewJobId || this.reviewApplying) return;
      const id = this.reviewJobId;
      const request = ++this.reviewRequest;
      const nextPage = Math.max(1, Math.min(page, this.reviewPageCount));
      this.reviewLoading = true;
      this.reviewError = '';
      try {
        const offset = (nextPage - 1) * this.reviewPageSize;
        const d = await this.req(`/api/job/${id}/previews?offset=${offset}&limit=${this.reviewPageSize}`);
        if (request !== this.reviewRequest || id !== this.reviewJobId) return;
        this.reviewRows = d.items || [];
        this.reviewTotal = d.total;
        this.reviewPage = nextPage;
        this.reviewPolicy = d.policy;
        this.reviewModel = d.model;
        for (const row of this.reviewRows) {
          if (!this.reviewSelectable(row)) delete this.reviewSelected[row.row_id];
        }
      } catch (e) {
        if (request === this.reviewRequest) {
          this.reviewRows = [];
          this.reviewError = e.message;
        }
      } finally {
        if (request === this.reviewRequest) this.reviewLoading = false;
      }
    },
    reviewSelectable(row) {
      return row.selectable !== false && !row.error && !row.applied && !this.reviewOutcomes[row.row_id];
    },
    selectReviewPage(selected) {
      for (const row of this.reviewRows) {
        if (!this.reviewSelectable(row)) continue;
        if (selected) this.reviewSelected[row.row_id] = true;
        else delete this.reviewSelected[row.row_id];
      }
    },
    reviewTagRemoved(row, tag) {
      return (this.reviewRemoved[row.row_id] || []).includes(tag.name);
    },
    toggleReviewTag(row, tag) {
      if (!this.reviewSelectable(row) || this.reviewApplying) return;
      const removed = this.reviewRemoved[row.row_id] || [];
      this.reviewRemoved[row.row_id] = removed.includes(tag.name)
        ? removed.filter(name => name !== tag.name) : [...removed, tag.name];
    },
    reviewKeptTags(row) {
      const removed = this.reviewRemoved[row.row_id] || [];
      return (row.tags || []).filter(tag => !removed.includes(tag.name)).map(tag => tag.name);
    },
    reviewFinalTags(row) {
      const tags = this.reviewKeptTags(row);
      if (this.reviewPolicy === 'append') return [...new Set([...(row.before || []), ...tags])];
      if (this.reviewPolicy === 'fill_empty' && row.before?.length) return row.before;
      return tags;
    },
    reviewOutcomeText(row) {
      const outcome = this.reviewOutcomes[row.row_id];
      if (outcome) return ({ written: '已写入', skipped: '已跳过', conflict: '文件已变化，请重新预览', error: '写入失败' }[outcome.status] || outcome.status) + (outcome.message ? '：' + outcome.message : '');
      return row.error || (row.applied ? '已提交' : '');
    },
    applyReview() {
      if (!this.reviewSelectedCount || this.reviewApplying || this.reviewLoading || this.reviewError || this.taskRunning) return;
      const items = Object.keys(this.reviewSelected).filter(id => this.reviewSelected[id])
        .map(row_id => ({ row_id, removed_tags: [...(this.reviewRemoved[row_id] || [])] }));
      const jobId = this.reviewJobId;
      const run = () => this.submitReview(jobId, items);
      if (this.reviewPolicy === 'overwrite') {
        this.askConfirm(`将按审阅结果覆盖所选 ${items.length} 张图片的标签（无法撤销）。确认写入？`, run);
      } else run();
    },
    async submitReview(jobId, items) {
      if (this.taskRunning || this.reviewApplying) return;
      this.reviewApplying = true;
      this.reviewError = '';
      try {
        const d = await this.startBatchTask('/api/tagger/apply_review', { job_id: jobId, items });
        if (!d) this.reviewApplying = false;
      } catch (e) {
        this.reviewApplying = false;
        this.reviewError = e.message;
        this.toast(e.message, 'err');
        await this.loadReviewPage(this.reviewPage);
      }
    },
    async refreshReviewTags(outcomes) {
      if (!outcomes.some(o => o.status === 'written')) return;
      try {
        // 刷新状态但保留当前图片和未保存的手动编辑。
        if (this.folder) {
          const d = await this.req('/api/scan?path=' + encodeURIComponent(this.folder));
          this.images = d.items;
          await this.loadAllTags();
        }
        if (this.selectedPath && !this.dirty) {
          const d = await this.req('/api/tags?path=' + encodeURIComponent(this.selectedPath));
          this.tags = d.tags || [];
          this.scores = {};
        }
      } catch (e) {
        this.toast('写入已完成，刷新图片状态失败：' + e.message, 'err');
      }
    },
    // ---- M5：视觉描述 / 模型管理 ----
    async loadGGUFStatus() {
      try {
        const s = await this.req('/api/gguf/status');
        const prev = this.ggufStatus.state;
        this.ggufStatus = s;
        const models = s.models || [];
        if (!models.some(m => m.name === this.ggufSelected)) {
          const running = s.model && models.find(m => m.name === s.model);
          this.ggufSelected = running ? running.name : (models[0] ? models[0].name : '');
        }
        // 日志区固定显示最新几行（加载失败时原因在末尾）
        this.$nextTick(() => {
          const el = this.$refs.ggufLog;
          if (el) el.scrollTop = el.scrollHeight;
        });
        // 加载结束用 toast 通知：模型管理窗口这时可能已经关了
        if (prev === 'loading' && s.state === 'ready') {
          this.toast(`GGUF 模型已就绪（加载用时 ${s.load_seconds} 秒），可以开始描述了`);
        }
        if (prev === 'loading' && s.state === 'error') this.toast('GGUF 模型加载失败，原因见「模型管理」', 'err');
        this.ggufStarting = s.state === 'loading';
      } catch (e) { /* ignore */ }
    },
    async loadCapStatus() {
      try {
        this.capStatus = await this.req('/api/captioner/status');
      } catch (e) { /* ignore */ }
    },
    openModels() {
      this.showModels = true;
      this.loadGGUFStatus();
      this.loadCapStatus();
    },
    resetGgufCtx() {
      this.ggufCtx = 8192;
    },
    async addGgufPath() {
      const path = (this.ggufExtraPath || '').trim();
      if (!path) { this.toast('请输入模型路径', 'err'); return; }
      try {
        await this.post('/api/gguf/paths', { path });
        this.ggufExtraPath = '';
        await this.loadGGUFStatus();
        this.toast('已添加模型路径');
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    async pickGgufPath() {
      if (this.ggufPicking) return;
      this.ggufPicking = true;
      try {
        const d = await this.post('/api/gguf/paths/pick', {});
        if (!d.path) return;   // 用户取消
        this.ggufExtraPath = d.path;
        await this.addGgufPath();
      } catch (e) {
        this.toast(e.message, 'err');
      } finally {
        this.ggufPicking = false;
      }
    },
    async removeGgufPath(p) {
      try {
        await this.post('/api/gguf/paths/remove', { path: p });
        await this.loadGGUFStatus();
        this.toast('已移除模型路径');
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    async ggufStart(name) {
      this.ggufStarting = true;
      try {
        await this.post('/api/gguf/start', {
          name, ctx: Math.max(512, Math.min(131072, Number(this.ggufCtx) || 8192)),
          n_gpu_layers: Math.max(0, Math.min(999, Number(this.ggufNgl) || 0)),
          threads: Math.max(0, Math.min(64, Number(this.ggufThreads) || 0)),
        });
        await this.loadGGUFStatus();
      } catch (e) {
        this.ggufStarting = false;
        this.toast(e.message, 'err');
      }
    },
    async ggufStop() {
      this.ggufStopping = true;   // 机器忙时引擎进程要等几秒才退出，期间按钮显示"正在取消"
      try {
        await this.post('/api/gguf/stop', {});
        await this.loadGGUFStatus();   // 先把界面刷新成已停止，再恢复按钮，避免闪一下"取消加载"
      } catch (e) {
        this.toast(e.message, 'err');
      } finally {
        this.ggufStopping = false;
        this.ggufStarting = false;
      }
    },
    async capLoad(name) {
      this.toast(`加载 ${name} 中...`);
      try {
        await this.post('/api/captioner/load', { name });
        setTimeout(() => this.loadCapStatus(), 800);
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    ggufNotReadyMsg() {
      return this.ggufStatus.state === 'loading'
        ? `GGUF 模型还在加载（${this.ggufPct}%），请稍候` : '请先在模型管理中加载 GGUF 模型';
    },
    async describeCurrent() {
      if (!this.selectedPath) return;
      if (this.descEngine === 'gguf' && !this.ggufStatus.ready) {
        this.toast(this.ggufNotReadyMsg(), 'err'); return;
      }
      if (this.descEngine === 'gguf' && this.ggufNoVision) {
        this.toast(this.ggufNoVisionMsg, 'err'); return;
      }
      if (this.descEngine === 'gguf' && this.vlLocate) {
        this.vlBusy = true;
        this.toast('AI 定位并生成描述中...');
        try {
          const d = await this.post('/api/describe/localized',
            { path: this.selectedPath, engine: 'gguf', prompt: this.descPrompt,
              think: this.descThink, save_bbox: this.vlSaveBbox,
              vl_prompt: this.vlPrompt });
          const boxes = d.boxes || [];
          const path = this.selectedPath;
          this.aiBoxCache = { ...this.aiBoxCache, [path]: boxes };
          this.aiBoxes = boxes;
          this.descResult = d.caption || '';
          if (d.saved_bbox) {
            const it = this.images.find(x => x.path === path);
            if (it) it.has_bbox = true;
          }
          this.$nextTick(() => this.renderCanvas());
          const labels = [...new Set(boxes.map(b => b.cls_name))];
          this.toast(boxes.length
            ? `定位到 ${boxes.length} 个目标（${labels.join(', ')}）；描述已生成，请在下方确认后写入`
            : '未定位到明确目标；描述已生成，请在下方确认后写入');
        } catch (e) {
          this.toast(e.message, 'err');
        } finally {
          this.vlBusy = false;
        }
        return;
      }
      this.toast('生成描述中...');
      try {
        const d = await this.post('/api/describe/one',
          { path: this.selectedPath, engine: this.descEngine,
            prompt: this.descPrompt, think: this.descThink });
        this.descResult = d.caption;
        this.toast(`描述完成（${d.engine}）`);
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    describeBatch() {
      const paths = this.batchPaths();
      if (!paths.length) { this.toast('没有符合条件的图片', 'err'); return; }
      if (this.descEngine === 'gguf' && !this.ggufStatus.ready) {
        this.toast(this.ggufNotReadyMsg(), 'err'); return;
      }
      if (this.descEngine === 'gguf' && this.ggufNoVision) {
        this.toast(this.ggufNoVisionMsg, 'err'); return;
      }
      if (this.descEngine === 'hf' && !this.capStatus.loaded) {
        this.toast('请先在模型管理中加载 HF caption 模型', 'err');
        return;
      }
      const localize = this.descEngine === 'gguf' && this.vlLocate;
      if (this.descPolicy === 'overwrite') {
        this.askConfirm(`将用${localize ? '定位引导描述' : '描述'}覆盖 ${paths.length} 张图片的标签内容（不备份、无法撤销），确认？`,
          () => this._startDescribeBatch(paths));
        return;
      }
      this._startDescribeBatch(paths);
    },
    async _startDescribeBatch(paths) {
      if (this.taskRunning) return;
      this.lastBatchPaths = paths;
      // 边打标边写入：mode=apply，任务处理每张图时立即写文件，无需预览后再应用重跑模型
      const mode = this.descDirectWrite ? 'apply' : 'preview';
      if (this.descEngine === 'gguf' && this.vlLocate) {
        this.lastBatchType = 'describe_localized';
        try {
          await this.startBatchTask('/api/describe/localized/batch',
            { paths, mode, engine: 'gguf', prompt: this.descPrompt,
              policy: this.descPolicy, think: this.descThink,
              save_bbox: this.vlSaveBbox, vl_prompt: this.vlPrompt });
        } catch (e) {
          this.toast(e.message, 'err');
        }
        return;
      }
      this.lastBatchType = 'describe';
      try {
        await this.startBatchTask('/api/describe/batch',
          { paths, mode, engine: this.descEngine,
            prompt: this.descPrompt, policy: this.descPolicy, think: this.descThink });
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    async applyCaptionReplace() {
      if (!this.selectedPath || !this.descResult.trim()) return;
      try {
        await this.post('/api/tags', { path: this.selectedPath, tags: [this.descResult.trim()] });
        this.dirty = false;
        const it = this.images.find(x => x.path === this.selectedPath);
        if (it) it.has_tag = true;
        this.tags = [this.descResult.trim()];
        this.toast('描述已写入标注文件');
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    async applyCaptionAppend() {
      if (!this.selectedPath || !this.descResult.trim()) return;
      const c = this.descResult.trim();
      if (!this.tags.includes(c)) this.tags.push(c);
      this.dirty = true;
      await this.saveNow(true);
      this.toast('描述已追加进标签');
    },
    async applyFromPreview() {
      if (this.taskRunning) return;
      let url;
      let body;
      if (this.lastBatchType === 'detector') {
        url = '/api/detector/batch';
        body = { paths: this.lastBatchPaths, mode: 'apply', policy: this.detPolicy,
                 model: this.detModel, conf: this.detConf };
      } else if (this.lastBatchType === 'describe_localized') {
        url = '/api/describe/localized/batch';
        body = { paths: this.lastBatchPaths, mode: 'apply', engine: 'gguf',
                 prompt: this.descPrompt, policy: this.descPolicy,
                 think: this.descThink, save_bbox: this.vlSaveBbox,
                 vl_prompt: this.vlPrompt };
      } else if (this.lastBatchType === 'translate') {
        url = '/api/translate/batch';
        body = { paths: this.lastBatchPaths, mode: 'apply',
                 provider: this.trProvider, tr_mode: this.trMode };
      } else if (this.lastBatchType === 'describe') {
        url = '/api/describe/batch';
        body = { paths: this.lastBatchPaths, mode: 'apply',
                 engine: this.descEngine, prompt: this.descPrompt,
                 policy: this.descPolicy, think: this.descThink };
      } else {
        this.toast('请重新生成打标预览，并在审阅窗口中勾选应用', 'err');
        return;
      }
      try {
        const d = await this.startBatchTask(url, body);
        if (d) this.showPreview = false;
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    globalKeydown(e) {
      const t = e.target;
      const inField = t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT');
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault();
        this.saveNow();
        return;
      }
      if (inField) return;
      if (!this.bboxMode) return;
      if (e.key === 'Delete' && this.selectedBox >= 0) {
        this.removeBox(this.selectedBox);
      } else if (e.key === 'Escape') {
        this.selectedBox = -1;
        this.renderCanvas();
      } else if (e.key.startsWith('Arrow') && this.selectedBox >= 0) {
        e.preventDefault();
        const step = e.shiftKey ? 0.01 : 0.002;
        const b = this.boxes[this.selectedBox];
        if (!b) return;
        if (e.key === 'ArrowLeft') b.x -= step;
        if (e.key === 'ArrowRight') b.x += step;
        if (e.key === 'ArrowUp') b.y -= step;
        if (e.key === 'ArrowDown') b.y += step;
        this.touchBbox();
        this.renderCanvas();
      }
    },

    // ---- 识别框：画布 ----
    clsColor(i) { return CLS_COLORS[(i || 0) % CLS_COLORS.length]; },
    onImgLoad() {
      const img = this.$refs.viewImg, cv = this.$refs.bboxCanvas;
      if (!img || !cv) return;
      cv.width = img.naturalWidth || 1;
      cv.height = img.naturalHeight || 1;
      this.zoom = 1;
      this.pan = { x: 0, y: 0 };
      this.renderCanvas();
    },
    getCanvasPos(e) {
      const cv = this.$refs.bboxCanvas;
      const r = cv.getBoundingClientRect();
      return { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height };
    },
    natScale() {
      const cv = this.$refs.bboxCanvas;
      const r = cv.getBoundingClientRect();
      return r.width ? cv.width / r.width : 1;  // 自然像素 / CSS 像素
    },
    renderCanvas() {
      const cv = this.$refs.bboxCanvas;
      if (!cv || !cv.width) return;
      const ctx = cv.getContext('2d');
      ctx.clearRect(0, 0, cv.width, cv.height);
      const W = cv.width, H = cv.height;
      const s = this.natScale();
      const lw = Math.max(1.5, 2 * s);
      const fs = Math.max(12, 13 * s);
      ctx.font = `${fs}px "Segoe UI", "Microsoft YaHei", sans-serif`;
      // AI 定位框：始终叠加显示在图上（不依赖画框模式，也不自动写入 bbox.json）
      this.aiBoxes.forEach((b, i) => {
        const x1 = (b.x - b.w / 2) * W, y1 = (b.y - b.h / 2) * H;
        const bw = b.w * W, bh = b.h * H;
        const col = this.clsColor(i);
        ctx.fillStyle = col + '22';
        ctx.fillRect(x1, y1, bw, bh);
        ctx.strokeStyle = col;
        ctx.lineWidth = lw;
        ctx.setLineDash([]);
        ctx.strokeRect(x1, y1, bw, bh);
        const label = (b.cls_name || 'object') + ' · AI';
        const tw = ctx.measureText(label).width;
        const ly = y1 - fs - 4 * s >= 0 ? y1 - fs - 4 * s : y1;
        ctx.fillStyle = col;
        ctx.fillRect(x1, ly, tw + 8 * s, fs + 4 * s);
        ctx.fillStyle = '#fff';
        ctx.fillText(label, x1 + 4 * s, ly + fs);
      });
      if (!this.bboxMode) return;
      this.boxes.forEach((b, i) => {
        const x1 = (b.x - b.w / 2) * W, y1 = (b.y - b.h / 2) * H;
        const bw = b.w * W, bh = b.h * H;
        const sel = i === this.selectedBox;
        const col = this.clsColor(b.cls);
        ctx.fillStyle = col + '22';
        ctx.fillRect(x1, y1, bw, bh);
        ctx.strokeStyle = col;
        ctx.lineWidth = sel ? lw * 1.8 : lw;
        // VL 语义粗框用虚线区分于 YOLO/手动框
        if (b.source === 'vl') ctx.setLineDash([6 * s, 4 * s]);
        ctx.strokeRect(x1, y1, bw, bh);
        ctx.setLineDash([]);
        const label = (this.classes[b.cls] || '类别' + b.cls)
          + (b.source === 'vl' ? ' VL 粗框' : (b.conf != null ? ' ' + b.conf.toFixed(2) : ''));
        const tw = ctx.measureText(label).width;
        const ly = y1 - fs - 4 * s >= 0 ? y1 - fs - 4 * s : y1;
        ctx.fillStyle = col;
        ctx.fillRect(x1, ly, tw + 8 * s, fs + 4 * s);
        ctx.fillStyle = '#fff';
        ctx.fillText(label, x1 + 4 * s, ly + fs);
        if (sel) {
          const hs = 5 * s;
          ctx.fillStyle = '#fff';
          ctx.strokeStyle = col;
          ctx.lineWidth = Math.max(1, s);
          [[x1, y1], [x1 + bw, y1], [x1, y1 + bh], [x1 + bw, y1 + bh]].forEach(([hx, hy]) => {
            ctx.beginPath();
            ctx.rect(hx - hs, hy - hs, hs * 2, hs * 2);
            ctx.fill();
            ctx.stroke();
          });
        }
      });
      if (this.drag && this.drag.mode === 'draw' && this.drag.cur) {
        const d = this.drag;
        const x1 = Math.min(d.start.x, d.cur.x) * W, y1 = Math.min(d.start.y, d.cur.y) * H;
        const bw = Math.abs(d.cur.x - d.start.x) * W, bh = Math.abs(d.cur.y - d.start.y) * H;
        ctx.strokeStyle = '#fff';
        ctx.setLineDash([6 * s, 4 * s]);
        ctx.lineWidth = lw;
        ctx.strokeRect(x1, y1, bw, bh);
        ctx.setLineDash([]);
      }
    },
    hitTest(p) {
      const cv = this.$refs.bboxCanvas;
      if (!cv) return null;
      const s = this.natScale();
      for (let i = this.boxes.length - 1; i >= 0; i--) {
        const b = this.boxes[i];
        const x1 = b.x - b.w / 2, y1 = b.y - b.h / 2;
        const x2 = b.x + b.w / 2, y2 = b.y + b.h / 2;
        if (p.x < x1 || p.x > x2 || p.y < y1 || p.y > y2) continue;
        if (i === this.selectedBox) {
          for (let c = 0; c < 4; c++) {
            const cx = c % 2 ? x2 : x1, cy = c < 2 ? y1 : y2;
            if (Math.abs(p.x - cx) * cv.width < 8 * s && Math.abs(p.y - cy) * cv.height < 8 * s) {
              return { type: 'resize', idx: i, corner: c };
            }
          }
        }
        return { type: 'move', idx: i };
      }
      return null;
    },
    cvMouseDown(e) {
      if (!this.bboxMode || !this.selectedPath) return;
      const p = this.getCanvasPos(e);
      if (e.button === 1) {
        e.preventDefault();
        this.drag = { mode: 'pan', startClient: { x: e.clientX, y: e.clientY }, startPan: { ...this.pan } };
        return;
      }
      if (e.button !== 0) return;
      const hit = this.hitTest(p);
      if (hit) {
        this.selectedBox = hit.idx;
        if (hit.type === 'resize') {
          this.drag = { mode: 'resize', idx: hit.idx, corner: hit.corner };
        } else {
          const b = this.boxes[hit.idx];
          this.drag = { mode: 'move', idx: hit.idx, grabDX: p.x - b.x, grabDY: p.y - b.y };
        }
      } else {
        this.selectedBox = -1;
        this.drag = { mode: 'draw', start: p, cur: p };
      }
      this.renderCanvas();
    },
    cvMouseMove(e) {
      const d = this.drag;
      if (!d) {
        if (this.bboxMode && this.$refs.bboxCanvas) {
          const hit = this.hitTest(this.getCanvasPos(e));
          this.$refs.bboxCanvas.style.cursor = hit
            ? (hit.type === 'resize' ? 'nwse-resize' : 'move') : 'crosshair';
        }
        return;
      }
      if (d.mode === 'pan') {
        this.pan = {
          x: d.startPan.x + (e.clientX - d.startClient.x),
          y: d.startPan.y + (e.clientY - d.startClient.y),
        };
        return;
      }
      const p = this.getCanvasPos(e);
      if (d.mode === 'draw') {
        d.cur = p;
        this.renderCanvas();
        return;
      }
      const b = this.boxes[d.idx];
      if (!b) return;
      if (d.mode === 'move') {
        b.x = Math.min(1, Math.max(0, p.x - d.grabDX));
        b.y = Math.min(1, Math.max(0, p.y - d.grabDY));
      } else if (d.mode === 'resize') {
        const x1 = b.x - b.w / 2, y1 = b.y - b.h / 2;
        const x2 = b.x + b.w / 2, y2 = b.y + b.h / 2;
        let nx1 = x1, ny1 = y1, nx2 = x2, ny2 = y2;
        if (d.corner % 2) nx2 = p.x; else nx1 = p.x;
        if (d.corner < 2) ny1 = p.y; else ny2 = p.y;
        const nw = Math.abs(nx2 - nx1), nh = Math.abs(ny2 - ny1);
        if (nw < 0.004 || nh < 0.004) { this.renderCanvas(); return; }
        b.x = Math.min(nx1, nx2) + nw / 2;
        b.y = Math.min(ny1, ny2) + nh / 2;
        b.w = nw;
        b.h = nh;
      }
      this.renderCanvas();
    },
    cvMouseUp() {
      const d = this.drag;
      if (!d) return;
      this.drag = null;
      if (d.mode === 'draw' && d.cur) {
        const w = Math.abs(d.cur.x - d.start.x), h = Math.abs(d.cur.y - d.start.y);
        if (w > 0.01 && h > 0.01) {
          if (!this.classes.length) this.classes = ['object'];
          if (this.currentCls >= this.classes.length) this.currentCls = 0;
          this.boxes.push({
            cls: this.currentCls,
            x: (d.start.x + d.cur.x) / 2,
            y: (d.start.y + d.cur.y) / 2,
            w, h, conf: null, source: 'manual',
          });
          this.selectedBox = this.boxes.length - 1;
          this.touchBbox();
        }
      }
      if (d.mode === 'move' || d.mode === 'resize') this.touchBbox();
      this.renderCanvas();
    },
    cvContext(e) {
      if (!this.bboxMode) return;
      const hit = this.hitTest(this.getCanvasPos(e));
      if (hit && this.classes.length > 1) {
        const b = this.boxes[hit.idx];
        b.cls = (b.cls + 1) % this.classes.length;
        this.touchBbox();
        this.renderCanvas();
      }
    },
    cvWheel(e) {
      if (!this.selectedPath) return;
      const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
      this.zoom = Math.min(5, Math.max(0.3, this.zoom * factor));
      this.$nextTick(() => this.renderCanvas());
    },

    // ---- 识别框：数据 ----
    touchBbox() {
      this.bboxDirty = true;
      this.scheduleBboxSave();
    },
    scheduleBboxSave() {
      clearTimeout(this.saveBboxTimer);
      if (this.autoSave) this.saveBboxTimer = setTimeout(() => this.saveBboxesNow(), 600);
    },
    async saveBboxesNow(silent = true) {
      clearTimeout(this.saveBboxTimer);
      if (!this.selectedPath || !this.bboxDirty) return;
      try {
        await this.post('/api/bbox', {
          path: this.selectedPath,
          data: { classes: [...this.classes], boxes: this.boxes.map(b => ({ ...b })) },
        });
        this.bboxDirty = false;
        const it = this.images.find(x => x.path === this.selectedPath);
        if (it) it.has_bbox = this.boxes.length > 0;
        if (!silent) this.toast('框已保存');
      } catch (e) {
        this.toast('框保存失败：' + e.message, 'err');
      }
    },
    addClass() {
      const name = this.newCls.trim();
      if (!name) return;
      if (!this.classes.includes(name)) {
        this.classes.push(name);
        this.currentCls = this.classes.length - 1;
        this.touchBbox();
      }
      this.newCls = '';
    },
    removeBox(i) {
      this.boxes.splice(i, 1);
      this.selectedBox = -1;
      this.touchBbox();
      this.renderCanvas();
    },

    // ---- YOLO 检测 ----
    async loadDetector() {
      try {
        const s = await this.req('/api/detector/status');
        this.detModels = s.models;
        if (!this.detModel && s.models.length) this.detModel = s.models[0];
      } catch (e) { /* ignore */ }
    },
    async detectOne() {
      if (!this.selectedPath) { this.toast('请先选择图片', 'err'); return; }
      try {
        const d = await this.post('/api/detector/one',
          { path: this.selectedPath, model: this.detModel, conf: this.detConf });
        const used = [...new Set(d.boxes.map(b => b.cls_name))];
        const classes = [...this.classes];
        for (const c of used) if (!classes.includes(c)) classes.push(c);
        const idx = {};
        classes.forEach((c, i) => { idx[c] = i; });
        const manual = this.boxes.filter(b => b.source !== 'yolo' && b.source !== 'vl');
        this.classes = classes;
        this.boxes = [...manual, ...d.boxes.map(b => ({
          cls: idx[b.cls_name], x: b.x, y: b.y, w: b.w, h: b.h, conf: b.conf,
          source: 'yolo',
        }))];
        this.selectedBox = -1;
        if (!this.bboxMode) this.bboxMode = true;
        this.touchBbox();
        this.$nextTick(() => this.renderCanvas());
        this.toast(`检测完成：新增 ${d.boxes.length} 个框，保留 ${manual.length} 个手动框（${d.device}）`);
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    detectBatch() {
      const paths = this.batchPaths();
      if (!paths.length) { this.toast('没有符合条件的图片', 'err'); return; }
      if (this.detPolicy === 'overwrite') {
        this.askConfirm(`将覆盖 ${paths.length} 张图片的现有识别框，确认？`,
          () => this._startDetectBatch(paths));
        return;
      }
      this._startDetectBatch(paths);
    },
    async _startDetectBatch(paths) {
      if (this.taskRunning) return;
      this.lastBatchPaths = paths;
      this.lastBatchType = 'detector';
      try {
        await this.startBatchTask('/api/detector/batch',
          { paths, mode: 'preview', policy: this.detPolicy, model: this.detModel, conf: this.detConf });
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },

    async openVlPromptModal() {
      if (!this.vlPromptDefault) {
        try {
          const d = await this.req('/api/describe/vl-prompt/default');
          this.vlPromptDefault = d.prompt || '';
        } catch (e) {
          this.toast(e.message, 'err');
          return;
        }
      }
      this.vlPromptEdit = this.vlPrompt || this.vlPromptDefault;
      this.showVlPrompt = true;
    },
    resetVlPrompt() {
      this.vlPromptEdit = this.vlPromptDefault;
      this.toast('已还原为内置提示词，点击保存后生效');
    },
    saveVlPrompt() {
      const text = (this.vlPromptEdit || '').trim();
      const def = (this.vlPromptDefault || '').trim();
      // 与内置一致或留空时保存空串，表示继续使用内置默认（未来内置升级自动跟随）
      this.vlPrompt = (!text || text === def) ? '' : text;
      this.saveCfgSoon();
      this.showVlPrompt = false;
      this.toast(this.vlPrompt ? '定位提示词已保存（自定义）' : '定位提示词已还原为内置默认');
    },

    // ---- 定位引导打标：已整合进 describeCurrent / describeBatch（GGUF 分支） ----

    // ---- M4：翻译 ----
    async loadTranslateStatus() {
      try {
        const d = await this.req('/api/translate/status');
        this.dictEntries = (d.dict && d.dict.entries) || 0;
        if (!this.dictEntries) {
          // 词典文件就位但未加载时尝试刷新一次
          const r = await this.post('/api/translate/reload_dict', {});
          this.dictEntries = r.entries || 0;
        }
      } catch (e) { /* ignore */ }
    },
    loadZhCache() {
      try {
        const d = JSON.parse(localStorage.getItem('tagger.zhcache.v1') || '{}');
        this.zhCache = d && typeof d === 'object' && !Array.isArray(d) ? d : {};
      } catch (e) {
        this.zhCache = {};
      }
    },
    saveZhCache() {
      try {
        localStorage.setItem('tagger.zhcache.v1', JSON.stringify(this.zhCache));
      } catch (e) { /* 配额满时仅本次会话生效 */ }
    },
    zhFor(tags) {
      const map = {};
      for (const t of tags || []) if (this.zhCache[t]) map[t] = this.zhCache[t];
      return map;
    },
    rememberZh(map) {
      let changed = false;
      for (const [t, z] of Object.entries(map || {})) {
        if (z && this.zhCache[t] !== z) { this.zhCache[t] = z; changed = true; }
      }
      if (changed) this.saveZhCache();
    },
    async translateCurrent() {
      if (!this.selectedPath) return;
      try {
        const d = await this.post('/api/translate/one',
          { path: this.selectedPath, provider: this.trProvider });
        const map = {};
        d.tags.forEach((t, i) => { if (d.zh[i]) map[t] = d.zh[i]; });
        this.rememberZh(map);
        this.zhMap = map;
        this.panelTab = 'tags';  // 跳到标签页签查看中文对照
        const hit = Object.keys(map).length;
        this.toast(`翻译完成：${hit}/${d.tags.length} 个标签有译文（引擎 ${this.trProvider}）`,
          hit ? 'ok' : 'err');
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
    translateBatch() {
      const paths = this.batchPaths();
      if (!paths.length) { this.toast('没有符合条件的图片', 'err'); return; }
      if (this.trMode === 'replace') {
        this.askConfirm(`将把 ${paths.length} 张图片的标签替换为中文（原标签自动备份），确认？`,
          () => this._startTranslateBatch(paths));
        return;
      }
      this._startTranslateBatch(paths);
    },
    async _startTranslateBatch(paths) {
      if (this.taskRunning) return;
      this.lastBatchPaths = paths;
      this.lastBatchType = 'translate';
      try {
        await this.startBatchTask('/api/translate/batch',
          { paths, mode: 'preview', provider: this.trProvider, tr_mode: this.trMode });
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },

    // ---- 导出 ----
    async exportYolo() {
      try {
        const d = await this.post('/api/export/yolo',
          { folder: this.folder, include_vl: this.exportIncludeVl });
        this.toast(`导出完成：${d.copied} 张图片 → ${d.out}（类别 ${d.classes.length} 个${d.dropped_boxes ? `，${d.dropped_boxes} 个无效框被跳过` : ''}${d.vl_skipped ? `，跳过 ${d.vl_skipped} 个 VL 粗框` : ''}）`);
      } catch (e) {
        this.toast(e.message, 'err');
      }
    },
  },

  async mounted() {
    window.addEventListener('keydown', this.globalKeydown);
    await this.loadConfig();
    this.loadZhCache();
    this.loadTagger();
    this.loadDetector();
    this.loadTranslateStatus();
    this.loadGGUFStatus();
    this.loadCapStatus();
    setInterval(() => {
      // 模型管理打开或 GGUF 加载中时每秒刷新（加载进度靠这个轮询推进）
      if (this.showModels || this.ggufStarting) this.loadGGUFStatus();
    }, 1000);
    if (this.folder) this.openFolder();
  },
};

createApp(app).mount('#app');
