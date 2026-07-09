const state = {
  accounts: [],
  feishuConfig: { targets: [], message_targets: [], default_target_ids: [] },
  reportConfig: {},
  alertConfig: { rules: [] },
  materialConfig: {},
  smartConfig: {},
  materialRegistry: [],
  qianchuanVideoLibrary: [],
  qianchuanVideoLibraryTotal: 0,
  qianchuanVideoLibraryKeyword: '',
  qianchuanVideoLibraryShowAll: false,
  qianchuanSelectedMaterialKeys: [],
  smartMaterialTags: [],
  qianchuanPlans: [],
  productLinks: [],
  productLinkLoadingPlanIds: [],
  smartTasks: [],
  smartUploadRecords: [],
  smartExpandedUploadBatches: [],
  productLinkSyncPreview: null,
  smartSelectedPlanIds: [],
  smartSelectedLinkKeys: null,
  smartDatePickerMonth: null,
  smartDatePicking: 'start',
  apiRules: {},
};

const titles = {
  dashboard: ['智贸千川控制台 - 首页', '运行状态、账号概况和最近日志'],
  accounts: ['千川账号管理', '账号登录状态、千川账号信息和页面适配状态'],
  feishu: ['飞书配置', 'Webhook 目标、长连接事件和消息发送'],
  reports: ['每日汇报', '日报配置和真实发送'],
  alerts: ['监测预警', '规则配置和真实飞书预警'],
  materials: ['素材库扫描', '本地素材登记、命名解析和标签过滤'],
  smart: ['智能上素材中心', '从千川视频库把素材加入计划/商品链接'],
  runs: ['运行记录', '日报、预警和智能上素材执行记录'],
  acceptance: ['全链路验收', '真实链路检测、危险动作确认和诊断导出'],
  settings: ['系统设置', '本地数据、千川页面适配、页面探针和 API 规则'],
};

let runFilter = 'all';
let realtimeRefreshRunning = false;
let lastRealtimeRefreshAt = 0;
let smartLoading = false;
let smartProductFetchTimer = null;
let smartTaskRefreshTimer = null;

function $(id) {
  return document.getElementById(id);
}

function exists(id) {
  return Boolean($(id));
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[c]));
}

function escapeAttr(value) {
  return escapeHtml(value).replace(/`/g, '&#96;');
}

function normalizeSearchText(value) {
  return String(value ?? '')
    .toLowerCase()
    .normalize('NFKC')
    .replace(/[^\p{L}\p{N}]+/gu, '')
    .trim();
}

function fuzzyIncludes(haystack, needle) {
  const query = normalizeSearchText(needle);
  if (!query) return true;
  const text = normalizeSearchText(haystack);
  if (!text) return false;
  if (text.includes(query)) return true;
  const rawParts = String(needle ?? '').split(/[\s,，、;；|/\\]+/).map(normalizeSearchText).filter(Boolean);
  if (rawParts.length > 1 && rawParts.every((part) => text.includes(part))) return true;
  if (/^[a-z0-9]+$/i.test(query) && query.length <= 2) return false;
  let index = 0;
  for (const char of query) {
    index = text.indexOf(char, index);
    if (index < 0) return false;
    index += 1;
  }
  return true;
}

function renderJson(id, value) {
  if (exists(id)) $(id).textContent = JSON.stringify(value, null, 2);
}

function toast(message) {
  const host = $('toast');
  if (!host) return;
  const item = document.createElement('div');
  item.className = 'toast-item';
  item.textContent = String(message || '');
  host.appendChild(item);
  setTimeout(() => item.remove(), 3600);
}

async function api(name, ...args) {
  try {
    const res = await Api.call(name, ...args);
    if (!res || typeof res !== 'object') {
      return { ok: false, data: null, message: '后端返回格式异常', error: 'BAD_RESPONSE' };
    }
    if (!res.ok) console.warn(name, res);
    return res;
  } catch (err) {
    const res = { ok: false, data: null, message: err.message, error: 'FRONTEND_API_ERROR' };
    console.error(name, err);
    toast(res.message);
    return res;
  }
}

function textStatus(res) {
  if (!res) return '无返回';
  return res.ok ? (res.message || '操作成功') : `${res.message || '操作失败'}${res.error ? ` (${res.error})` : ''}`;
}

function uploadResultStatus(res, fallbackTaskCount = 0) {
  if (!res || !res.ok) return textStatus(res);
  const data = res.data || {};
  if (!data || typeof data !== 'object') return textStatus(res);
  const taskCount = Number(data.task_count ?? fallbackTaskCount ?? 0);
  const recordCount = Number(data.record_count ?? 0);
  const successCount = Number(data.success_count ?? 0);
  const skippedCount = Number(data.skipped_count ?? 0);
  const failedCount = Number(data.failed_count ?? 0);
  const skippedTaskCount = Number(data.skipped_task_count ?? ((data.skipped_tasks || []).length) ?? 0);
  if (!taskCount && !recordCount && !successCount && !skippedCount && !skippedTaskCount && !failedCount) return textStatus(res);
  return `素材上传执行完成：商品入口任务 ${taskCount} 个，成功 ${successCount} 条，跳过素材 ${skippedCount} 条，跳过入口 ${skippedTaskCount} 个，失败 ${failedCount} 条`;
}

function uploadResultDetail(res, fallbackTaskCount = 0) {
  const summary = uploadResultStatus(res, fallbackTaskCount);
  const data = (res && res.data) || {};
  const records = Array.isArray(data.records) ? data.records : [];
  const skippedTasks = Array.isArray(data.skipped_tasks) ? data.skipped_tasks : [];
  const failed = records
    .filter((item) => item && item.status && !['success', 'skipped'].includes(item.status))
    .slice(0, 5)
    .map((item) => {
      const product = item.product_id || item.product_name || '未知商品';
      const material = item.material_id || item.qianchuan_material_id || item.video_id || '未知素材';
      const reason = item.error || item.message || item.status || '失败';
      return `${product} / ${material}：${reason}`;
    });
  const skipped = skippedTasks.slice(0, 5).map((item) => item.message || item.reason || '入口已跳过');
  return {
    html: `${escapeHtml(summary)}${failed.length ? `<br><span class="muted">${escapeHtml(failed.join('；'))}</span>` : ''}${skipped.length ? `<br><span class="muted">${escapeHtml(skipped.join('；'))}</span>` : ''}`,
    failedCount: Number(data.failed_count || 0),
  };
}

function setSmartTaskSummary(message, type = '') {
  if (!exists('smart-task-summary')) return;
  const el = $('smart-task-summary');
  el.className = `notice${type ? ` notice-${type}` : ''}`;
  el.innerHTML = message;
}

function statusClass(status) {
  const map = {
    logged_in: 'status-success',
    ok: 'status-success',
    success: 'status-success',
    enabled: 'status-success',
    login_required: 'status-danger',
    need_manual_login: 'status-danger',
    fetch_failed: 'status-danger',
    failed: 'status-danger',
    error: 'status-danger',
    need_manual_verify: 'status-warning',
    adapter_required: 'status-warning',
    account_select: 'status-warning',
    waiting_account_select: 'status-warning',
    checking: 'status-info',
    running: 'status-running',
  };
  return map[status] || 'status-muted';
}

function statusPill(text, cls) {
  return `<span class="status-pill ${cls || statusClass(text)}">${escapeHtml(text || '-')}</span>`;
}

function qcvStatusText(item) {
  const raw = String(item.review_status_text || item.status_text || item.review_status || item.status || item.audit_status_code || '').trim();
  const map = {
    0: '未知',
    1: '正常',
    2: '需关注',
    3: '审核不通过',
    4: '可优化',
    5: '审核中',
    6: '审核通过',
  };
  return map[raw] || raw || '-';
}

function qcvStatusClass(text) {
  if (/审核不通过|失败|拒绝/.test(text)) return 'status-danger';
  if (/需关注|可优化|审核中/.test(text)) return 'status-warning';
  if (/正常|通过|过审/.test(text)) return 'status-success';
  return 'status-muted';
}

function qcvTagsText(item) {
  const tags = Array.isArray(item.tags) ? item.tags : String(item.tags || '').split(/[,，、\s]+/);
  return tags
    .map((x) => String(x || '').trim())
    .filter((x) => x && x !== '-' && !/AI\s*修复素材|本地上传|消耗|ROI|^\d/.test(x))
    .join('、') || '-';
}

function qcvSourceText(item) {
  const text = String(item.material_source || '').trim();
  if (/AI\s*修复素材/.test(text)) return 'AI 修复素材';
  if (/本地上传/.test(text)) return '本地上传';
  if (text && !/api_|page_dom|qianchuan_video_library|消耗|ROI|^\d/.test(text)) return text;
  return '-';
}

function qcvNameParts(item) {
  const name = String(item.material_name || item.file_name || item.name || '').trim();
  const parsed = item.parsed || {};
  const typed = String(parsed.material_type || '').trim();
  const prefixMatch = name.match(/^[A-Za-z]{1,6}/);
  const namingMatch = name.match(/^([A-Za-z]{1,4})([\u4e00-\u9fa5A-Za-z])([\u4e00-\u9fa5A-Za-z])([A-Za-z]+\d+)/);
  return {
    name,
    materialType: typed || (namingMatch ? namingMatch[1] : (prefixMatch ? prefixMatch[0] : '')),
    clipKey: smartClipKey(item),
    tags: qcvTagsText(item),
  };
}

function qcvKeywordMatches(item, keyword) {
  const query = String(keyword || '').trim();
  if (!query) return true;
  const normalized = normalizeSearchText(query);
  const parts = qcvNameParts(item);
  const materialType = normalizeSearchText(parts.materialType);
  const name = normalizeSearchText(parts.name);
  const tags = normalizeSearchText(parts.tags);
  const clip = normalizeSearchText(parts.clipKey);
  const idText = normalizeSearchText(`${item.qianchuan_material_id || ''} ${item.material_id || ''} ${item.video_id || ''}`);
  if (/^[a-z]{1,3}$/i.test(query)) {
    return materialType === normalized
      || name.startsWith(normalized)
      || tags.split(/\s+/).includes(normalized)
      || clip.split('|').some((part) => normalizeSearchText(part) === normalized);
  }
  if (/^\d{6,}$/.test(normalized)) return idText.includes(normalized);
  return fuzzyIncludes(`${parts.name} ${parts.tags} ${parts.clipKey}`, query) || idText.includes(normalized);
}

function formatBeijingTime(value) {
  const text = String(value || '').trim();
  if (!text || text === '-') return '-';
  const date = new Date(text);
  if (Number.isNaN(date.getTime())) return text.replace('T', ' ').replace(/\+08:00$/, '');
  const parts = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).formatToParts(date).reduce((acc, part) => {
    acc[part.type] = part.value;
    return acc;
  }, {});
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second}`;
}

function qcvMetricText(item) {
  const cost = String(item.cost || '').trim();
  const roi = String(item.roi || '').trim();
  if (cost && roi) return `消耗 ${cost} / ROI ${roi}`;
  if (cost) return `消耗 ${cost}`;
  if (roi) return `ROI ${roi}`;
  return '-';
}

function boolStatus(value) {
  return value ? statusPill('启用', 'status-success') : statusPill('停用', 'status-muted');
}

function confirmRealAction() {
  const text = prompt('该操作会真实执行，请输入：确认真实执行');
  if (text !== '确认真实执行') {
    toast('已取消：确认文本不匹配');
    return null;
  }
  return { confirm_real_action: true, confirm_text: text };
}

function smartModeLabel(mode) {
  const map = {
    ratio_smart_mix: '模式一：智能比例补量',
    date_sequential_all: '模式二：按日期覆盖剪辑',
    matrix_manual: '手动确认矩阵',
  };
  return map[mode] || mode || '-';
}

const SMART_DATE_RANGE_OPTIONS = [
  ['today', '今天'],
  ['yesterday', '昨天'],
  ['last_3_days', '最近3天'],
  ['last_7_days', '最近7天'],
  ['last_15_days', '最近15天'],
  ['last_30_days', '最近30天'],
  ['last_week', '上周'],
  ['this_month', '本月'],
  ['custom', '自定义'],
];

function smartDateRangeLabel(value, start = '', end = '') {
  const map = {
    today: '今天',
    yesterday: '昨天',
    last_3_days: '最近3天',
    last_7_days: '最近7天',
    last_15_days: '最近15天',
    last_30_days: '最近30天',
    last_week: '上周',
    this_month: '本月',
    custom: start && end ? `${start} 至 ${end}` : '自定义',
  };
  return map[value] || value || '-';
}

function smartDateOrderLabel(value) {
  return value === 'asc' ? '从旧到新' : '从新到旧';
}

function smartMaterialTagValue() {
  const runTag = exists('smart-run-tag') ? $('smart-run-tag').value.trim() : '';
  const legacyTag = exists('smart-material-tag') ? $('smart-material-tag').value.trim() : '';
  return runTag || legacyTag;
}

function smartMaterialTagTerms(value = smartMaterialTagValue()) {
  return String(value || '')
    .split(/[\s,，、;；|/\\]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function smartMaterialTagText(item) {
  const parsed = item.parsed || {};
  const parsedTags = Array.isArray(parsed.tags) ? parsed.tags.join(' ') : String(parsed.tags || '');
  const tags = Array.isArray(item.tags) ? item.tags.join(' ') : String(item.tags || '');
  return [
    item.file_name,
    item.material_name,
    item.name,
    item.title,
    item.qianchuan_material_id,
    item.material_id,
    item.video_id,
    parsed.material_type,
    parsed.editor,
    parsed.operator,
    parsed.mix_id,
    parsedTags,
    tags,
    qcvTagsText(item),
  ].filter(Boolean).join(' ');
}

function smartMaterialMatchesTags(item, value = smartMaterialTagValue()) {
  const terms = smartMaterialTagTerms(value);
  if (!terms.length) return true;
  const text = smartMaterialTagText(item);
  return terms.every((term) => fuzzyIncludes(text, term));
}

function isSmartMaterialTagText(value) {
  const text = String(value || '').trim();
  if (!text || text === '-' || text.length > 30) return false;
  if (/[{}[\]:：'"]/.test(text)) return false;
  if (/^[A-Za-z_][A-Za-z0-9_]*$/.test(text)) return false;
  const blockedExact = new Set([
    '正常', '可优化', '需关注', '全部', '请选择', '搜索', '来源', '类型', '标签', '首页', '尾页', '上一页', '下一页',
    '竞价投放', '品牌投放', '数据', '工具', '营销',
    '直播剪辑素材', '根据商品生产视频', 'AI成片', 'AI成片（店铺发布）', 'AI成片(店铺发布)',
    '搬运素材', '首发素材', '风控素材', '优质素材低质素材首发素材搬运素材',
    '横版视频竖版视频', '横版视频', '竖版视频', '优质素材', '低质素材',
  ]);
  if (blockedExact.has(text)) return false;
  if (/\d{4}-\d{2}-\d{2}|^\d+(?:\.\d+)?$|\d+\s*条\s*\/?\s*页|ROI|消耗|本地上传|AI\s*修复|审核|共享素材|巨量方舟|巨量引擎工作台|巨量创意PC|星图|亚瑟|即创/.test(text)) return false;
  const stripped = text.replace(/直播剪辑素材|根据商品生产视频|AI成片（店铺发布）|AI成片\(店铺发布\)|AI成片|优质素材|低质素材|首发素材|搬运素材|风控素材|横版视频竖版视频|横版视频|竖版视频/g, '');
  if (stripped !== text && !stripped.trim()) return false;
  return true;
}

function collectSmartMaterialTags() {
  const tags = new Set();
  (state.smartMaterialTags || []).forEach((tag) => {
    const text = String(tag || '').trim();
    if (isSmartMaterialTagText(text)) tags.add(text);
  });
  const pushText = (value) => {
    String(value || '')
      .split(/[\s,，、;；|/\\]+/)
      .map((item) => item.trim())
      .filter(isSmartMaterialTagText)
      .forEach((item) => tags.add(item));
  };
  [...(state.qianchuanVideoLibrary || []), ...(state.materialRegistry || [])].forEach((item) => {
    const parsed = item.parsed || {};
    if (Array.isArray(item.tags)) item.tags.forEach((tag) => pushText(tag));
    else pushText(item.tags);
    if (Array.isArray(parsed.tags)) parsed.tags.forEach((tag) => pushText(tag));
    else pushText(parsed.tags);
    pushText(qcvTagsText(item));
  });
  return Array.from(tags).slice(0, 120);
}

function renderSmartMaterialTagOptions() {
  if (!exists('smart-run-tag-options')) return;
  const selected = new Set(smartMaterialTagTerms());
  const query = exists('smart-run-tag-search') ? $('smart-run-tag-search').value.trim() : '';
  const tags = collectSmartMaterialTags().filter((tag) => fuzzyIncludes(tag, query));
  if (!tags.length) {
    $('smart-run-tag-options').innerHTML = '<div class="empty-state">没有可选标签，请先刷新平台标签</div>';
  } else {
    $('smart-run-tag-options').innerHTML = tags.map((tag) => `<label class="smart-tag-option">
      <input type="checkbox" class="smart-tag-check" value="${escapeAttr(tag)}" ${selected.has(tag) ? 'checked' : ''}>
      <span>${escapeHtml(tag)}</span>
    </label>`).join('');
  }
  if (exists('smart-run-tag-label')) {
    const values = smartMaterialTagTerms();
    $('smart-run-tag-label').textContent = values.length ? values.join('，') : '请选择标签';
  }
}

function setSmartMaterialTagsValue(values) {
  const unique = Array.from(new Set((values || []).map((item) => String(item || '').trim()).filter(Boolean)));
  if (exists('smart-run-tag')) $('smart-run-tag').value = unique.join(',');
  if (exists('smart-material-tag')) $('smart-material-tag').value = unique.join(',');
  renderSmartMaterialTagOptions();
  renderSmartModeHint(false);
  scheduleSmartTaskRefresh({ ensureMaterials: true });
}

function updateSmartMaterialTagsFromChecks() {
  const values = Array.from(document.querySelectorAll('.smart-tag-check:checked')).map((input) => input.value);
  setSmartMaterialTagsValue(values);
}

function toggleSmartTagMenu(open = null) {
  if (!exists('smart-run-tag-menu')) return;
  const shouldOpen = open === null ? $('smart-run-tag-menu').classList.contains('hidden-control') : !!open;
  $('smart-run-tag-menu').classList.toggle('hidden-control', !shouldOpen);
  if (shouldOpen) {
    renderSmartMaterialTagOptions();
    if (exists('smart-run-tag-search')) $('smart-run-tag-search').focus();
  }
}

function smartDateFromIso(value) {
  const match = String(value || '').match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) return null;
  return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
}

function addSmartMonths(date, months) {
  return new Date(date.getFullYear(), date.getMonth() + months, 1);
}

function smartMonthTitle(date) {
  return `${date.getFullYear()}年 ${date.getMonth() + 1}月`;
}

function syncSmartDateHiddenFields(range = smartSelectedDateRange(), start = smartSelectedDateStart(), end = smartSelectedDateEnd()) {
  const bounds = smartDateRangeBounds(range, start, end);
  ['smart-run-date-range', 'smart-date-range'].forEach((id) => {
    if (exists(id)) $(id).value = range;
  });
  ['smart-run-date-start', 'smart-date-start'].forEach((id) => {
    if (exists(id)) $(id).value = bounds.start;
  });
  ['smart-run-date-end', 'smart-date-end'].forEach((id) => {
    if (exists(id)) $(id).value = bounds.end;
  });
  if (exists('smart-run-date-label')) {
    $('smart-run-date-label').textContent = smartDateRangeSummary(range, bounds.start, bounds.end);
  }
  if (exists('smart-run-date-custom-label')) {
    $('smart-run-date-custom-label').textContent = `${bounds.start} 至 ${bounds.end}`;
  }
}

function setSmartDateRange(range, start = '', end = '', options = {}) {
  syncSmartDateHiddenFields(range, start, end);
  const bounds = smartDateRangeBounds(range, start, end);
  state.smartDatePickerMonth = smartDateFromIso(bounds.start) || new Date();
  renderSmartDatePicker();
  if (options.refresh !== false) {
    renderSmartModeHint(false);
    scheduleSmartTaskRefresh({ ensureMaterials: true });
  }
}

function renderSmartDatePicker() {
  if (!exists('smart-run-date-shortcuts')) return;
  const range = smartSelectedDateRange();
  const bounds = smartDateRangeBounds(range, smartSelectedDateStart(), smartSelectedDateEnd());
  $('smart-run-date-shortcuts').innerHTML = SMART_DATE_RANGE_OPTIONS.map(([value, label]) => (
    `<button type="button" class="smart-date-shortcut ${value === range ? 'active' : ''}" data-smart-date-shortcut="${escapeAttr(value)}">${escapeHtml(label)}</button>`
  )).join('');
  if (!state.smartDatePickerMonth) {
    state.smartDatePickerMonth = smartDateFromIso(bounds.start) || new Date();
  }
  if (exists('smart-run-date-calendars')) {
    const left = new Date(state.smartDatePickerMonth.getFullYear(), state.smartDatePickerMonth.getMonth(), 1);
    const right = addSmartMonths(left, 1);
    $('smart-run-date-calendars').innerHTML = renderSmartCalendarMonth(left, bounds) + renderSmartCalendarMonth(right, bounds);
  }
  if (exists('smart-run-date-label')) {
    $('smart-run-date-label').textContent = smartDateRangeSummary(range, bounds.start, bounds.end);
  }
  if (exists('smart-run-date-custom-label')) {
    $('smart-run-date-custom-label').textContent = `${bounds.start} 至 ${bounds.end}`;
  }
}

function renderSmartCalendarMonth(monthDate, bounds) {
  const first = new Date(monthDate.getFullYear(), monthDate.getMonth(), 1);
  const startOffset = first.getDay();
  const gridStart = addSmartDays(first, -startOffset);
  const weekdays = ['日', '一', '二', '三', '四', '五', '六'];
  const days = [];
  for (let i = 0; i < 42; i += 1) {
    const day = addSmartDays(gridStart, i);
    const iso = smartIsoDate(day);
    const outside = day.getMonth() !== monthDate.getMonth();
    const selected = iso === bounds.start || iso === bounds.end;
    const inRange = iso >= bounds.start && iso <= bounds.end;
    days.push(`<button type="button" class="smart-date-day ${outside ? 'outside' : ''} ${inRange ? 'in-range' : ''} ${selected ? 'selected' : ''}" data-smart-date-day="${escapeAttr(iso)}">${day.getDate()}</button>`);
  }
  return `<div class="smart-date-calendar">
    <div class="smart-date-calendar-title">${escapeHtml(smartMonthTitle(monthDate))}</div>
    <div class="smart-date-weekdays">${weekdays.map((item) => `<span>${item}</span>`).join('')}</div>
    <div class="smart-date-days">${days.join('')}</div>
  </div>`;
}

function toggleSmartDatePicker(open = null) {
  if (!exists('smart-run-date-popover')) return;
  const shouldOpen = open === null ? $('smart-run-date-popover').classList.contains('hidden-control') : !!open;
  $('smart-run-date-popover').classList.toggle('hidden-control', !shouldOpen);
  if (shouldOpen) renderSmartDatePicker();
}

function chooseSmartCalendarDay(date) {
  const currentStart = smartSelectedDateStart();
  const currentEnd = smartSelectedDateEnd();
  let start = date;
  let end = '';
  if (smartSelectedDateRange() === 'custom' && state.smartDatePicking === 'end' && currentStart) {
    start = currentStart;
    end = date;
    if (start > end) [start, end] = [end, start];
    state.smartDatePicking = 'start';
  } else {
    state.smartDatePicking = 'end';
    end = currentEnd && currentStart === date ? currentEnd : date;
  }
  setSmartDateRange('custom', start, end);
}

function shiftSmartDatePickerMonths(months) {
  const base = state.smartDatePickerMonth || smartDateFromIso(smartSelectedDateStart()) || new Date();
  state.smartDatePickerMonth = addSmartMonths(base, months);
  renderSmartDatePicker();
}

async function fetchSmartMaterialTags(options = {}) {
  const accountUuid = smartAccountUuid();
  if (!accountUuid) return toast('请先选择千川账号');
  if (!options.quiet) toast('正在从当前千川账号读取素材标签...');
  const res = await api('py_fetch_qianchuan_material_tags', accountUuid, { capture_seconds: options.capture_seconds || 5 });
  if (res.ok) {
    state.smartMaterialTags = ((res.data && res.data.tags) || []).filter(isSmartMaterialTagText);
    renderSmartMaterialTagOptions();
    if (!options.quiet) toast(`已读取素材标签 ${state.smartMaterialTags.length} 个`);
  } else {
    toast(textStatus(res));
  }
  renderJson('smart-preview', res);
  await loadSystemLogs();
  return res;
}

function smartSelectedDateRange() {
  return exists('smart-run-date-range') ? $('smart-run-date-range').value : (exists('smart-date-range') ? $('smart-date-range').value : 'today');
}

function smartSelectedDateStart() {
  return exists('smart-run-date-start') ? $('smart-run-date-start').value : (exists('smart-date-start') ? $('smart-date-start').value : '');
}

function smartSelectedDateEnd() {
  return exists('smart-run-date-end') ? $('smart-run-date-end').value : (exists('smart-date-end') ? $('smart-date-end').value : '');
}

function smartSelectedDateOrder() {
  return exists('smart-run-date-order') ? $('smart-run-date-order').value : (exists('smart-date-order') ? $('smart-date-order').value : 'desc');
}

function smartDateRangeBounds(range, startValue = '', endValue = '') {
  const today = new Date();
  let start = smartIsoDate(today);
  let end = smartIsoDate(today);
  if (range === 'yesterday') {
    start = smartIsoDate(addSmartDays(today, -1));
    return { start, end: start };
  }
  if (range === 'last_3_days') start = smartIsoDate(addSmartDays(today, -2));
  if (range === 'last_7_days') start = smartIsoDate(addSmartDays(today, -6));
  if (range === 'last_15_days') start = smartIsoDate(addSmartDays(today, -14));
  if (range === 'last_30_days') start = smartIsoDate(addSmartDays(today, -29));
  if (range === 'last_week') {
    const weekday = today.getDay() || 7;
    end = smartIsoDate(addSmartDays(today, -weekday));
    start = smartIsoDate(addSmartDays(today, -weekday - 6));
  }
  if (range === 'this_month') {
    start = smartIsoDate(new Date(today.getFullYear(), today.getMonth(), 1));
  }
  if (range === 'custom') {
    start = startValue || smartSelectedDateStart() || start;
    end = endValue || smartSelectedDateEnd() || start;
    if (start > end) [start, end] = [end, start];
  }
  return { start, end };
}

function filterSmartMaterialsBySelectedDate(materials, range = smartSelectedDateRange(), strategy = null) {
  const { start, end } = smartDateRangeBounds(range, smartSelectedDateStart(), smartSelectedDateEnd());
  return (materials || []).filter((item) => {
    const date = smartMaterialDate(item, strategy);
    return date && date >= start && date <= end;
  });
}

function smartDateRangeSummary(range = smartSelectedDateRange(), start = smartSelectedDateStart(), end = smartSelectedDateEnd()) {
  const bounds = smartDateRangeBounds(range, start, end);
  const label = smartDateRangeLabel(range, bounds.start, bounds.end);
  return bounds.start === bounds.end ? label : `${label}（${bounds.start} 至 ${bounds.end}）`;
}

function confirmSmartAutoRun(payload) {
  const tasks = payload && payload.tasks ? payload.tasks : [];
  const cfg = (payload && payload.config) || collectSmart();
  const strategy = cfg.strategy || {};
  const planCount = new Set(tasks.map((task) => task.plan_id)).size;
  const linkCount = tasks.length;
  const materialCount = new Set(tasks.flatMap((task) => (task.materials || []).map(materialKey))).size;
  const addCount = tasks.reduce((sum, task) => sum + ((task.materials || []).length), 0);
  const mode = strategy.mode || 'ratio_smart_mix';
  const modeExtra = mode === 'date_sequential_all'
    ? `\n日期范围：${smartDateRangeSummary(strategy.date_range, strategy.date_start, strategy.date_end)}\n加入顺序：${smartDateOrderLabel(strategy.date_order)}`
    : '';
  const ok = confirm(`确认按当前智能模式自动执行上素材？\n\n模式：${smartModeLabel(mode)}${modeExtra}\n计划：${planCount} 个\n商品入口：${linkCount} 个\n素材去重：${materialCount} 条\n预计添加：${addCount} 次\n\n确认后会开始真实添加素材。`);
  if (!ok) {
    toast('已取消执行');
    return null;
  }
  return { confirm_real_action: true, confirm_text: '确认真实执行' };
}

function showPanel(name) {
  document.querySelectorAll('.panel').forEach((p) => p.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach((b) => b.classList.toggle('active', b.dataset.panel === name));
  const panel = $(`panel-${name}`);
  if (panel) panel.classList.add('active');
  const title = titles[name] || titles.dashboard;
  const pageTitle = document.querySelector(`#panel-${name} .page-title`);
  if (pageTitle) pageTitle.textContent = title[0];
  if (name === 'runs') loadRuns();
  if (name === 'dashboard') loadDashboard();
  if (name === 'smart') {
    if (smartAccountUuid() && !state.qianchuanPlans.length) loadSmartAccountWorkspace();
    loadSmartUploadRecords();
  }
  if (name === 'settings') {
    loadSelectors();
    loadApiRules();
    renderProbeAccountOptions();
  }
}

function updateClock() {
  if (exists('current-time')) {
    $('current-time').textContent = new Date().toLocaleString('zh-CN', { hour12: false });
  }
}

function activeTargets() {
  return state.feishuConfig.message_targets || state.feishuConfig.targets || [];
}

function selectedValues(cls) {
  return Array.from(document.querySelectorAll(`.${cls}:checked`)).map((x) => x.value);
}

function renderCheckOptions(id, rows, selected, cls) {
  if (!exists(id)) return;
  const selectedSet = new Set(selected || []);
  $(id).innerHTML = (rows || []).map((row) => {
    const value = row.uuid || row.id;
    const label = row.name || value;
    return `<label><input class="${cls}" type="checkbox" value="${escapeAttr(value)}" ${selectedSet.has(value) ? 'checked' : ''}>${escapeHtml(label)}</label>`;
  }).join('') || '<span class="muted">暂无可选项</span>';
}

async function loadDashboard() {
  const status = await api('py_get_app_status');
  if (status.ok) {
    const d = status.data || {};
    if (exists('metric-accounts')) $('metric-accounts').textContent = d.account_count || 0;
    if (exists('metric-feishu-targets')) $('metric-feishu-targets').textContent = activeTargets().length || 0;
    if (exists('metric-reports')) $('metric-reports').textContent = d.report_enabled_count ? '运行中' : '未启用';
    if (exists('metric-alerts')) $('metric-alerts').textContent = d.alert_enabled_count ? '运行中' : '未启用';
    if (exists('metric-smart')) $('metric-smart').textContent = d.smart_material_task_count ? '运行中' : '未启用';
    if (exists('metric-feishu')) $('metric-feishu').textContent = d.today_feishu_messages || 0;
    if (exists('top-account-count')) $('top-account-count').textContent = `账号：${d.account_count || 0}`;
    if (exists('silent-mode-toggle')) $('silent-mode-toggle').checked = !!d.headless;
    if (exists('scheduler-pill')) {
      const running = d.scheduler && d.scheduler.running;
      $('scheduler-pill').textContent = `当前状态：${running ? '运行中' : '空闲'}`;
      $('scheduler-pill').className = `status-pill ${running ? 'status-running' : 'status-success'}`;
    }
    renderJson('scheduler-status', d.scheduler || {});
    renderJson('settings-scheduler-status', d.scheduler || {});
  }
  const logs = await api('py_get_logs', 30);
  if (logs.ok) {
    renderDashboardLogs(logs.data || []);
    renderSystemLogs(logs.data || []);
  }
}

function renderDashboardLogs(logs) {
  if (!exists('dashboard-logs')) return;
  $('dashboard-logs').innerHTML = (logs || []).map((x) => (
    `<div class="log-item"><div class="time">${escapeHtml(x.time || '')} ${escapeHtml(x.level || '')}</div><div>${escapeHtml(x.message || '')}</div></div>`
  )).join('') || '<p>暂无日志</p>';
}

function logLevelClass(level, message) {
  const text = `${level || ''} ${message || ''}`.toLowerCase();
  if (text.includes('error') || text.includes('失败')) return 'error';
  if (text.includes('warn') || text.includes('预警') || text.includes('警告')) return 'warn';
  if (text.includes('ok') || text.includes('success') || text.includes('成功')) return 'ok';
  return 'info';
}

function renderSystemLogs(logs) {
  if (!exists('system-log-list')) return;
  $('system-log-list').innerHTML = (logs || []).slice(-120).reverse().map((x) => {
    const cls = logLevelClass(x.level, x.message);
    return `<div class="system-log-item ${cls}">
      <div class="time">[${escapeHtml(x.time || '')}] <span>${escapeHtml((x.level || cls).toUpperCase())}</span></div>
      <div>${escapeHtml(x.message || '')}</div>
    </div>`;
  }).join('') || '<div class="empty">暂无系统日志</div>';
}

async function loadSystemLogs() {
  const logs = await api('py_get_logs', 120);
  if (logs.ok) renderSystemLogs(logs.data || []);
}

async function clearSystemLogs() {
  const res = await api('py_clear_logs');
  toast(textStatus(res));
  await loadSystemLogs();
}

async function exportSystemLogs() {
  const res = await api('py_export_logs');
  toast(res.ok ? `日志已导出：${res.data && res.data.path ? res.data.path : ''}` : textStatus(res));
}

async function loadAccounts() {
  const res = await api('py_get_accounts');
  if (!res.ok) return;
  state.accounts = res.data || [];
  renderAccounts();
  renderProbeAccountOptions();
  renderSmartAccountOptions();
}

function qianchuanIdText(acc) {
  const q = acc.qianchuan || {};
  return [
    q.account_id || q.account_name,
    q.advertiser_id ? `advertiser_id: ${q.advertiser_id}` : '',
    q.aavid ? `aavid: ${q.aavid}` : '',
  ].filter(Boolean).join('<br>') || '-';
}

function qianchuanMetricText(acc) {
  const q = acc.qianchuan || {};
  const metricValue = (value) => {
    if (value && typeof value === 'object') {
      return value.ValueStr || value.valueStr || value.display_value || value.displayValue || value.text || value.value || '';
    }
    return value;
  };
  const rows = [
    ['整体消耗', metricValue(q.total_cost)],
    ['净成交ROI', metricValue(q.net_roi)],
    ['余额', metricValue(q.account_balance)],
    ['净成交金额', metricValue(q.net_gmv)],
    ['订单', metricValue(q.net_orders)],
  ].filter(([, value]) => value !== undefined && value !== null && value !== '');
  return rows.map(([label, value]) => `<div><span class="muted">${escapeHtml(label)}：</span><strong>${escapeHtml(value)}</strong></div>`).join('') || '-';
}

function renderAccounts() {
  const rows = state.accounts || [];
  const logged = rows.filter((x) => x.status === 'logged_in').length;
  const login = rows.filter((x) => x.status === 'login_required' || x.status === 'unknown' || x.status === 'closed').length;
  const verify = rows.filter((x) => x.status === 'need_manual_verify').length;
  const adapter = rows.filter((x) => x.adapter_status === 'adapter_required' || x.status === 'adapter_required').length;
  if (exists('account-stat-total')) $('account-stat-total').textContent = rows.length;
  if (exists('account-stat-logged')) $('account-stat-logged').textContent = logged;
  if (exists('account-stat-login')) $('account-stat-login').textContent = login;
  if (exists('account-stat-verify')) $('account-stat-verify').textContent = verify;
  if (exists('account-stat-adapter')) $('account-stat-adapter').textContent = adapter;
  if (exists('account-adapter-notice')) $('account-adapter-notice').style.display = adapter ? 'flex' : 'none';
  if (!exists('accounts-body')) return;
  $('accounts-body').innerHTML = rows.map((acc) => {
    const q = acc.qianchuan || {};
    const adapterStatus = acc.adapter_status || q.adapter_status || 'unknown';
    return `<tr>
      <td><strong>${escapeHtml(acc.name || '-')}</strong><div class="muted">${escapeHtml(q.shop_name || q.source || '')}</div></td>
      <td><code>${escapeHtml(acc.uuid || '')}</code></td>
      <td>${qianchuanIdText(acc)}</td>
      <td class="metric-cell">${qianchuanMetricText(acc)}</td>
      <td>${statusPill(acc.status || 'unknown')}</td>
      <td>${statusPill(adapterStatus)}</td>
      <td>${escapeHtml(acc.last_login_check_at || q.last_fetch_at || acc.last_check_at || '-')}</td>
      <td class="actions">
        <button class="btn btn-secondary small" onclick="openLogin('${escapeAttr(acc.uuid)}')">登录</button>
        <button class="btn btn-secondary small" onclick="fetchAccountInfo('${escapeAttr(acc.uuid)}')">抓取</button>
        <button class="btn btn-secondary small" onclick="checkLogin('${escapeAttr(acc.uuid)}')">检查</button>
        <button class="btn btn-secondary small" onclick="editAccount('${escapeAttr(acc.uuid)}')">编辑</button>
        <button class="btn btn-danger small" onclick="deleteAccount('${escapeAttr(acc.uuid)}')">删除</button>
      </td>
    </tr>`;
  }).join('') || '<tr><td colspan="8">暂无账号，请先新增账号并登录千川</td></tr>';
}

async function addAccount() {
  const res = await api('py_add_account', {});
  toast(textStatus(res));
  await loadAccounts();
  await loadDashboard();
}

async function editAccount(uuid) {
  const acc = state.accounts.find((x) => x.uuid === uuid);
  const name = prompt('新的账号名称', acc ? acc.name : '');
  if (!name) return;
  const res = await api('py_update_account', uuid, { name });
  toast(textStatus(res));
  await loadAccounts();
}

async function deleteAccount(uuid) {
  if (!confirm('确认删除该账号？不会删除千川平台真实账号。')) return;
  const res = await api('py_delete_account', uuid);
  toast(textStatus(res));
  await loadAccounts();
}

async function openLogin(uuid) {
  const res = await api('py_open_login_browser', uuid);
  toast(textStatus(res));
}

async function checkLogin(uuid) {
  const res = await api('py_check_account_login', uuid);
  toast(textStatus(res));
  renderJson('selector-test-result', res);
  await loadAccounts();
  await loadSystemLogs();
}

async function fetchAccountInfo(uuid) {
  const res = await api('py_fetch_qianchuan_account_info', uuid);
  toast(textStatus(res));
  renderJson('selector-test-result', res);
  await loadAccounts();
  await loadSystemLogs();
}

async function refreshQianchuanRealtime(accountUuid = '', options = {}) {
  if (realtimeRefreshRunning) return;
  realtimeRefreshRunning = true;
  lastRealtimeRefreshAt = Date.now();
  try {
    const refreshAll = accountUuid === '__all__' || accountUuid === null;
    const uuid = refreshAll ? '' : (accountUuid || smartAccountUuid() || ((state.accounts[0] || {}).uuid || ''));
    const res = await api('py_refresh_qianchuan_realtime', uuid);
    if (!options.quiet || !res.ok) toast(textStatus(res));
    renderJson('selector-test-result', res);
    await loadAccounts();
    await loadDashboard();
    await loadSystemLogs();
  } finally {
    realtimeRefreshRunning = false;
  }
}

async function maybeAutoRefreshQianchuanRealtime() {
  const activePanel = document.querySelector('.panel.active');
  const isUsefulPanel = activePanel && ['panel-accounts', 'panel-smart', 'panel-dashboard'].includes(activePanel.id);
  if (!isUsefulPanel) return;
  if (Date.now() - lastRealtimeRefreshAt < 60000) return;
  const hasLoggedOrRunning = (state.accounts || []).some((acc) => ['logged_in', 'account_select', 'unknown'].includes(acc.status));
  if (!hasLoggedOrRunning) return;
  await refreshQianchuanRealtime(smartAccountUuid() || ((state.accounts[0] || {}).uuid || ''), { quiet: true });
}

async function refreshStartupData() {
  const hasRefreshableAccounts = (state.accounts || []).some((acc) => ['logged_in', 'account_select', 'unknown', 'fetch_failed'].includes(acc.status));
  if (!hasRefreshableAccounts) return;
  await refreshQianchuanRealtime('__all__', { quiet: true });
}

async function refetchFirstAccountInfo() {
  const uuid = (state.accounts[0] || {}).uuid;
  if (!uuid) return toast('请先新增账号');
  await fetchAccountInfo(uuid);
}

async function loadFeishu() {
  const res = await api('py_get_feishu_config');
  if (!res.ok) return;
  state.feishuConfig = res.data || {};
  if (exists('feishu-app-id')) $('feishu-app-id').value = state.feishuConfig.app_id || '';
  if (exists('feishu-app-secret')) $('feishu-app-secret').value = state.feishuConfig.app_secret || '';
  if (exists('feishu-encrypt-key')) $('feishu-encrypt-key').value = state.feishuConfig.encrypt_key || '';
  if (exists('feishu-verification-token')) $('feishu-verification-token').value = state.feishuConfig.verification_token || '';
  if (exists('feishu-event-enabled')) $('feishu-event-enabled').checked = !!((state.feishuConfig.event_receive || {}).enabled);
  renderFeishu();
  await loadFeishuEventStatus();
}

function renderFeishu() {
  if (!exists('feishu-list')) return;
  const targets = activeTargets();
  const defaults = state.feishuConfig.default_target_ids || state.feishuConfig.default_report_target_ids || [];
  $('feishu-list').innerHTML = targets.map((target, idx) => `
    <tr>
      <td><input data-fs="${idx}" data-key="name" value="${escapeAttr(target.name || '')}"></td>
      <td><select data-fs="${idx}" data-key="type">
        ${['webhook', 'chat_id', 'open_id'].map((type) => `<option value="${type}" ${target.type === type ? 'selected' : ''}>${type}</option>`).join('')}
      </select></td>
      <td><label class="check"><input type="checkbox" data-fs="${idx}" data-key="enabled" ${target.enabled !== false ? 'checked' : ''}> ${boolStatus(target.enabled !== false)}</label></td>
      <td><input data-fs="${idx}" data-key="webhook_url" value="${escapeAttr(target.webhook_url || '')}" placeholder="https://open.feishu.cn/..."></td>
      <td><label class="check"><input type="checkbox" data-fs-default="${idx}" ${defaults.includes(target.id) ? 'checked' : ''}> 默认</label></td>
      <td class="actions"><button class="btn btn-secondary small" onclick="testFeishu(${idx})">测试</button><button class="btn btn-danger small" onclick="removeFeishu(${idx})">删除</button></td>
    </tr>`).join('') || '<tr><td colspan="6">暂无飞书目标</td></tr>';
}

function collectFeishu() {
  const targets = activeTargets();
  document.querySelectorAll('[data-fs]').forEach((el) => {
    const idx = Number(el.dataset.fs);
    const key = el.dataset.key;
    targets[idx][key] = el.type === 'checkbox' ? el.checked : el.value;
  });
  const defaults = [];
  document.querySelectorAll('[data-fs-default]').forEach((el) => {
    if (el.checked && targets[Number(el.dataset.fsDefault)]) defaults.push(targets[Number(el.dataset.fsDefault)].id);
  });
  state.feishuConfig.app_id = exists('feishu-app-id') ? $('feishu-app-id').value.trim() : '';
  state.feishuConfig.app_secret = exists('feishu-app-secret') ? $('feishu-app-secret').value.trim() : '';
  state.feishuConfig.encrypt_key = exists('feishu-encrypt-key') ? $('feishu-encrypt-key').value.trim() : '';
  state.feishuConfig.verification_token = exists('feishu-verification-token') ? $('feishu-verification-token').value.trim() : '';
  state.feishuConfig.event_receive = state.feishuConfig.event_receive || {};
  state.feishuConfig.event_receive.enabled = exists('feishu-event-enabled') ? $('feishu-event-enabled').checked : false;
  state.feishuConfig.event_receive.mode = 'long_connection';
  state.feishuConfig.message_targets = targets;
  state.feishuConfig.targets = targets;
  state.feishuConfig.default_target_ids = defaults;
  state.feishuConfig.default_report_target_ids = defaults;
  state.feishuConfig.default_alert_target_ids = defaults;
  return state.feishuConfig;
}

function addFeishu() {
  const targets = activeTargets();
  targets.push({ id: `fs_${Date.now()}`, name: '运营群', type: 'webhook', webhook_url: '', chat_id: '', open_id: '', enabled: true });
  state.feishuConfig.message_targets = targets;
  state.feishuConfig.targets = targets;
  renderFeishu();
}

function removeFeishu(idx) {
  activeTargets().splice(idx, 1);
  renderFeishu();
}

async function saveFeishu() {
  const res = await api('py_save_feishu_config', collectFeishu());
  toast(textStatus(res));
  await loadFeishu();
}

async function testFeishu(idx) {
  collectFeishu();
  const res = await api('py_test_feishu_target', activeTargets()[idx]);
  toast(textStatus(res));
}

async function loadFeishuEventStatus() {
  const [status, runs, ids] = await Promise.all([api('py_get_feishu_event_status'), api('py_get_feishu_event_runs', 20), api('py_get_recent_feishu_ids')]);
  if (status.ok) renderJson('feishu-event-status', status.data);
  if (ids.ok) renderJson('feishu-recent-ids', ids.data);
  if (runs.ok) renderRuns('feishu-event-runs', runs.data || []);
}

async function startFeishuEvent() {
  await saveFeishu();
  const res = await api('py_start_feishu_event_client');
  renderJson('feishu-event-status', res);
  toast(textStatus(res));
  await loadFeishuEventStatus();
}

async function stopFeishuEvent() {
  const res = await api('py_stop_feishu_event_client');
  renderJson('feishu-event-status', res);
  toast(textStatus(res));
  await loadFeishuEventStatus();
}

async function saveRecentFeishuTarget(kind) {
  const res = await api('py_save_recent_feishu_id_as_target', { kind, usage: ['report', 'alert', 'material', 'system'] });
  toast(textStatus(res));
  await loadFeishu();
}

async function checkFeishuConnection() {
  const res = await api('py_run_feishu_connection_check');
  renderJson('feishu-event-status', res);
  toast(textStatus(res));
  await loadFeishuEventStatus();
}

async function loadReportConfig() {
  const res = await api('py_get_report_config');
  if (!res.ok) return;
  state.reportConfig = res.data || {};
  if (exists('report-enabled')) $('report-enabled').checked = !!state.reportConfig.enabled;
  if (exists('report-time')) $('report-time').value = state.reportConfig.report_time || '09:30';
  if (exists('report-plan-limit')) $('report-plan-limit').value = state.reportConfig.plan_detail_limit || 50;
  if (exists('report-material-limit')) $('report-material-limit').value = state.reportConfig.material_top_limit || 20;
  if (exists('report-send-empty')) $('report-send-empty').checked = !!state.reportConfig.send_empty_report;
  renderCheckOptions('report-account-options', state.accounts, state.reportConfig.account_uuids || [], 'report-account');
  renderCheckOptions('report-feishu-options', activeTargets(), state.reportConfig.feishu_target_ids || [], 'report-feishu');
  renderSectionOptions(state.reportConfig.sections || {});
}

function renderSectionOptions(sections) {
  if (!exists('report-section-options')) return;
  const labels = {
    account_yesterday: '昨日账户',
    account_7d: '近7天账户',
    account_30d: '近30天账户',
    plan_detail: '计划明细',
    material_top: '素材排行',
    warnings: '异常提示',
  };
  $('report-section-options').innerHTML = Object.keys(labels).map((key) => (
    `<label><input class="report-section" type="checkbox" value="${key}" ${sections[key] !== false ? 'checked' : ''}>${labels[key]}</label>`
  )).join('');
}

function collectReport() {
  return {
    enabled: exists('report-enabled') && $('report-enabled').checked,
    report_time: exists('report-time') ? $('report-time').value || '09:30' : '09:30',
    account_uuids: selectedValues('report-account'),
    feishu_target_ids: selectedValues('report-feishu'),
    sections: Object.fromEntries(Array.from(document.querySelectorAll('.report-section')).map((x) => [x.value, x.checked])),
    plan_detail_limit: Number(exists('report-plan-limit') ? $('report-plan-limit').value || 50 : 50),
    material_top_limit: Number(exists('report-material-limit') ? $('report-material-limit').value || 20 : 20),
    send_empty_report: exists('report-send-empty') && $('report-send-empty').checked,
  };
}

async function saveReport() {
  const res = await api('py_save_report_config', collectReport());
  toast(textStatus(res));
}

async function runReport() {
  const confirm = confirmRealAction();
  if (!confirm) return;
  const res = await api('py_run_report_once', { config: collectReport(), ...confirm });
  renderJson('report-preview', res);
  toast(textStatus(res));
}

async function loadAlertConfig() {
  const res = await api('py_get_alert_config');
  if (!res.ok) return;
  state.alertConfig = res.data || { rules: [] };
  if (exists('alert-enabled')) $('alert-enabled').checked = !!state.alertConfig.enabled;
  if (exists('alert-interval')) $('alert-interval').value = state.alertConfig.check_interval_minutes || 10;
  renderCheckOptions('alert-account-options', state.accounts, state.alertConfig.account_uuids || [], 'alert-account');
  renderCheckOptions('alert-feishu-options', activeTargets(), state.alertConfig.feishu_target_ids || [], 'alert-feishu');
  renderAlertRules();
}

function renderAlertRules() {
  if (!exists('alert-rules')) return;
  const rules = state.alertConfig.rules || [];
  $('alert-rules').innerHTML = rules.map((rule, idx) => `
    <tr>
      <td><input data-rule="${idx}" data-key="name" value="${escapeAttr(rule.name || '')}"></td>
      <td><input data-rule="${idx}" data-key="scope" value="${escapeAttr(rule.scope || 'plan')}"></td>
      <td><input data-rule="${idx}" data-key="metric" value="${escapeAttr(rule.metric || '')}"></td>
      <td><select data-rule="${idx}" data-key="operator">${['>', '>=', '<', '<=', '==', '!=', 'between', 'not_between'].map((op) => `<option value="${op}" ${op === (rule.operator || '>=') ? 'selected' : ''}>${op}</option>`).join('')}</select></td>
      <td><input type="number" data-rule="${idx}" data-key="threshold" value="${escapeAttr(rule.threshold || 0)}"></td>
      <td><input type="number" data-rule="${idx}" data-key="cooldown_minutes" value="${escapeAttr(rule.cooldown_minutes || 60)}"></td>
      <td><select data-rule="${idx}" data-key="severity">${['info', 'warning', 'danger'].map((s) => `<option value="${s}" ${s === (rule.severity || 'warning') ? 'selected' : ''}>${s}</option>`).join('')}</select></td>
      <td><label class="check"><input type="checkbox" data-rule="${idx}" data-key="enabled" ${rule.enabled !== false ? 'checked' : ''}> ${boolStatus(rule.enabled !== false)}</label></td>
      <td><button class="btn btn-danger small" onclick="removeAlertRule(${idx})">删除</button></td>
    </tr>`).join('') || '<tr><td colspan="9">暂无规则</td></tr>';
}

function collectAlerts() {
  document.querySelectorAll('[data-rule]').forEach((el) => {
    const idx = Number(el.dataset.rule);
    const key = el.dataset.key;
    let value = el.type === 'checkbox' ? el.checked : el.value;
    if (['threshold', 'cooldown_minutes'].includes(key)) value = Number(value);
    state.alertConfig.rules[idx][key] = value;
  });
  state.alertConfig.enabled = exists('alert-enabled') && $('alert-enabled').checked;
  state.alertConfig.check_interval_minutes = Number(exists('alert-interval') ? $('alert-interval').value || 10 : 10);
  state.alertConfig.account_uuids = selectedValues('alert-account');
  state.alertConfig.feishu_target_ids = selectedValues('alert-feishu');
  return state.alertConfig;
}

function addAlertRule() {
  state.alertConfig.rules = state.alertConfig.rules || [];
  state.alertConfig.rules.push({ id: `rule_${Date.now()}`, enabled: true, name: '新预警规则', scope: 'plan', metric: 'roi_today', operator: '<', threshold: 1, min_cost: 0, cooldown_minutes: 60, severity: 'warning' });
  renderAlertRules();
}

function removeAlertRule(idx) {
  state.alertConfig.rules.splice(idx, 1);
  renderAlertRules();
}

async function saveAlerts() {
  const res = await api('py_save_alert_config', collectAlerts());
  toast(textStatus(res));
}

async function runAlerts() {
  const confirm = confirmRealAction();
  if (!confirm) return;
  const res = await api('py_run_alert_check_once', { config: collectAlerts(), ...confirm });
  renderJson('alert-preview', res);
  toast(textStatus(res));
}

async function loadMaterialConfig() {
  const cfg = await api('py_get_material_config');
  if (cfg.ok) {
    state.materialConfig = cfg.data || {};
    if (exists('material-folder')) $('material-folder').value = state.materialConfig.material_folder || '';
    if (exists('material-regex')) $('material-regex').value = state.materialConfig.name_parse_regex || '';
  }
  await loadMaterialRegistry();
}

async function saveMaterialConfig() {
  const res = await api('py_save_material_config', {
    material_folder: exists('material-folder') ? $('material-folder').value : '',
    name_parse_regex: exists('material-regex') ? $('material-regex').value : '',
  });
  toast(textStatus(res));
}

async function selectMaterialFolder() {
  const res = await api('py_select_material_folder');
  if (res.ok && res.data && res.data.folder && exists('material-folder')) $('material-folder').value = res.data.folder;
}

async function scanMaterial() {
  await saveMaterialConfig();
  const res = await api('py_scan_material_library', { folder: exists('material-folder') ? $('material-folder').value : '' });
  toast(textStatus(res));
  await loadMaterialRegistry();
}

async function loadMaterialRegistry() {
  const res = await api('py_get_material_registry');
  if (!res.ok) return;
  state.materialRegistry = res.data || [];
  renderMaterialRows();
  renderSmartMaterialTagOptions();
}

function materialMatchesFilter(item) {
  const p = item.parsed || {};
  const checks = [
    ['material-filter-editor', p.editor],
    ['material-filter-operator', p.operator],
    ['material-filter-mix', p.mix_id],
    ['material-filter-date', p.date_code],
  ];
  for (const [id, value] of checks) {
    if (exists(id) && $(id).value.trim() && String(value || '') !== $(id).value.trim()) return false;
  }
  if (exists('material-filter-tag') && $('material-filter-tag').value.trim()) {
    const tag = $('material-filter-tag').value.trim();
    if (!fuzzyIncludes(`${(p.tags || []).join(' ')} ${item.tags || ''} ${item.file_name || ''} ${item.material_name || ''}`, tag)) return false;
  }
  return true;
}

function renderMaterialRows() {
  if (!exists('material-body')) return;
  const rows = (state.materialRegistry || []).filter(materialMatchesFilter);
  $('material-body').innerHTML = rows.map((item) => {
    const p = item.parsed || {};
    return `<tr>
      <td>${escapeHtml(item.file_name || item.name || '-')}</td>
      <td>${escapeHtml(p.material_type || item.material_type || 'video')}</td>
      <td>${escapeHtml(p.editor || '')}</td>
      <td>${escapeHtml(p.operator || '')}</td>
      <td>${escapeHtml(p.mix_id || '')}</td>
      <td>${escapeHtml(p.r_index || '-')}</td>
      <td>${escapeHtml(p.date_code || '')}</td>
      <td>${escapeHtml((p.tags || item.tags || []).join(','))}</td>
      <td>${statusPill(item.status || 'ready')}</td>
    </tr>`;
  }).join('') || '<tr><td colspan="9">暂无素材</td></tr>';
}

async function testParse() {
  const name = prompt('输入素材文件名', 'DD华苏HJ125R10d4.30.mp4');
  if (!name) return;
  await saveMaterialConfig();
  const res = await api('py_test_material_name_parse', name);
  renderJson('parse-result', res);
}

async function loadSmartConfig() {
  const res = await api('py_get_smart_material_config');
  if (!res.ok) return;
  state.smartConfig = res.data || {};
  if (exists('smart-enabled')) $('smart-enabled').checked = !!state.smartConfig.enabled;
  const accountUuid = state.smartConfig.account_uuid || (state.accounts[0] || {}).uuid || '';
  if (exists('smart-account')) $('smart-account').value = accountUuid;
  if (exists('smart-account-select')) $('smart-account-select').value = accountUuid;
  if (exists('smart-mode')) $('smart-mode').value = (state.smartConfig.strategy || {}).mode || 'matrix_manual';
  if (exists('smart-run-mode')) $('smart-run-mode').value = (state.smartConfig.strategy || {}).mode || 'matrix_manual';
  if (exists('smart-batch-size')) $('smart-batch-size').value = (state.smartConfig.strategy || {}).batch_size || 100;
  if (exists('smart-add-interval')) $('smart-add-interval').value = (state.smartConfig.strategy || {}).add_interval_minutes || 60;
  if (exists('smart-auto-interval')) $('smart-auto-interval').value = (state.smartConfig.strategy || {}).add_interval_minutes || 60;
  if (exists('smart-review-interval')) $('smart-review-interval').value = (state.smartConfig.strategy || {}).review_check_interval_minutes || 10;
  const automation = state.smartConfig.automation || {};
  const automationMode = automation.mode || (state.smartConfig.enabled ? 'interval_loop' : 'manual_only');
  if (exists('smart-automation-mode')) $('smart-automation-mode').value = automationMode;
  if (exists('smart-scheduled-at')) $('smart-scheduled-at').value = String(automation.scheduled_at || '').slice(0, 16);
  if (exists('smart-run-immediately-on-start')) $('smart-run-immediately-on-start').checked = automation.run_immediately_on_start !== false;
  if (exists('smart-old-ratio')) $('smart-old-ratio').value = Math.round(Number((state.smartConfig.strategy || {}).old_material_ratio ?? 0.2) * 100);
  if (exists('smart-hot-ratio')) $('smart-hot-ratio').value = Math.round(Number((state.smartConfig.strategy || {}).hot_material_ratio ?? 0.3) * 100);
  if (exists('smart-new-ratio')) $('smart-new-ratio').value = Math.round(Number((state.smartConfig.strategy || {}).new_material_ratio ?? 0.5) * 100);
  const dateRange = (state.smartConfig.strategy || {}).date_range || 'today';
  const dateStart = (state.smartConfig.strategy || {}).date_start || '';
  const dateEnd = (state.smartConfig.strategy || {}).date_end || '';
  if (exists('smart-date-range')) $('smart-date-range').value = dateRange;
  if (exists('smart-run-date-range')) $('smart-run-date-range').value = dateRange;
  if (exists('smart-date-start')) $('smart-date-start').value = dateStart;
  if (exists('smart-date-end')) $('smart-date-end').value = dateEnd;
  if (exists('smart-run-date-start')) $('smart-run-date-start').value = dateStart;
  if (exists('smart-run-date-end')) $('smart-run-date-end').value = dateEnd;
  syncSmartDateHiddenFields(dateRange, dateStart, dateEnd);
  renderSmartDatePicker();
  if (exists('smart-date-order')) $('smart-date-order').value = (state.smartConfig.strategy || {}).date_order || 'desc';
  if (exists('smart-run-date-order')) $('smart-run-date-order').value = (state.smartConfig.strategy || {}).date_order || 'desc';
  if (exists('smart-name-parse-filter')) $('smart-name-parse-filter').checked = !!((state.smartConfig.strategy || {}).name_parse_filter_enabled);
  if (exists('smart-run-tag')) $('smart-run-tag').value = state.smartConfig.material_tag || '';
  if (exists('smart-material-tag')) $('smart-material-tag').value = state.smartConfig.material_tag || '';
  if (exists('smart-weekly-weight')) $('smart-weekly-weight').checked = (state.smartConfig.strategy || {}).weekly_spend_weight_enabled !== false;
  if (exists('smart-link-tag')) $('smart-link-tag').checked = !!state.smartConfig.link_tag_upload_enabled;
  if (exists('smart-sync-approved-links')) $('smart-sync-approved-links').checked = state.smartConfig.sync_approved_materials_to_selected_links !== false;
  if (exists('smart-auto-review-cleanup')) $('smart-auto-review-cleanup').checked = !!((state.smartConfig.auto_review_cleanup || {}).enabled);
  const linkSync = state.smartConfig.product_link_material_sync || {};
  if (exists('product-link-sync-interval')) $('product-link-sync-interval').value = Number(linkSync.interval_minutes || 60);
  renderSmartAccountOptions();
  renderSmartMaterialTagOptions();
  applySmartAutomationUi();
  renderSmartModeHint(true);
  renderProductLinkSyncPanel();
}

function smartAccountUuid() {
  const selected = exists('smart-account-select') ? $('smart-account-select').value.trim() : '';
  return selected || (exists('smart-account') ? $('smart-account').value.trim() : '');
}

function renderSmartAccountOptions() {
  if (!exists('smart-account-select')) return;
  const current = smartAccountUuid() || (state.smartConfig || {}).account_uuid || (state.accounts[0] || {}).uuid || '';
  $('smart-account-select').innerHTML = (state.accounts || []).map((acc) => {
    const q = acc.qianchuan || {};
    const label = `${acc.name || q.account_name || acc.uuid} ${q.aavid || q.advertiser_id ? `(${q.aavid || q.advertiser_id})` : ''}`;
    return `<option value="${escapeAttr(acc.uuid)}">${escapeHtml(label)}</option>`;
  }).join('') || '<option value="">请先添加并登录千川账号</option>';
  if (current) $('smart-account-select').value = current;
  if (exists('smart-account')) $('smart-account').value = $('smart-account-select').value || current;
}

function collectSmart() {
  const cfg = { ...(state.smartConfig || {}) };
  const automationMode = exists('smart-automation-mode') ? $('smart-automation-mode').value : ((cfg.automation || {}).mode || (cfg.enabled ? 'interval_loop' : 'manual_only'));
  cfg.enabled = automationMode !== 'manual_only';
  cfg.account_uuid = smartAccountUuid();
  cfg.link_tag_upload_enabled = exists('smart-link-tag') && $('smart-link-tag').checked;
  cfg.sync_approved_materials_to_selected_links = exists('smart-sync-approved-links') ? $('smart-sync-approved-links').checked : true;
  cfg.material_source = exists('smart-material-source') ? $('smart-material-source').value : 'qianchuan_video_library';
  cfg.material_tag = smartMaterialTagValue();
  cfg.strategy = cfg.strategy || {};
  cfg.strategy.mode = exists('smart-mode') ? $('smart-mode').value : 'matrix_manual';
  cfg.strategy.batch_size = Number(exists('smart-batch-size') ? $('smart-batch-size').value || 100 : 100);
  cfg.strategy.add_interval_minutes = Number(exists('smart-auto-interval') ? $('smart-auto-interval').value || 60 : (exists('smart-add-interval') ? $('smart-add-interval').value || 60 : 60));
  cfg.strategy.review_check_interval_minutes = Number(exists('smart-review-interval') ? $('smart-review-interval').value || 10 : 10);
  cfg.strategy.old_material_ratio = Number(exists('smart-old-ratio') ? $('smart-old-ratio').value || 20 : 20) / 100;
  cfg.strategy.hot_material_ratio = Number(exists('smart-hot-ratio') ? $('smart-hot-ratio').value || 30 : 30) / 100;
  cfg.strategy.new_material_ratio = Number(exists('smart-new-ratio') ? $('smart-new-ratio').value || 50 : 50) / 100;
  cfg.strategy.date_range = smartSelectedDateRange();
  const dateBounds = smartDateRangeBounds(cfg.strategy.date_range, smartSelectedDateStart(), smartSelectedDateEnd());
  cfg.strategy.date_start = dateBounds.start;
  cfg.strategy.date_end = dateBounds.end;
  cfg.strategy.date_order = smartSelectedDateOrder();
  cfg.strategy.name_parse_filter_enabled = exists('smart-name-parse-filter') ? $('smart-name-parse-filter').checked : false;
  cfg.strategy.material_date_mode = cfg.strategy.name_parse_filter_enabled ? 'name_parse' : 'platform_created_time';
  cfg.strategy.weekly_spend_weight_enabled = exists('smart-weekly-weight') ? $('smart-weekly-weight').checked : true;
  cfg.automation = {
    ...(cfg.automation || {}),
    mode: automationMode,
    scheduled_at: exists('smart-scheduled-at') ? $('smart-scheduled-at').value.trim() : ((cfg.automation || {}).scheduled_at || ''),
    run_immediately_on_start: exists('smart-run-immediately-on-start') ? $('smart-run-immediately-on-start').checked : true,
  };
  const plans = selectedSmartPlans();
  cfg.plan_id = plans[0] ? planKey(plans[0]) : (exists('smart-plan-id') ? $('smart-plan-id').value.trim() : '');
  cfg.plan_name = plans[0] ? planName(plans[0]) : (exists('smart-plan-name') ? $('smart-plan-name').value.trim() : '');
  cfg.plan_scope = {
    ...(cfg.plan_scope || {}),
    mode: 'selected',
    plan_ids: plans.map(planKey).filter(Boolean),
  };
  const links = selectedProductLinks();
  cfg.upload_scope = {
    ...(cfg.upload_scope || {}),
    mode: 'selected',
    plan_ids: cfg.plan_scope.plan_ids,
    product_link_keys: links.map(productLinkKey).filter(Boolean),
    product_ids: links.map((link) => link.product_id || link.id || '').filter(Boolean),
  };
  cfg.product_link_material_sync = {
    ...(cfg.product_link_material_sync || {}),
    enabled: !!((cfg.product_link_material_sync || {}).enabled),
    account_uuid: cfg.account_uuid,
    plan_ids: cfg.plan_scope.plan_ids,
    product_link_keys: links.map(productLinkKey).filter(Boolean),
    product_ids: links.map((link) => link.product_id || link.id || '').filter(Boolean),
    interval_minutes: Number(exists('product-link-sync-interval') ? $('product-link-sync-interval').value || 60 : ((cfg.product_link_material_sync || {}).interval_minutes || 60)),
  };
  cfg.auto_review_cleanup = {
    ...(cfg.auto_review_cleanup || {}),
    enabled: exists('smart-auto-review-cleanup') ? $('smart-auto-review-cleanup').checked : false,
    account_uuid: cfg.account_uuid,
    plan_ids: cfg.plan_scope.plan_ids,
    product_link_keys: links.map(productLinkKey).filter(Boolean),
    product_ids: links.map((link) => link.product_id || link.id || '').filter(Boolean),
    review_check_interval_minutes: cfg.strategy.review_check_interval_minutes,
  };
  return cfg;
}

async function saveSmart() {
  const res = await api('py_save_smart_material_config', collectSmart());
  if (res.ok) state.smartConfig = res.data || collectSmart();
  applySmartAutomationUi();
  renderSmartModeHint(true);
  renderProductLinkSyncPanel();
  toast(textStatus(res));
}

function applySmartAutomationUi() {
  if (!exists('smart-automation-mode')) return;
  const mode = $('smart-automation-mode').value || 'manual_only';
  if (exists('smart-auto-interval-row')) $('smart-auto-interval-row').classList.toggle('hidden-control', mode !== 'interval_loop');
  if (exists('smart-scheduled-row')) $('smart-scheduled-row').classList.toggle('hidden-control', mode !== 'scheduled_once');
  if (exists('smart-run-now-row')) $('smart-run-now-row').classList.toggle('hidden-control', mode !== 'interval_loop');
  if (exists('smart-enabled')) $('smart-enabled').checked = mode !== 'manual_only';
  if (exists('smart-add-interval') && exists('smart-auto-interval')) $('smart-add-interval').value = $('smart-auto-interval').value || '60';
  if (exists('smart-start-automation-btn')) {
    $('smart-start-automation-btn').textContent = mode === 'scheduled_once' ? '保存并启动定时任务' : (mode === 'interval_loop' ? '保存并启动7×24' : '保存自动配置');
  }
}

async function startSmartAutomation() {
  if (!exists('smart-automation-mode')) return;
  const mode = $('smart-automation-mode').value || 'manual_only';
  if (mode === 'manual_only') {
    await saveSmart();
    return toast('已保存为仅手动执行模式');
  }
  if (mode === 'scheduled_once' && exists('smart-scheduled-at') && !$('smart-scheduled-at').value.trim()) {
    return toast('请先选择定时执行时间');
  }
  await saveSmart();
  await startScheduler();
}

async function stopSmartAutomation() {
  if (exists('smart-automation-mode')) $('smart-automation-mode').value = 'manual_only';
  applySmartAutomationUi();
  await saveSmart();
  await stopScheduler();
}

async function saveSmartCleanupSwitch() {
  syncSmartDateHiddenFields();
  if (exists('smart-run-date-order') && exists('smart-date-order')) $('smart-date-order').value = $('smart-run-date-order').value;
  const cfg = collectSmart();
  const cleanup = cfg.auto_review_cleanup || {};
  if (cleanup.enabled && !(cleanup.plan_ids || []).length) {
    return toast('请先勾选要自动清理不过审素材的计划');
  }
  const res = await api('py_save_smart_material_config', cfg);
  if (res.ok) state.smartConfig = res.data || cfg;
  renderSmartTasks(buildSmartUploadPayload(false).tasks);
  toast(cleanup.enabled ? '已开启选中计划/入口的不过审素材自动清理' : '已关闭不过审素材自动清理');
}

function setSmartModeControl(id, visible) {
  const el = exists(id) ? $(id) : null;
  if (!el) return;
  const wrap = el.closest('.form-row') || el.closest('label.check') || el;
  wrap.classList.toggle('hidden-control', !visible);
}

function applySmartModeUi() {
  const mode = exists('smart-mode') ? $('smart-mode').value : 'matrix_manual';
  const isRatio = mode === 'ratio_smart_mix';
  const isDate = mode === 'date_sequential_all';
  setSmartModeControl('smart-old-ratio', isRatio);
  setSmartModeControl('smart-hot-ratio', isRatio);
  setSmartModeControl('smart-new-ratio', isRatio);
  setSmartModeControl('smart-weekly-weight', isRatio);
  setSmartModeControl('smart-date-range', isDate);
  setSmartModeControl('smart-date-order', isDate);
  if (exists('smart-mode')) {
    const card = $('smart-mode').closest('.card');
    if (card) card.classList.toggle('smart-date-mode-active', isDate);
  }
}

function syncSmartRunMode() {
  if (!exists('smart-run-mode')) return;
  const mode = exists('smart-mode') ? $('smart-mode').value : ((state.smartConfig.strategy || {}).mode || 'ratio_smart_mix');
  $('smart-run-mode').value = mode || 'ratio_smart_mix';
}

function syncSmartRunFiltersFromStrategy() {
  const range = exists('smart-date-range') ? $('smart-date-range').value : smartSelectedDateRange();
  const start = exists('smart-date-start') ? $('smart-date-start').value : smartSelectedDateStart();
  const end = exists('smart-date-end') ? $('smart-date-end').value : smartSelectedDateEnd();
  syncSmartDateHiddenFields(range, start, end);
  if (exists('smart-run-date-order') && exists('smart-date-order')) $('smart-run-date-order').value = $('smart-date-order').value;
  if (exists('smart-run-tag') && exists('smart-material-tag') && !$('smart-run-tag').value.trim()) {
    $('smart-run-tag').value = $('smart-material-tag').value.trim();
  }
}

function renderSmartModeHint(saved = false) {
  if (!exists('smart-mode-hint')) return;
  applySmartModeUi();
  syncSmartRunMode();
  syncSmartRunFiltersFromStrategy();
  const cfg = collectSmart();
  const strategy = cfg.strategy || {};
  const mode = strategy.mode || 'ratio_smart_mix';
  const status = saved ? '已保存' : '未保存';
  if (mode === 'date_sequential_all') {
    const order = strategy.date_order === 'asc' ? '从旧到新' : '从新到旧';
    const dateMode = strategy.name_parse_filter_enabled ? '素材名称解析日期/剪辑' : '千川平台创建时间';
    $('smart-mode-hint').innerHTML = `当前策略（${status}）：模式二按 <strong>${escapeHtml(smartDateRangeSummary(strategy.date_range, strategy.date_start, strategy.date_end))}</strong>、<strong>${escapeHtml(order)}</strong> 加素材；日期依据：<strong>${escapeHtml(dateMode)}</strong>，并尽量覆盖每个剪辑。`;
    return;
  }
  if (mode === 'matrix_manual') {
    $('smart-mode-hint').innerHTML = `当前策略（${status}）：手动确认矩阵，只按你勾选的计划、商品入口和素材生成真实上传清单。`;
    return;
  }
  $('smart-mode-hint').innerHTML = `当前策略（${status}）：模式一按 <strong>${Math.round(strategy.old_material_ratio * 100)}%</strong> 老素材、<strong>${Math.round(strategy.hot_material_ratio * 100)}%</strong> 跑量素材、<strong>${Math.round(strategy.new_material_ratio * 100)}%</strong> 新素材补量；${strategy.weekly_spend_weight_enabled ? '本周高消耗素材类型会提高权重。' : '本周高消耗权重未启用。'}`;
}

function collectMapping(includeEnabled = true) {
  const tags = exists('mapping-tags') ? ($('mapping-tags').value || '').split(',').map((x) => x.trim()).filter(Boolean) : [];
  return {
    account_uuid: smartAccountUuid(),
    plan_id: exists('smart-plan-id') ? $('smart-plan-id').value.trim() : '',
    plan_name: exists('smart-plan-name') ? $('smart-plan-name').value.trim() : '',
    enabled: includeEnabled ? (exists('smart-link-tag') && $('smart-link-tag').checked) : true,
    links: [{
      product_id: exists('mapping-product-id') ? $('mapping-product-id').value.trim() : '',
      product_url: exists('mapping-product-url') ? $('mapping-product-url').value.trim() : '',
      product_name: exists('mapping-product-name') ? $('mapping-product-name').value.trim() : '',
      enabled: true,
      allowed_tags: tags,
    }],
  };
}

async function saveMapping() {
  const res = await api('py_save_plan_link_tag_mapping', collectMapping(true));
  renderJson('mapping-result', res);
  toast(textStatus(res));
}

function materialKey(item) {
  return String(item.material_id || item.qianchuan_material_id || item.video_id || item.video_search_key || item.material_name || item.file_name || '');
}

function smartIsoDate(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

function addSmartDays(date, days) {
  const copy = new Date(date);
  copy.setDate(copy.getDate() + days);
  return copy;
}

function smartDateCodeToIso(value) {
  const match = String(value || '').trim().match(/^d(\d{1,2})[._-](\d{1,2})$/i);
  if (!match) return '';
  const date = new Date(new Date().getFullYear(), Number(match[1]) - 1, Number(match[2]));
  if (Number.isNaN(date.getTime())) return '';
  return smartIsoDate(date);
}

function parseSmartDateText(value) {
  const text = String(value || '').trim();
  if (!text) return '';
  const dateCode = smartDateCodeToIso(text);
  if (dateCode) return dateCode;
  const full = text.match(/(20\d{2})[-_.年]?(\d{1,2})[-_.月]?(\d{1,2})/);
  if (full) return `${full[1]}-${String(full[2]).padStart(2, '0')}-${String(full[3]).padStart(2, '0')}`;
  if (/^\d{10,13}$/.test(text)) {
    const date = new Date(Number(text.length === 13 ? text : `${text}000`));
    if (!Number.isNaN(date.getTime())) return smartIsoDate(date);
  }
  const date = new Date(text.replace('T', ' ').replace(/\+08:00$/, ''));
  return Number.isNaN(date.getTime()) ? '' : smartIsoDate(date);
}

function smartPlatformMaterialDate(item) {
  const values = [item.created_time, item.created_at, item.upload_time, item.modified_at, item.fetched_at];
  for (const value of values) {
    const parsed = parseSmartDateText(value);
    if (parsed) return parsed;
  }
  return '';
}

function smartParseMaterialName(item) {
  if (item.parsed && typeof item.parsed === 'object' && Object.keys(item.parsed).length) return item.parsed;
  const rawName = String(item.file_name || item.material_name || item.name || '').replace(/\.[^.]+$/, '');
  const regexText = (state.materialConfig || {}).name_parse_regex || '';
  const result = { raw_name: rawName, material_type: '', editor: '', operator: '', mix_id: '', r_index: '', date_code: '', tags: [], matched: false };
  if (!regexText || !rawName) return result;
  try {
    const jsRegex = regexText.replace(/\(\?P<([A-Za-z_][A-Za-z0-9_]*)>/g, '(?<$1>');
    const match = rawName.match(new RegExp(jsRegex));
    if (match) {
      Object.assign(result, match.groups || {});
      result.matched = true;
    }
  } catch (err) {
    result.parse_error = err.message;
  }
  return result;
}

function smartParsedMaterialDate(item) {
  const parsed = smartParseMaterialName(item);
  if (parsed && parsed.matched === false) return '';
  return parseSmartDateText(parsed.date_code || parsed.date || item.date_code || item.date);
}

function smartNameParseFilterEnabled(strategy = null) {
  const current = strategy || {};
  if (Object.prototype.hasOwnProperty.call(current, 'name_parse_filter_enabled')) return !!current.name_parse_filter_enabled;
  return exists('smart-name-parse-filter') ? $('smart-name-parse-filter').checked : false;
}

function smartMaterialDate(item, strategy = null) {
  if (smartNameParseFilterEnabled(strategy)) return smartParsedMaterialDate(item);
  return smartPlatformMaterialDate(item) || smartParsedMaterialDate(item);
}

function smartClipKey(item, strategy = null) {
  const parsed = smartParseMaterialName(item);
  if (smartNameParseFilterEnabled(strategy) && (!parsed || parsed.matched === false)) return '';
  const parts = [parsed.material_type, parsed.editor, parsed.operator, parsed.mix_id]
    .map((x) => String(x || '').trim())
    .filter(Boolean);
  if (parts.length) return parts.join('|');
  const name = String(item.file_name || item.material_name || item.name || '').trim();
  const named = name.match(/([A-Za-z]{1,4})([\u4e00-\u9fa5A-Za-z])([\u4e00-\u9fa5A-Za-z])([A-Za-z]+\d+)/);
  if (named) return `${named[1]}|${named[2]}|${named[3]}|${named[4]}`;
  return name
    .replace(/\.(mp4|mov|mkv|avi)$/i, '')
    .replace(/^\d+[.、\s_-]+/, '')
    .replace(/(20\d{2})[-_.年]?\d{1,2}[-_.月]?\d{1,2}/g, '')
    .replace(/\bd\d{1,2}[._-]\d{1,2}\b/ig, '')
    .replace(/[_\-\s]+/g, '') || 'unknown';
}

function normalizeSmartMaterial(item, strategy = null) {
  return {
    ...item,
    material_id: item.material_id || item.qianchuan_material_id || item.video_id || item.video_search_key,
    qianchuan_material_id: item.qianchuan_material_id || item.material_id || item.video_id || item.video_search_key,
    video_search_key: item.video_search_key || item.qianchuan_material_id || item.material_id || item.material_name,
    file_name: item.file_name || item.material_name || item.name || item.title || item.qianchuan_material_id || item.material_id,
    source: item.source || item.material_source || 'qianchuan_video_library',
    parsed: smartParseMaterialName(item),
    material_date: smartMaterialDate(item, strategy),
    clip_key: smartClipKey(item, strategy),
  };
}

function smartCandidateScore(item, strategy = null) {
  const cost = Number(String(item.cost || item.stat_cost || item.consume || '').replace(/,/g, '')) || 0;
  const roi = Number(String(item.roi || '').replace(/,/g, '')) || 0;
  const date = smartMaterialDate(item, strategy);
  const ageBoost = date ? Math.max(0, 30 - Math.abs((new Date(smartIsoDate(new Date())) - new Date(date)) / 86400000)) : 0;
  return cost + roi + ageBoost;
}

function coverSmartClips(materials, batchSize, forceAllClips = false, strategy = null) {
  const selected = [];
  const usedKeys = new Set();
  const usedClips = new Set();
  const limit = forceAllClips ? Math.max(batchSize, new Set(materials.map((item) => smartClipKey(item, strategy)).filter(Boolean)).size) : batchSize;
  for (const item of materials) {
    const key = materialKey(item);
    const clip = smartClipKey(item, strategy);
    if (!key || usedKeys.has(key) || usedClips.has(clip)) continue;
    selected.push(item);
    usedKeys.add(key);
    usedClips.add(clip);
    if (selected.length >= limit) return selected;
  }
  for (const item of materials) {
    const key = materialKey(item);
    if (!key || usedKeys.has(key)) continue;
    selected.push(item);
    usedKeys.add(key);
    if (selected.length >= limit) return selected;
  }
  return selected;
}

function selectDateSequentialMaterials(materials, strategy, batchSize) {
  const { start, end } = smartDateRangeBounds(strategy.date_range || smartSelectedDateRange(), strategy.date_start || smartSelectedDateStart(), strategy.date_end || smartSelectedDateEnd());
  const rows = materials
    .map((item) => normalizeSmartMaterial(item, strategy))
    .filter((item) => item.material_date && item.material_date >= start && item.material_date <= end)
    .sort((a, b) => {
      const dir = strategy.date_order === 'asc' ? 1 : -1;
      return dir * (`${a.material_date}|${smartClipKey(a, strategy)}|${smartCandidateScore(a, strategy)}`.localeCompare(`${b.material_date}|${smartClipKey(b, strategy)}|${smartCandidateScore(b, strategy)}`));
    });
  return coverSmartClips(rows, batchSize, true, strategy);
}

function selectRatioSmartMaterials(materials, strategy, batchSize) {
  const rows = materials.map((item) => normalizeSmartMaterial(item, strategy));
  const today = smartIsoDate(new Date());
  const oldCount = Math.round(batchSize * Number(strategy.old_material_ratio ?? 0.2));
  const hotCount = Math.round(batchSize * Number(strategy.hot_material_ratio ?? 0.3));
  const newCount = Math.max(0, batchSize - oldCount - hotCount);
  const oldRows = rows.filter((item) => item.material_date && item.material_date < today);
  const newRows = rows.filter((item) => item.material_date === today || !(item.used_records || []).length);
  const hotRows = [...rows].sort((a, b) => smartCandidateScore(b, strategy) - smartCandidateScore(a, strategy));
  return coverSmartClips([...oldRows.slice(0, oldCount), ...hotRows.slice(0, hotCount), ...newRows.slice(0, newCount), ...rows], batchSize, false, strategy);
}

function planKey(item) {
  return String(item.plan_id || item.ad_id || item.adId || item.id || item.advertiser_id || '');
}

function planName(item) {
  return String(item.plan_name || item.name || item.title || item.ad_name || item.adName || item.campaign_name || planKey(item));
}

function isRunnablePlan(item) {
  const text = `${item.status || ''} ${item.delivery_status || ''} ${item.ad_status || ''} ${item.plan_status || ''} ${item.name || ''} ${item.plan_name || ''} ${item.ad_name || ''}`.toLowerCase();
  if (text.includes('暂停') || text.includes('已停') || text.includes('关闭') || text.includes('删除') || text.includes('审核失败') || text.includes('不可投')) return false;
  if (/(disabled|paused|closed|deleted|disable)/.test(text)) return false;
  return /(投放|运行|启用|生效|active|running|enable|投中)/.test(text) || !text.trim();
}

function selectedSmartPlans() {
  const savedIds = (state.smartSelectedPlanIds || []).filter(Boolean);
  const domIds = Array.from(document.querySelectorAll('.smart-plan-check:checked')).map((x) => x.value);
  const selectedIds = new Set(domIds.length ? domIds : savedIds);
  if (domIds.length) state.smartSelectedPlanIds = domIds;
  let plans = (state.qianchuanPlans || []).filter((item) => selectedIds.has(planKey(item)));
  if (!plans.length && (state.qianchuanPlans || []).length) {
    const fallbackId = state.smartSelectedPlanIds[0] || planKey((state.qianchuanPlans || []).find(isRunnablePlan) || {});
    plans = (state.qianchuanPlans || []).filter((item) => planKey(item) === fallbackId).filter(isRunnablePlan);
  }
  if (!plans.length) {
    const id = exists('smart-plan-id') ? $('smart-plan-id').value.trim() : '';
    const name = exists('smart-plan-name') ? $('smart-plan-name').value.trim() : '';
    if (id) plans = [{ plan_id: id, plan_name: name }];
  }
  return plans.map((item) => ({ ...item, plan_id: planKey(item), plan_name: planName(item) }));
}

function selectedProductLinks() {
  const visibleLinks = visibleProductLinksForSelectedPlans();
  const checks = Array.from(document.querySelectorAll('.smart-link-check'));
  if (checks.length) {
    const selected = new Set(checks.filter((x) => x.checked).map((x) => x.value));
    state.smartSelectedLinkKeys = Array.from(selected);
    return visibleLinks.filter((item) => selected.has(productLinkKey(item)));
  }
  if (Array.isArray(state.smartSelectedLinkKeys)) {
    const selected = new Set(state.smartSelectedLinkKeys);
    return visibleLinks.filter((item) => selected.has(productLinkKey(item)));
  }
  return visibleLinks;
}

function selectedPlanIdSet() {
  return new Set(selectedSmartPlans().map((plan) => String(plan.plan_id || '')));
}

function productLinkKey(item) {
  return String(item && (item.__key || item.product_id || item.id || item.url || item.product_url || `idx-${item.product_index ?? ''}`) || '');
}

function isDeletedProductLink(item) {
  if (!item) return false;
  const text = [
    item.product_name,
    item.name,
    item.title,
    item.raw_text,
    item.status,
    item.review_status,
    item.source,
  ].filter(Boolean).join(' ');
  return !!(
    item.is_deleted
    || item.deleted
    || item.disabled
    || /已删除|deleted|removed/i.test(text)
  );
}

function visibleProductLinksForSelectedPlans() {
  const selectedIds = selectedPlanIdSet();
  if (!selectedIds.size) return [];
  return (state.productLinks || []).filter((item) => (
    selectedIds.has(String(item.plan_id || '')) && !isDeletedProductLink(item)
  ));
}

function defaultProductLinksForPlans(plans, loading = false) {
  return (plans || []).map((plan) => ({
    plan_id: plan.plan_id,
    plan_name: plan.plan_name,
    product_id: '',
    product_index: 0,
    product_name: loading ? '正在识别该计划的商品/素材入口' : '计划默认素材入口',
    product_url: '',
    source: loading ? 'plan_default_loading' : 'plan_default',
    __key: `${plan.plan_id}::default`,
  }));
}

function keepProductLinksForSelectedPlans() {
  const selectedIds = new Set(state.smartSelectedPlanIds || []);
  state.productLinks = (state.productLinks || []).filter((item) => selectedIds.has(String(item.plan_id || '')));
}

function selectedMaterialsForSmart() {
  const tag = smartMaterialTagValue();
  const batchSize = Number(exists('smart-batch-size') ? $('smart-batch-size').value || 100 : 100);
  const sourceMode = exists('smart-material-source') ? $('smart-material-source').value : 'qianchuan_video_library';
  const cfg = collectSmart();
  const strategy = cfg.strategy || {};
  const mode = strategy.mode || 'matrix_manual';
  let rows = sourceMode === 'local_registry' || sourceMode === 'mixed' ? [...(state.materialRegistry || [])] : [];
  const selectedVideoIds = new Set(state.qianchuanSelectedMaterialKeys || []);
  if (sourceMode !== 'local_registry') {
    let qianchuanRows = state.qianchuanVideoLibrary || [];
    if (mode === 'matrix_manual') {
      qianchuanRows = qianchuanRows.filter((item) => {
        const key = materialKey(item);
        if (selectedVideoIds.size) return selectedVideoIds.has(key);
        if (!tag) return false;
        return smartMaterialMatchesTags(item, tag);
      });
    }
    qianchuanRows = qianchuanRows.map((item) => normalizeSmartMaterial(item, strategy));
    rows = rows.concat(qianchuanRows);
  }
  rows = rows.map((item) => normalizeSmartMaterial(item, strategy));
  if (tag) {
    rows = rows.filter((item) => smartMaterialMatchesTags(item, tag));
  }
  const uniqueRows = [];
  const seen = new Set();
  for (const item of rows) {
    const key = materialKey(item);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    uniqueRows.push(item);
  }
  const dateRows = filterSmartMaterialsBySelectedDate(uniqueRows, smartSelectedDateRange(), strategy);
  if (mode === 'date_sequential_all') {
    return selectDateSequentialMaterials(dateRows, strategy, Math.max(batchSize, 1));
  }
  if (mode === 'ratio_smart_mix') {
    return selectRatioSmartMaterials(dateRows, strategy, Math.max(batchSize, 1));
  }
  const dir = smartSelectedDateOrder() === 'asc' ? 1 : -1;
  return dateRows
    .sort((a, b) => dir * String(smartMaterialDate(a, strategy) || '').localeCompare(String(smartMaterialDate(b, strategy) || '')))
    .slice(0, Math.max(batchSize, 1));
}

async function previewSmart() {
  const payload = await ensureSmartUploadReady(false);
  renderSmartTasks(payload.tasks);
  renderJson('smart-preview', { ok: payload.tasks.length > 0, message: '已生成待上传清单', data: payload });
}

async function uploadSelectedMaterials() {
  const prepared = await ensureSmartUploadReady(true);
  if (!prepared.tasks.length) return toast('没有可执行任务：请确认账号已登录、计划已拉取、视频库有素材');
  renderSmartTasks(prepared.tasks);
  renderJson('smart-preview', { ok: true, message: '真实执行前待上传清单已准备，请确认后输入二次确认文本', data: prepared });
  const confirm = confirmRealAction();
  if (!confirm) return;
  const payload = { ...prepared, ...confirm };
  if (!payload.tasks.length) return toast('请先选择计划、商品入口和素材，生成待上传清单');
  const res = await api('py_upload_material_to_plan', payload);
  renderJson('smart-preview', res);
  toast(uploadResultStatus(res, payload.tasks.length));
  await loadRuns();
  await loadSmartUploadRecords();
  await loadSystemLogs();
}

async function runSmartStep2SelectedMode() {
  const btn = exists('run-smart-step2-btn') ? $('run-smart-step2-btn') : null;
  const oldText = btn ? btn.textContent : '';
  if (btn) {
    btn.disabled = true;
    btn.textContent = '执行中...';
  }
  try {
    if (exists('smart-run-mode') && exists('smart-mode')) {
      $('smart-mode').value = $('smart-run-mode').value;
    }
    syncSmartDateHiddenFields();
    if (exists('smart-run-date-order') && exists('smart-date-order')) $('smart-date-order').value = $('smart-run-date-order').value;
    if (exists('smart-run-tag') && exists('smart-material-tag')) $('smart-material-tag').value = $('smart-run-tag').value.trim();
    renderSmartModeHint(false);
    setSmartTaskSummary('正在保存智能上素材配置...', 'info');
    const saveRes = await api('py_save_smart_material_config', collectSmart());
    if (saveRes.ok) state.smartConfig = saveRes.data || collectSmart();
    else setSmartTaskSummary(escapeHtml(textStatus(saveRes)), 'danger');
    const prepared = await ensureSmartUploadReady(true);
    renderSmartTasks(prepared.tasks);
    const materialCount = new Set((prepared.tasks || []).flatMap((task) => (task.materials || []).map(materialKey))).size;
    if (!prepared.tasks.length) {
      setSmartTaskSummary('没有可执行任务：请先勾选计划和可用商品入口，已删除商品不会参与上传或清理。', 'warning');
      return toast('没有可执行任务：请先勾选计划和商品入口');
    }
    if (!materialCount) {
      const fetchedCount = (state.qianchuanVideoLibrary || []).length;
      const message = `当前刷新到 ${fetchedCount} 条平台视频库素材，但没有命中标签「${smartMaterialTagValue() || '全部'}」和日期「${smartDateRangeSummary()}」`;
      setSmartTaskSummary(escapeHtml(message), 'warning');
      return toast(message);
    }
    renderJson('smart-preview', { ok: true, message: '已按第二步选择准备好智能任务，等待确认执行', data: prepared });
    const confirmed = confirmSmartAutoRun(prepared);
    if (!confirmed) {
      setSmartTaskSummary('已取消执行，待上传清单仍保留。', 'warning');
      return;
    }
    setSmartTaskSummary(`正在真实执行智能上素材：商品入口任务 ${prepared.tasks.length} 个，素材去重 ${materialCount} 条...`, 'info');
    const res = await api('py_upload_material_to_plan', { ...prepared, ...confirmed });
    renderJson('smart-preview', res);
    const detail = uploadResultDetail(res, prepared.tasks.length);
    setSmartTaskSummary(detail.html, (!res.ok || detail.failedCount) ? 'danger' : 'success');
    toast(uploadResultStatus(res, prepared.tasks.length));
    await loadRuns();
    await loadSmartUploadRecords();
    await loadSystemLogs();
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = oldText || '按选择模式执行';
    }
  }
}

async function ensureSmartUploadReady(forRun = false) {
  const accountUuid = smartAccountUuid();
  if (!accountUuid) {
    toast('请先选择千川账号');
    return buildSmartUploadPayload(forRun);
  }
  if (!state.qianchuanPlans.length) {
    await fetchPlans();
  } else {
    renderSmartPlans();
  }
  if (!selectedSmartPlans().length) {
    document.querySelectorAll('.smart-plan-check').forEach((x, idx) => { x.checked = idx < 1; });
    updatePlanRowSelection();
  }
  if (!visibleProductLinksForSelectedPlans().length && selectedSmartPlans().length) {
    await fetchProductLinks();
  }
  const sourceMode = exists('smart-material-source') ? $('smart-material-source').value : 'qianchuan_video_library';
  if (sourceMode !== 'local_registry' && (forRun || !state.qianchuanVideoLibrary.length)) {
    if (exists('smart-task-summary')) {
      $('smart-task-summary').innerHTML = forRun
        ? '执行前正在刷新千川平台视频库，确保使用最新上传素材...'
        : '已选择计划和商品入口，正在读取千川平台视频库素材...';
    }
    await fetchQianchuanVideoLibrary({
      quiet: true,
      forceLatest: true,
      ignoreKeyword: true,
      maxPages: forRun ? 10 : 2,
      pageSize: 50,
      captureSeconds: forRun ? 12 : 8,
    });
  }
  const payload = buildSmartUploadPayload(forRun);
  renderSmartTasks(payload.tasks);
  return payload;
}

async function reviewCheck() {
  const confirm = confirmRealAction();
  if (!confirm) return;
  const cfg = collectSmart();
  const autoCleanup = cfg.auto_review_cleanup || {};
  const res = await api('py_check_material_review_once', {
    config: cfg,
    auto_review_cleanup: autoCleanup,
    plan_ids: autoCleanup.plan_ids || (cfg.plan_scope || {}).plan_ids || [],
    product_ids: autoCleanup.product_ids || [],
    plan_id: cfg.plan_id,
    ...confirm,
  });
  renderJson('smart-preview', res);
  toast(textStatus(res));
}

async function cleanupMaterial() {
  const confirm = confirmRealAction();
  if (!confirm) return;
  const cfg = collectSmart();
  const res = await api('py_run_material_cleanup_once', { config: cfg, plan_id: cfg.plan_id, ...confirm });
  renderJson('smart-preview', res);
  toast(textStatus(res));
}

async function fetchPlans() {
  const accountUuid = smartAccountUuid();
  if (!accountUuid) return toast('请先选择千川账号');
  if (exists('smart-account')) $('smart-account').value = accountUuid;
  if (exists('smart-plan-body')) $('smart-plan-body').innerHTML = '<tr><td colspan="6">正在拉取计划...</td></tr>';
  const res = await api('py_get_qianchuan_plans', accountUuid);
  if (res.ok) {
    state.qianchuanPlans = Array.isArray(res.data) ? res.data : (res.data && res.data.plans) || [];
    const currentIds = new Set(state.smartSelectedPlanIds || []);
    const available = state.qianchuanPlans.map(planKey).filter(Boolean);
    state.smartSelectedPlanIds = available.filter((id) => currentIds.has(id));
    if (!state.smartSelectedPlanIds.length) {
      const firstRunnable = state.qianchuanPlans.find(isRunnablePlan) || state.qianchuanPlans[0];
      if (firstRunnable) state.smartSelectedPlanIds = [planKey(firstRunnable)];
    }
    renderSmartPlans();
    renderProductLinks();
    renderJson('smart-preview', res);
    toast(`已拉取计划 ${state.qianchuanPlans.length} 个`);
  } else {
    if (exists('smart-plan-body')) $('smart-plan-body').innerHTML = `<tr><td colspan="6">计划拉取失败：${escapeHtml(res.message || res.error || '')}</td></tr>`;
    renderJson('smart-preview', res);
    toast(textStatus(res));
  }
  await loadSystemLogs();
}

async function fetchProductLinks(options = {}) {
  const force = !!(options && options.force === true);
  const accountUuid = smartAccountUuid();
  const plans = selectedSmartPlans();
  if (!accountUuid || !plans.length) return toast('请先选择账号和计划');
  const cachedPlanIds = new Set((state.productLinks || []).map((item) => String(item.plan_id || '')));
  const plansToFetch = force ? plans : plans.filter((plan) => !cachedPlanIds.has(String(plan.plan_id || '')));
  if (!plansToFetch.length) {
    renderProductLinks();
    scheduleSmartTaskRefresh({ ensureMaterials: true });
    return;
  }
  const fetchingPlanIds = new Set(plansToFetch.map((plan) => String(plan.plan_id)));
  state.productLinkLoadingPlanIds = Array.from(new Set([...(state.productLinkLoadingPlanIds || []), ...fetchingPlanIds]));
  if (exists('smart-product-link-body')) {
    $('smart-product-link-body').innerHTML = `<div class="empty-state">正在识别 ${plansToFetch.length} 个计划的真实商品入口，已识别的入口会先显示。</div>`;
  }
  renderProductLinks();
  const allLinks = [];
  const res = await api('py_get_plan_product_links_batch', accountUuid, plansToFetch.map((plan) => ({
    plan_id: plan.plan_id,
    plan_name: plan.plan_name,
  })));
  const rows = res.ok ? ((res.data && res.data.links) || (Array.isArray(res.data) ? res.data : [])) : [];
  rows.forEach((row, idx) => {
    const plan = plansToFetch.find((item) => String(item.plan_id) === String(row.plan_id || '')) || plansToFetch[0] || {};
    const productId = String(row.product_id || row.id || '').trim();
    if (!productId || productId === String(plan.plan_id || row.plan_id || '')) return;
    allLinks.push({
      ...row,
      product_id: productId,
      product_index: row.product_index ?? row.index ?? idx,
      plan_id: row.plan_id || plan.plan_id,
      plan_name: row.plan_name || plan.plan_name,
      __key: `${row.plan_id || plan.plan_id}::${productId || row.product_url || row.url || `idx-${row.product_index ?? row.index ?? idx}`}`,
    });
  });
  const updatedPlanIds = new Set(allLinks.map((item) => String(item.plan_id || '')));
  state.productLinks = (state.productLinks || [])
    .filter((item) => !updatedPlanIds.has(String(item.plan_id || '')))
    .concat(allLinks);
  state.productLinkLoadingPlanIds = (state.productLinkLoadingPlanIds || []).filter((id) => !fetchingPlanIds.has(String(id)));
  renderProductLinks();
  renderJson('smart-preview', res.ok ? res : { ok: false, message: '商品入口拉取失败', data: res });
  toast(res.ok ? `已生成入口 ${allLinks.length} 个` : textStatus(res));
}

function renderProductLinks() {
  const visibleLinks = visibleProductLinksForSelectedPlans();
  if (exists('smart-product-link')) {
    const options = ['<option value="">自动选择商品入口</option>'].concat(visibleLinks.map((x) => {
      const value = x.product_id || x.id || x.product_url || x.url || x.name || '';
      const productIndex = x.product_index ?? x.index ?? '';
      const label = `${x.product_id || x.id || `入口 ${productIndex}`} ${x.product_name || x.name || ''}`.trim();
      return `<option value="${escapeAttr(value)}">${escapeHtml(label)}</option>`;
    }));
    $('smart-product-link').innerHTML = options.join('');
  }
  if (!exists('smart-product-link-body')) return;
  const selectedPlans = selectedSmartPlans();
  const loadingPlanIds = new Set(state.productLinkLoadingPlanIds || []);
  const loadingCards = selectedPlans
    .filter((plan) => loadingPlanIds.has(String(plan.plan_id)))
    .map((plan) => `<div class="selectable-row smart-link-card smart-link-loading">
      <div class="smart-link-plan-badge">正在识别：${escapeHtml(plan.plan_name || plan.plan_id || '')}</div>
      <div class="muted">${escapeHtml(plan.plan_id || '')}</div>
    </div>`);
  if (selectedPlans.length && !visibleLinks.length && !loadingCards.length) {
    $('smart-product-link-body').innerHTML = '<div class="empty-state">当前选中计划还没有识别到真实商品入口。点击“生成任务/真实执行”会先尝试重新识别；未识别成功不会生成错误入口。</div>';
    renderSmartTasks(buildSmartUploadPayload(false).tasks);
    renderProductLinkSyncPanel();
    return;
  }
  const linkCards = visibleLinks.map((x) => {
    const key = productLinkKey(x);
    const productId = x.product_id || x.id || '';
    const productIndex = x.product_index ?? x.index ?? '';
    const label = x.product_name || x.name || x.title || '计划默认素材入口';
    const sourceLabel = x.source || x.product_url || x.url || '-';
    const checked = !Array.isArray(state.smartSelectedLinkKeys) || state.smartSelectedLinkKeys.includes(key);
    return `<div class="selectable-row smart-link-row smart-link-card ${checked ? 'selected' : ''}" data-link-key="${escapeAttr(key)}">
      <input type="checkbox" class="smart-link-check" value="${escapeAttr(key)}" ${checked ? 'checked' : ''}>
      <div>
        <div class="smart-link-plan-badge">来自计划：${escapeHtml(x.plan_name || x.plan_id || '')}</div>
        <div class="smart-card-title">${escapeHtml(label)}</div>
        <div class="smart-card-id">商品ID：${escapeHtml(productId || `入口 ${productIndex || 1}`)}</div>
        <div class="smart-card-meta">
          <span>计划ID：${escapeHtml(x.plan_id || '')}</span>
          <span>序号：${escapeHtml(productIndex === '' ? '-' : productIndex)}</span>
          <span>来源：${escapeHtml(sourceLabel)}</span>
        </div>
      </div>
    </div>`;
  });
  $('smart-product-link-body').innerHTML = linkCards.concat(loadingCards).join('') || '<div class="empty-state">先选择左侧计划，系统只显示选中计划的商品入口。</div>';
  renderProductLinkSyncPanel();
  scheduleSmartTaskRefresh({ ensureMaterials: true });
}

function renderSmartPlans() {
  if (!exists('smart-plan-body')) return;
  const keyword = exists('smart-plan-filter') ? $('smart-plan-filter').value.trim() : '';
  const rows = (state.qianchuanPlans || []).filter((item) => {
    const text = `${planName(item)} ${planKey(item)} ${item.status || item.delivery_status || ''}`;
    return fuzzyIncludes(text, keyword);
  });
  $('smart-plan-body').innerHTML = rows.map((item) => {
    const id = planKey(item);
    const name = planName(item);
    const linkedCount = (state.productLinks || []).filter((x) => String(x.plan_id) === id && !isDeletedProductLink(x)).length;
    const checked = (state.smartSelectedPlanIds || []).includes(id) ? 'checked' : '';
    return `<div class="selectable-row smart-plan-row smart-plan-card ${checked ? 'selected' : ''}" data-plan-id="${escapeAttr(id)}">
      <input type="checkbox" class="smart-plan-check" value="${escapeAttr(id)}" ${checked}>
      <div>
        <div class="smart-card-title">${escapeHtml(name)}</div>
        <div class="smart-card-meta">
          <span class="smart-card-id">${escapeHtml(id)}</span>
          ${statusPill(item.status || item.delivery_status || item.ad_status || 'unknown')}
          <span>${escapeHtml(item.delivery_mode || item.bid_type || item.optimize_goal || item.setting || '-')}</span>
          <span>入口 ${linkedCount || '-'}</span>
        </div>
      </div>
    </div>`;
  }).join('') || '<div class="empty-state">暂无计划，请确认账号已登录。系统会在选择账号后自动加载。</div>';
}

function updatePlanRowSelection(changedInput = null) {
  const selected = new Set((state.smartSelectedPlanIds || []).filter(Boolean));
  const before = (state.smartSelectedPlanIds || []).join('|');
  if (changedInput && changedInput.value) {
    if (changedInput.checked) selected.add(changedInput.value);
    else selected.delete(changedInput.value);
  } else {
    document.querySelectorAll('.smart-plan-check:checked').forEach((x) => selected.add(x.value));
  }
  state.smartSelectedPlanIds = Array.from(selected);
  if (before !== state.smartSelectedPlanIds.join('|')) {
    state.smartSelectedLinkKeys = null;
  }
  const firstPlan = selectedSmartPlans()[0];
  if (firstPlan) {
    if (exists('smart-plan-id')) $('smart-plan-id').value = planKey(firstPlan);
    if (exists('smart-plan-name')) $('smart-plan-name').value = planName(firstPlan);
  }
  document.querySelectorAll('.smart-plan-row').forEach((row) => {
    const input = row.querySelector('.smart-plan-check');
    const checked = !!(input && selected.has(input.value));
    if (input) input.checked = checked;
    row.classList.toggle('selected', checked);
  });
  renderProductLinks();
}

function updateLinkRowSelection() {
  state.smartSelectedLinkKeys = Array.from(document.querySelectorAll('.smart-link-check:checked')).map((input) => input.value);
  document.querySelectorAll('.smart-link-row').forEach((row) => {
    const input = row.querySelector('.smart-link-check');
    row.classList.toggle('selected', !!(input && input.checked));
  });
  renderProductLinkSyncPanel();
}

function scheduleFetchProductLinks() {
  clearTimeout(smartProductFetchTimer);
  smartProductFetchTimer = setTimeout(() => {
    if (selectedSmartPlans().length) fetchProductLinks();
  }, 700);
}

function smartSourceNeedsVideoLibrary() {
  const sourceMode = exists('smart-material-source') ? $('smart-material-source').value : 'qianchuan_video_library';
  return sourceMode !== 'local_registry';
}

function scheduleSmartTaskRefresh(options = {}) {
  const ensureMaterials = !!options.ensureMaterials;
  renderSmartTasks(buildSmartUploadPayload(false).tasks);
  clearTimeout(smartTaskRefreshTimer);
  smartTaskRefreshTimer = setTimeout(async () => {
    if (
      ensureMaterials
      && smartAccountUuid()
      && selectedSmartPlans().length
      && selectedProductLinks().length
      && smartSourceNeedsVideoLibrary()
      && !(state.qianchuanVideoLibrary || []).length
    ) {
      if (exists('smart-task-summary')) {
        $('smart-task-summary').innerHTML = '已选择计划和商品入口，正在按当前智能模式读取素材并生成清单...';
      }
      await fetchQianchuanVideoLibrary({ quiet: true, maxPages: 1, pageSize: 30 });
    }
    renderSmartTasks(buildSmartUploadPayload(false).tasks);
  }, ensureMaterials ? 250 : 0);
}

async function loadSmartAccountWorkspace() {
  if (smartLoading) return;
  smartLoading = true;
  try {
    if (exists('smart-account')) $('smart-account').value = smartAccountUuid();
    state.qianchuanPlans = [];
    state.productLinks = [];
    state.qianchuanVideoLibrary = [];
    state.qianchuanVideoLibraryTotal = 0;
    state.qianchuanVideoLibraryKeyword = '';
    state.qianchuanVideoLibraryShowAll = false;
    state.qianchuanSelectedMaterialKeys = [];
    state.smartMaterialTags = [];
    state.smartSelectedPlanIds = [];
    state.smartSelectedLinkKeys = null;
    renderSmartPlans();
    renderProductLinks();
    renderQianchuanVideoLibrary();
    renderSmartMaterialTagOptions();
    renderSmartTasks([]);
    await fetchPlans();
    await fetchSmartMaterialTags({ quiet: true, capture_seconds: 3 });
  } finally {
    smartLoading = false;
  }
}

async function loadCachedQianchuanVideoLibrary() {
  state.qianchuanVideoLibrary = [];
  state.qianchuanVideoLibraryTotal = 0;
  state.qianchuanVideoLibraryKeyword = '';
  state.qianchuanVideoLibraryShowAll = false;
  state.qianchuanSelectedMaterialKeys = [];
  renderQianchuanVideoLibrary();
}

async function fetchQianchuanVideoLibrary(options = {}) {
  const accountUuid = smartAccountUuid();
  if (!accountUuid) return toast('请先选择千川账号');
  const maxPages = Math.max(1, Math.min(Number(options.maxPages || (exists('qcv-max-pages') ? $('qcv-max-pages').value : 1) || 1), 10));
  const pageSize = Math.max(10, Math.min(Number(options.pageSize || (exists('qcv-page-size') ? $('qcv-page-size').value : 30) || 30), 50));
  const keyword = options.ignoreKeyword ? '' : (options.keyword ?? (exists('qcv-keyword') ? $('qcv-keyword').value.trim() : ''));
  const payload = {
    keyword,
    max_pages: maxPages,
    page_size: pageSize,
    capture_seconds: Math.max(3, Math.min(Number(options.captureSeconds || options.capture_seconds || 8), 30)),
    force_latest: !!options.forceLatest,
  };
  if (!options.quiet) toast(`正在读取视频库：${maxPages} 页，每页 ${pageSize} 条`);
  const res = await api('py_fetch_qianchuan_video_library', accountUuid, payload);
  if (res.ok) {
    state.qianchuanVideoLibrary = (res.data && res.data.items) || [];
    state.qianchuanVideoLibraryTotal = Number((res.data && (res.data.total_count ?? res.data.total)) || state.qianchuanVideoLibrary.length || 0);
    state.qianchuanVideoLibraryKeyword = payload.keyword || '';
    state.qianchuanVideoLibraryShowAll = false;
    state.qianchuanSelectedMaterialKeys = [];
    renderQianchuanVideoLibrary();
    renderSmartMaterialTagOptions();
    renderJson('smart-preview', res);
    toast(`千川视频库总数 ${state.qianchuanVideoLibraryTotal} 条，已取回 ${state.qianchuanVideoLibrary.length} 条`);
  } else {
    renderJson('smart-preview', res);
    toast(textStatus(res));
  }
  await loadSystemLogs();
}

function renderQianchuanVideoLibrary() {
  if (exists('qcv-total-count')) $('qcv-total-count').textContent = String(state.qianchuanVideoLibraryTotal || (state.qianchuanVideoLibrary || []).length);
  if (exists('qcv-loaded-count')) $('qcv-loaded-count').textContent = String((state.qianchuanVideoLibrary || []).length);
  if (!exists('qcv-body')) return;
  let qcvBody = $('qcv-body');
  if (qcvBody.tagName !== 'DIV' || !qcvBody.classList.contains('qcv-card-grid')) {
    const replacement = document.createElement('div');
    replacement.id = 'qcv-body';
    replacement.className = 'qcv-card-grid';
    const oldWrap = qcvBody.closest('.table-wrap');
    if (oldWrap) oldWrap.replaceWith(replacement);
    else qcvBody.replaceWith(replacement);
    qcvBody = replacement;
  }
  const statusFilter = exists('qcv-status-filter') ? $('qcv-status-filter').value.trim() : '';
  const sourceFilter = exists('qcv-source-filter') ? $('qcv-source-filter').value.trim() : '';
  const tagFilter = exists('qcv-tag-filter') ? $('qcv-tag-filter').value.trim() : '';
  const keywordFilter = exists('qcv-keyword') ? $('qcv-keyword').value.trim() : state.qianchuanVideoLibraryKeyword || '';
  const matchedRows = (state.qianchuanVideoLibrary || []).filter((item) => {
    const statusText = qcvStatusText(item);
    const sourceText = qcvSourceText(item);
    const tagText = qcvTagsText(item);
    if (keywordFilter && !qcvKeywordMatches(item, keywordFilter)) return false;
    if (statusFilter && statusText !== statusFilter) return false;
    if (sourceFilter && sourceText !== sourceFilter) return false;
    if (tagFilter && !fuzzyIncludes(tagText, tagFilter)) return false;
    return true;
  });
  const visibleLimit = state.qianchuanVideoLibraryShowAll ? matchedRows.length : 30;
  const rows = matchedRows.slice(0, visibleLimit);
  if (exists('qcv-matched-count')) $('qcv-matched-count').textContent = String(matchedRows.length);
  if (exists('qcv-rendered-count')) $('qcv-rendered-count').textContent = String(rows.length);
  if (exists('qcv-show-all-btn')) {
    $('qcv-show-all-btn').classList.toggle('hidden-control', matchedRows.length <= 30);
    $('qcv-show-all-btn').textContent = state.qianchuanVideoLibraryShowAll ? '收起为前30条' : `显示全部${matchedRows.length}条`;
  }
  const selectedKeys = new Set(state.qianchuanSelectedMaterialKeys || []);
  qcvBody.innerHTML = rows.map((item) => {
    const key = materialKey(item);
    const statusText = qcvStatusText(item);
    const tagText = qcvTagsText(item);
    const chips = tagText === '-' ? '' : tagText.split('、').slice(0, 3).map((tag) => `<span class="qcv-chip">${escapeHtml(tag)}</span>`).join('');
    return `<label class="qcv-card" data-material-key="${escapeAttr(key)}">
      <input type="checkbox" class="qcv-item-check" value="${escapeAttr(key)}" ${selectedKeys.has(key) ? 'checked' : ''}>
      <div class="qcv-card-main">
        <div class="qcv-card-title">${escapeHtml(item.material_name || item.file_name || item.name || '-')}</div>
        <div class="qcv-card-id">${escapeHtml(item.qianchuan_material_id || item.material_id || item.video_id || '-')}</div>
        <div class="qcv-card-tags">
          ${chips || '<span class="qcv-chip">无标签</span>'}
        </div>
        <div class="qcv-card-meta-line">
          <span>${escapeHtml(qcvSourceText(item))}</span>
          <span>${escapeHtml(formatBeijingTime(item.created_time || item.fetched_at || ''))}</span>
        </div>
      </div>
      <div class="qcv-card-side">
        ${statusPill(statusText, qcvStatusClass(statusText))}
        <div class="qcv-card-metric">${escapeHtml(qcvMetricText(item))}</div>
      </div>
    </label>`;
  }).join('') || '<div class="empty-state">没有匹配的素材。可以调整筛选条件，或点击“刷新素材”。</div>';
  updateQcvSelectedCount();
}

function updateQcvSelectedCount() {
  const selected = new Set(state.qianchuanSelectedMaterialKeys || []);
  document.querySelectorAll('#qcv-body .qcv-item-check').forEach((input) => {
    if (input.checked) selected.add(input.value);
    else selected.delete(input.value);
  });
  state.qianchuanSelectedMaterialKeys = Array.from(selected);
  if (exists('qcv-selected-count')) {
    $('qcv-selected-count').textContent = String(state.qianchuanSelectedMaterialKeys.length);
  }
  document.querySelectorAll('.qcv-card').forEach((card) => {
    const input = card.querySelector('.qcv-item-check');
    card.classList.toggle('selected', !!(input && input.checked));
  });
}

function smartTaskProductLabel(link) {
  if (!link) return '计划默认素材入口';
  return link.product_name || link.name || link.title || link.product_id || link.id || link.product_url || link.url || '计划默认素材入口';
}

function materialsForProductLink(link, materials) {
  if (!(exists('smart-link-tag') && $('smart-link-tag').checked)) return materials;
  const manualTags = exists('mapping-tags') ? $('mapping-tags').value.split(',').map((x) => x.trim()).filter(Boolean) : [];
  const terms = [...manualTags, link.product_id || link.id || '']
    .join(' ')
    .split(/[\s,，、/_-]+/)
    .map((x) => x.trim())
    .filter((x) => x.length >= 2);
  if (!terms.length) return materials;
  const matched = materials.filter((item) => {
    const tags = Array.isArray(item.tags) ? item.tags.join(' ') : String(item.tags || '');
    const text = `${item.file_name || ''} ${item.material_name || ''} ${item.name || ''} ${item.qianchuan_material_id || ''} ${tags}`;
    return terms.some((term) => fuzzyIncludes(text, term));
  });
  return matched.length ? matched : materials;
}

function buildSmartUploadPayload(forRun = false) {
  const cfg = collectSmart();
  const materials = selectedMaterialsForSmart();
  const plans = selectedSmartPlans();
  let links = selectedProductLinks();
  const tasks = [];
  for (const plan of plans) {
    const planLinks = links.filter((link) => String(link.plan_id || plan.plan_id) === String(plan.plan_id));
    for (const link of planLinks) {
      const targetMaterials = materialsForProductLink(link, materials);
      tasks.push({
        account_uuid: cfg.account_uuid,
        plan_id: plan.plan_id,
        plan_name: plan.plan_name,
        product_link: {
          product_id: link.product_id || link.id || '',
          product_index: link.product_index ?? link.index ?? '',
          link_key: productLinkKey(link),
          product_url: link.product_url || link.url || '',
          product_name: smartTaskProductLabel(link),
          source: link.source || '',
        },
        materials: targetMaterials,
        material_source: cfg.material_source,
        allow_duplicate: exists('smart-allow-duplicate') && $('smart-allow-duplicate').checked,
      });
    }
  }
  state.smartTasks = tasks;
  return {
    account_uuid: cfg.account_uuid,
    config: cfg,
    tasks,
    materials,
    allow_duplicate: exists('smart-allow-duplicate') && $('smart-allow-duplicate').checked,
    sync_approved_materials_to_selected_links: exists('smart-sync-approved-links') ? $('smart-sync-approved-links').checked : true,
    dry_run: !forRun,
  };
}

function collectProductLinkSyncPayload(forRun = false) {
  const cfg = collectSmart();
  return {
    account_uuid: cfg.account_uuid,
    config: cfg,
    plans: selectedSmartPlans(),
    product_links: selectedProductLinks(),
    product_link_material_sync: cfg.product_link_material_sync || {},
    dry_run: !forRun,
  };
}

function productLinkSyncData(res) {
  if (!res) return null;
  if (res.ok && res.data) return res.data;
  return res.data || res;
}

function productLinkSyncEligiblePlanCount(links = selectedProductLinks()) {
  const byPlan = new Map();
  links.forEach((link) => {
    const planId = String(link.plan_id || '');
    if (!byPlan.has(planId)) byPlan.set(planId, 0);
    byPlan.set(planId, byPlan.get(planId) + 1);
  });
  return Array.from(byPlan.values()).filter((count) => count >= 2).length;
}

function renderProductLinkSyncPanel(res = state.productLinkSyncPreview) {
  if (!exists('product-link-sync-panel')) return;
  const syncCfg = (state.smartConfig || {}).product_link_material_sync || {};
  const plans = selectedSmartPlans();
  const links = selectedProductLinks();
  const eligiblePlanCount = productLinkSyncEligiblePlanCount(links);
  const canSync = eligiblePlanCount > 0;
  const enabled = !!syncCfg.enabled;
  if (exists('product-link-sync-status')) {
    $('product-link-sync-status').textContent = enabled ? '已开启' : '未开启';
    $('product-link-sync-status').className = enabled ? 'status-pill status-success' : 'status-pill status-muted';
  }
  if (exists('product-link-sync-toggle-btn')) {
    $('product-link-sync-toggle-btn').textContent = enabled ? '关闭同步' : '开启同步';
    $('product-link-sync-toggle-btn').className = enabled ? 'btn btn-danger' : 'btn btn-secondary';
  }
  if (exists('preview-product-link-sync-btn')) $('preview-product-link-sync-btn').disabled = !canSync || !plans.length;
  if (exists('run-product-link-sync-btn')) $('run-product-link-sync-btn').disabled = !enabled || !canSync || !plans.length;
  if (exists('product-link-sync-summary')) {
    const planText = plans.length ? `${plans.length} 个计划` : '未选择计划';
    const linkText = `${links.length} 个商品入口`;
    const readyText = eligiblePlanCount ? `${eligiblePlanCount} 个计划可同步` : '同一计划下至少选择 2 个入口后可同步';
    $('product-link-sync-summary').innerHTML = `已选择 <strong>${escapeHtml(planText)}</strong>、<strong>${escapeHtml(linkText)}</strong>；${escapeHtml(readyText)}。`;
  }
  renderProductLinkSyncResult(res);
}

function renderProductLinkSyncResult(res) {
  if (!exists('product-link-sync-result')) return;
  const data = productLinkSyncData(res);
  if (!data) {
    $('product-link-sync-result').innerHTML = '';
    return;
  }
  const plans = data.plan_results || [];
  const status = data.status || (res && res.ok ? 'success' : 'failed');
  const planRows = plans.map((item) => `<div class="smart-link-sync-row">
    <div>
      <strong>${escapeHtml(item.plan_name || item.plan_id || '-')}</strong>
      <span>${escapeHtml(item.message || item.status || '')}</span>
    </div>
    <div class="smart-upload-stats">
      <span class="stat">入口 ${Number(item.link_count || 0)}</span>
      <span class="stat success">过审 ${Number(item.approved_material_count || 0)}</span>
      <span class="stat">补齐 ${Number(item.add_count || 0)}</span>
    </div>
  </div>`).join('');
  $('product-link-sync-result').innerHTML = `<div class="smart-link-sync-overview ${escapeAttr(status)}">
    <div class="smart-upload-record-head">
      <div>
        <strong>${escapeHtml(data.message || (status === 'preview' ? '同步预览完成' : '同步执行结果'))}</strong>
        <div class="muted">计划 ${Number(data.plan_count || 0)} / 入口 ${Number(data.link_count || 0)} / 预计补齐 ${Number(data.add_count || 0)} / 已读取素材 ${Number(data.material_row_count || 0)}</div>
      </div>
      ${statusPill(status === 'preview' ? '预览' : status, status === 'preview' ? 'status-info' : '')}
    </div>
    ${planRows ? `<div class="smart-link-sync-plan-list">${planRows}</div>` : ''}
  </div>`;
}

async function saveProductLinkSyncEnabled(enabled) {
  const cfg = collectSmart();
  const links = selectedProductLinks();
  if (enabled && productLinkSyncEligiblePlanCount(links) < 1) {
    toast('请在同一个计划下至少选择 2 个商品入口后再开启同步');
    return;
  }
  cfg.product_link_material_sync = {
    ...(cfg.product_link_material_sync || {}),
    enabled,
    account_uuid: cfg.account_uuid,
    plan_ids: (cfg.plan_scope || {}).plan_ids || [],
    product_link_keys: links.map(productLinkKey).filter(Boolean),
    product_ids: links.map((link) => link.product_id || link.id || '').filter(Boolean),
    interval_minutes: Number(exists('product-link-sync-interval') ? $('product-link-sync-interval').value || 60 : 60),
  };
  const res = await api('py_save_smart_material_config', cfg);
  if (res.ok) state.smartConfig = res.data || cfg;
  renderProductLinkSyncPanel();
  toast(res.ok ? (enabled ? '商品入口素材同步已开启' : '商品入口素材同步已关闭') : textStatus(res));
  return !!res.ok;
}

async function toggleProductLinkMaterialSync() {
  const enabled = !!(((state.smartConfig || {}).product_link_material_sync || {}).enabled);
  await saveProductLinkSyncEnabled(!enabled);
}

async function previewProductLinkMaterialSync() {
  if (!smartAccountUuid()) return toast('请先选择千川账号');
  if (!visibleProductLinksForSelectedPlans().length && selectedSmartPlans().length) await fetchProductLinks({ force: true });
  const payload = collectProductLinkSyncPayload(false);
  if (productLinkSyncEligiblePlanCount(payload.product_links || []) < 1) return toast('请在同一个计划下至少选择 2 个商品入口');
  state.productLinkSyncPreview = { ok: true, data: { status: 'running', message: '正在读取计划素材并计算差集...' } };
  renderProductLinkSyncPanel(state.productLinkSyncPreview);
  const res = await api('py_preview_product_link_material_sync', collectProductLinkSyncPayload(false));
  state.productLinkSyncPreview = res;
  renderProductLinkSyncPanel(res);
  renderJson('smart-preview', res);
  toast(textStatus(res));
  await loadSystemLogs();
}

async function runProductLinkMaterialSync() {
  const syncCfg = (state.smartConfig || {}).product_link_material_sync || {};
  if (!syncCfg.enabled) return toast('请先开启商品入口素材同步');
  if (!visibleProductLinksForSelectedPlans().length && selectedSmartPlans().length) await fetchProductLinks({ force: true });
  const payload = collectProductLinkSyncPayload(true);
  if (!payload.account_uuid) return toast('请先选择千川账号');
  if (productLinkSyncEligiblePlanCount(payload.product_links || []) < 1) return toast('请在同一个计划下至少选择 2 个商品入口');
  const confirm = confirmRealAction();
  if (!confirm) return;
  const saved = await saveProductLinkSyncEnabled(true);
  if (!saved) return;
  state.productLinkSyncPreview = { ok: true, data: { status: 'running', message: '正在真实同步商品入口素材...' } };
  renderProductLinkSyncPanel(state.productLinkSyncPreview);
  const res = await api('py_run_product_link_material_sync', { ...collectProductLinkSyncPayload(true), ...confirm });
  state.productLinkSyncPreview = res;
  renderProductLinkSyncPanel(res);
  renderJson('smart-preview', res);
  toast(textStatus(res));
  await loadRuns();
  await loadSmartUploadRecords();
  await loadSystemLogs();
}

function updateSmartInlineStatus(tasks = state.smartTasks || []) {
  if (!exists('smart-product-link-body')) return;
  let status = $('smart-auto-task-status');
  if (!status) {
    status = document.createElement('div');
    status.id = 'smart-auto-task-status';
    status.className = 'notice';
    $('smart-product-link-body').insertAdjacentElement('beforebegin', status);
  }
  const cfg = collectSmart();
  const modeMap = {
    ratio_smart_mix: '智能比例补量',
    date_sequential_all: '按日期覆盖剪辑',
    matrix_manual: '手动确认矩阵',
  };
  const planCount = new Set((tasks || []).map((task) => task.plan_id)).size;
  const linkCount = (tasks || []).length || selectedProductLinks().length;
  const materialCount = new Set((tasks || []).flatMap((task) => (task.materials || []).map(materialKey))).size;
  const tagText = smartMaterialTagValue() || '全部标签';
  const dateText = smartDateRangeSummary();
  const dateModeText = smartNameParseFilterEnabled(cfg.strategy || {}) ? '命名解析日期/剪辑' : '平台创建时间';
  const orderText = smartDateOrderLabel(smartSelectedDateOrder());
  const cleanupEnabled = exists('smart-auto-review-cleanup') && $('smart-auto-review-cleanup').checked;
  if (!selectedSmartPlans().length) {
    status.textContent = '请选择计划，系统会自动识别商品入口。';
    return;
  }
  if (!linkCount) {
    status.textContent = '已选择计划，正在等待商品入口。';
    return;
  }
  status.innerHTML = `已选 <strong>${planCount || selectedSmartPlans().length}</strong> 个计划、<strong>${linkCount}</strong> 个商品入口；当前模式：<strong>${escapeHtml(modeMap[(cfg.strategy || {}).mode] || (cfg.strategy || {}).mode || '-')}</strong>；标签：<strong>${escapeHtml(tagText)}</strong>；日期：<strong>${escapeHtml(dateText)}</strong>；日期依据：<strong>${escapeHtml(dateModeText)}</strong>；顺序：<strong>${escapeHtml(orderText)}</strong>；不过审自动清理：<strong>${cleanupEnabled ? '已开启' : '已关闭'}</strong>；已匹配 <strong>${materialCount}</strong> 条素材。`;
}

function renderSmartTasks(tasks = state.smartTasks || []) {
  state.smartTasks = tasks || [];
  updateSmartInlineStatus(state.smartTasks);
  if (exists('smart-task-summary')) {
    $('smart-task-summary').className = 'notice';
    const planCount = new Set((tasks || []).map((task) => task.plan_id)).size;
    const materialCount = new Set((tasks || []).flatMap((task) => (task.materials || []).map(materialKey))).size;
    const addCount = (tasks || []).reduce((sum, task) => sum + ((task.materials || []).length), 0);
    if ((tasks || []).length && materialCount === 0) {
      $('smart-task-summary').innerHTML = `已选择 <strong>${planCount}</strong> 个计划、<strong>${tasks.length}</strong> 个商品入口，但当前智能模式还没有匹配到可上传素材。`;
    } else {
      $('smart-task-summary').innerHTML = `待执行 <strong>${planCount}</strong> 个计划、<strong>${tasks.length}</strong> 个商品入口，素材去重 <strong>${materialCount}</strong> 条，预计添加 <strong>${addCount}</strong> 次。`;
    }
  }
  if (!exists('smart-task-body')) return;
  renderSmartUploadRecords(state.smartUploadRecords || []);
}

function renderSmartUploadRecords(rows = state.smartUploadRecords || []) {
  if (!exists('smart-task-body')) return;
  const accountUuid = smartAccountUuid();
  const selectedPlans = new Set((state.smartSelectedPlanIds || []).map(String));
  const visibleRows = (rows || [])
    .filter((row) => !accountUuid || row.account_uuid === accountUuid)
    .filter((row) => !selectedPlans.size || selectedPlans.has(String(row.plan_id || '')));
  if (!visibleRows.length) {
    $('smart-task-body').innerHTML = '<div class="empty-state">暂无上传记录。点击第二步执行后会自动生成本次上传统计，详情里查看每条素材结果。</div>';
    return;
  }
  const expanded = new Set(state.smartExpandedUploadBatches || []);
  const groups = groupSmartUploadRecords(visibleRows).slice(0, 20);
  $('smart-task-body').innerHTML = groups.map((group) => {
    const isOpen = expanded.has(group.key);
    const status = group.failed ? 'failed' : (group.success ? 'success' : (group.skipped ? 'skipped' : 'pending'));
    const planText = group.planNames.length ? group.planNames.join('，') : `${group.planCount} 个计划`;
    const detailRows = group.rows.map((row) => renderSmartUploadRecordDetail(row)).join('');
    return `<div class="run-item smart-upload-batch ${escapeAttr(status)}">
      <div class="smart-upload-record-head">
        <div>
          <div class="time">${escapeHtml(group.startedAt || group.finishedAt || '')}</div>
          <strong>${escapeHtml(group.title)}</strong>
          <div class="muted">${escapeHtml(planText)} · ${group.productCount} 个商品入口 · ${group.total} 条素材</div>
        </div>
        ${statusPill(status)}
      </div>
      <div class="smart-upload-stats">
        <span class="stat success">成功 ${group.success}</span>
        <span class="stat skipped">跳过 ${group.skipped}</span>
        <span class="stat failed">失败 ${group.failed}</span>
        <span class="stat">覆盖剪辑 ${group.clipCount}</span>
      </div>
      <div class="smart-card-meta">
        <span>时间：${escapeHtml(group.startedAt || '-')} 至 ${escapeHtml(group.finishedAt || group.startedAt || '-')}</span>
        <span>日期策略：${escapeHtml(group.reason || '-')}</span>
      </div>
      <div class="actions smart-upload-batch-actions">
        <button class="btn btn-secondary btn-small" type="button" data-smart-upload-detail="${escapeAttr(group.key)}">${isOpen ? '收起详情' : '查看详情'}</button>
      </div>
      <div class="smart-upload-detail ${isOpen ? '' : 'hidden-control'}">${detailRows}</div>
    </div>`;
  }).join('');
}

function groupSmartUploadRecords(rows) {
  const sorted = [...(rows || [])].sort((a, b) => String(b.execution_started_at || b.started_at || b.finished_at || '').localeCompare(String(a.execution_started_at || a.started_at || a.finished_at || '')));
  const groups = new Map();
  sorted.forEach((row) => {
    const productId = row.product_id || ((row.product_link || {}).product_id) || '';
    const started = String(row.execution_started_at || row.started_at || '').slice(0, 16);
    const key = row.execution_id || [row.account_uuid, row.plan_id, productId, started].join('|');
    if (!groups.has(key)) {
      groups.set(key, { key, rows: [], planNames: new Set(), planIds: new Set(), productIds: new Set(), clips: new Set(), startedAt: '', finishedAt: '', success: 0, skipped: 0, failed: 0, reason: '' });
    }
    const group = groups.get(key);
    group.rows.push(row);
    if (row.plan_name) group.planNames.add(row.plan_name);
    if (row.plan_id) group.planIds.add(row.plan_id);
    if (productId) group.productIds.add(productId);
    if (row.clip_key) group.clips.add(row.clip_key);
    if (row.selected_reason && !group.reason) group.reason = row.selected_reason;
    const startedAt = row.execution_started_at || row.started_at || '';
    const finishedAt = row.finished_at || row.started_at || '';
    if (!group.startedAt || (startedAt && startedAt < group.startedAt)) group.startedAt = startedAt;
    if (!group.finishedAt || (finishedAt && finishedAt > group.finishedAt)) group.finishedAt = finishedAt;
    if (row.status === 'success') group.success += 1;
    else if (row.status === 'skipped') group.skipped += 1;
    else group.failed += 1;
  });
  return Array.from(groups.values()).map((group) => ({
    ...group,
    rows: group.rows.sort((a, b) => String(b.started_at || '').localeCompare(String(a.started_at || ''))),
    planNames: Array.from(group.planNames).slice(0, 3),
    planCount: group.planIds.size || group.planNames.size || 1,
    productCount: group.productIds.size || 1,
    clipCount: group.clips.size,
    total: group.rows.length,
    title: `上传统计：${group.success} 成功 / ${group.skipped} 跳过 / ${group.failed} 失败`,
  }));
}

function renderSmartUploadRecordDetail(row) {
  const product = row.product_name || row.product_id || ((row.product_link || {}).product_name) || ((row.product_link || {}).product_id) || '-';
  const material = row.material_name || row.file_name || row.qianchuan_material_id || row.material_id || '-';
  const detail = row.error || row.message || row.selected_reason || row.source || '';
  return `<div class="smart-upload-detail-row">
    <div class="time">${escapeHtml(row.started_at || row.finished_at || '')}</div>
    <div class="smart-upload-record-head">
      <strong>${escapeHtml(material)}</strong>
      ${statusPill(row.status || '-')}
    </div>
    <div class="muted">${escapeHtml(row.plan_name || row.plan_id || '')}</div>
    <div>${escapeHtml(product)}</div>
    <div class="smart-card-meta">
      <span>素材ID：${escapeHtml(row.qianchuan_material_id || row.material_id || '-')}</span>
      <span>入口：${escapeHtml(row.product_id || ((row.product_link || {}).product_id) || '-')}</span>
      ${detail ? `<span>${escapeHtml(detail)}</span>` : ''}
    </div>
  </div>`;
}

async function loadSmartUploadRecords() {
  const res = await api('py_get_upload_runs', 100);
  if (!res.ok) return;
  state.smartUploadRecords = res.data || [];
  renderSmartUploadRecords(state.smartUploadRecords);
}

async function loadRuns() {
  const [reports, alerts, materials, uploads] = await Promise.all([
    api('py_get_report_runs', 50),
    api('py_get_alert_runs', 50),
    api('py_get_smart_material_runs', 50),
    api('py_get_upload_runs', 50),
  ]);
  const rows = [
    ...((reports.data || []).map((x) => ({ ...x, type: x.type || 'report' }))),
    ...((alerts.data || []).map((x) => ({ ...x, type: x.type || 'alert' }))),
    ...((materials.data || []).map((x) => ({ ...x, type: x.type || 'smart_material' }))),
    ...((uploads.data || []).map((x) => ({ ...x, type: x.type || 'material_upload' }))),
  ].sort((a, b) => String(b.started_at || b.created_at || b.sent_at || '').localeCompare(String(a.started_at || a.created_at || a.sent_at || '')));
  state.smartUploadRecords = uploads.data || [];
  renderSmartUploadRecords(state.smartUploadRecords);
  renderRuns('all-runs', rows);
}

function renderRuns(id, rows) {
  if (!exists(id)) return;
  const filtered = runFilter === 'all' ? rows : rows.filter((r) => r.type === runFilter);
  $(id).innerHTML = filtered.map((r) => `
    <div class="run-item">
      <div class="time">${escapeHtml(r.started_at || r.created_at || r.sent_at || '')}</div>
      <strong>${escapeHtml(r.type || '')} ${escapeHtml(r.status || '')}</strong>
      <div>${escapeHtml(r.source || r.account_uuid || '')}</div>
      <div>${escapeHtml(r.error || r.message || r.rule_name || r.run_id || '')}</div>
    </div>`).join('') || '<p>暂无记录</p>';
}

async function clearRuns(kind) {
  const map = { report: 'py_clear_report_runs', alert: 'py_clear_alert_runs', material: 'py_clear_smart_material_runs' };
  const res = await api(map[kind]);
  toast(textStatus(res));
  await loadRuns();
}

async function startScheduler() {
  const confirm = confirmRealAction();
  if (!confirm) return;
  const res = await api('py_start_scheduler', confirm);
  toast(textStatus(res));
  await loadDashboard();
}

async function stopScheduler() {
  const res = await api('py_stop_scheduler');
  toast(textStatus(res));
  await loadDashboard();
}

async function setSilentMode() {
  const enabled = exists('silent-mode-toggle') ? $('silent-mode-toggle').checked : false;
  const res = await api('py_set_headless_mode', enabled);
  toast(textStatus(res));
  await loadDashboard();
}

async function openDataDir() {
  const res = await api('py_open_data_dir');
  toast(textStatus(res));
}

async function loadConfigStatus() {
  const res = await api('py_get_config_file_status');
  if (!res.ok || !exists('config-status-body')) return;
  $('config-status-body').innerHTML = (res.data || []).map((row) => (
    `<tr><td>${escapeHtml(row.name)}</td><td>${row.exists ? '是' : '否'}</td><td>${row.size}</td><td>${escapeHtml(row.modified_at)}</td></tr>`
  )).join('');
}

async function loadSelectors() {
  if (!exists('qianchuan-selectors')) return;
  const res = await api('py_get_qianchuan_selectors');
  if (res.ok) $('qianchuan-selectors').value = JSON.stringify(res.data || {}, null, 2);
}

async function saveSelectors() {
  try {
    const value = JSON.parse($('qianchuan-selectors').value || '{}');
    const res = await api('py_save_qianchuan_selectors', value);
    toast(textStatus(res));
  } catch (err) {
    toast(`选择器 JSON 格式错误：${err.message}`);
  }
}

async function selectorTest(kind) {
  const accountUuid = exists('probe-account') ? $('probe-account').value : ((state.accounts[0] || {}).uuid || '');
  let res;
  if (kind === 'account') res = await api('py_fetch_qianchuan_account_info', accountUuid);
  if (kind === 'plan') res = await api('py_get_qianchuan_plans', accountUuid);
  if (kind === 'upload') res = await api('py_run_system_self_check');
  renderJson('selector-test-result', res);
  toast(textStatus(res));
}

async function loadApiRules() {
  if (!exists('qianchuan-api-rules')) return;
  const res = await api('py_get_qianchuan_api_rules');
  if (res.ok) {
    state.apiRules = res.data || {};
    $('qianchuan-api-rules').value = JSON.stringify(state.apiRules, null, 2);
  }
}

async function saveApiRules() {
  try {
    const value = JSON.parse($('qianchuan-api-rules').value || '{}');
    const res = await api('py_save_qianchuan_api_rules', value);
    toast(textStatus(res));
  } catch (err) {
    toast(`API 规则 JSON 格式错误：${err.message}`);
  }
}

function renderProbeAccountOptions() {
  if (!exists('probe-account')) return;
  const current = $('probe-account').value;
  $('probe-account').innerHTML = (state.accounts || []).map((acc) => (
    `<option value="${escapeAttr(acc.uuid)}">${escapeHtml(acc.name || acc.uuid)}</option>`
  )).join('');
  if (current) $('probe-account').value = current;
}

async function startProbe() {
  const accountUuid = exists('probe-account') ? $('probe-account').value : '';
  if (!accountUuid) return toast('请先选择探针账号');
  const seconds = Number(exists('probe-seconds') ? $('probe-seconds').value || 30 : 30);
  const res = await api('py_start_qianchuan_api_probe', accountUuid, seconds);
  renderJson('probe-result', res);
  toast(textStatus(res));
  await loadSystemLogs();
}

async function loadProbeResult() {
  const accountUuid = exists('probe-account') ? $('probe-account').value : '';
  if (!accountUuid) return toast('请先选择探针账号');
  const res = await api('py_get_qianchuan_api_probe_result', accountUuid);
  renderJson('probe-result', res);
}

async function runAcceptance(action) {
  const cfg = collectSmart();
  const firstAccount = state.accounts[0] || {};
  const firstTarget = activeTargets()[0] || {};
  let res;
  if (action === 'self-check') res = await api('py_run_system_self_check');
  if (action === 'feishu-status') res = await api('py_get_feishu_config');
  if (action === 'start-feishu-event') res = await api('py_start_feishu_event_client');
  if (action === 'test-feishu') res = await api('py_test_feishu_target', firstTarget);
  if (action === 'check-login') res = await api('py_check_account_login', cfg.account_uuid || firstAccount.uuid || '');
  if (action === 'plans') res = await api('py_get_qianchuan_plans', cfg.account_uuid || firstAccount.uuid || '');
  if (action === 'links') res = await api('py_get_plan_product_links', cfg.account_uuid || firstAccount.uuid || '', cfg.plan_id || '');
  if (action === 'scan-materials') res = await api('py_scan_material_library', { folder: exists('material-folder') ? $('material-folder').value : '' });
  if (['report', 'alert', 'smart', 'review', 'cleanup', 'full-chain'].includes(action)) {
    const confirm = confirmRealAction();
    if (!confirm) return;
    if (action === 'report') res = await api('py_run_report_once', { config: collectReport(), ...confirm });
    if (action === 'alert') res = await api('py_run_alert_check_once', { config: collectAlerts(), ...confirm });
    if (action === 'smart') res = await api('py_upload_material_to_plan', { ...buildSmartUploadPayload(true), ...confirm });
    if (action === 'review') res = await api('py_check_material_review_once', { config: cfg, plan_id: cfg.plan_id, ...confirm });
    if (action === 'cleanup') res = await api('py_run_material_cleanup_once', { config: cfg, plan_id: cfg.plan_id, ...confirm });
    if (action === 'full-chain') res = await api('py_run_full_chain_once', { config: cfg, account_uuid: cfg.account_uuid, plan_id: cfg.plan_id, ...confirm });
  }
  if (action === 'diagnostic') res = await api('py_export_diagnostic_report');
  renderJson('acceptance-result', res || { ok: false, message: '未知动作' });
  await loadSystemLogs();
}

async function reloadAll() {
  await loadAccounts();
  await loadFeishu();
  await Promise.all([
    loadDashboard(),
    loadReportConfig(),
    loadAlertConfig(),
    loadMaterialConfig(),
    loadSmartConfig(),
    loadConfigStatus(),
    loadSelectors(),
    loadApiRules(),
    loadSystemLogs(),
  ]);
}

function on(id, event, fn) {
  if (exists(id)) $(id).addEventListener(event, fn);
}

function bindEvents() {
  document.querySelectorAll('.nav-item').forEach((btn) => btn.addEventListener('click', () => showPanel(btn.dataset.panel)));
  on('refresh-btn', 'click', reloadAll);
  on('browser-status-btn', 'click', () => toast('浏览器环境会在登录/探针/真实执行时自动打开'));
  on('theme-toggle-btn', 'click', () => document.body.classList.toggle('dark'));
  on('silent-mode-toggle', 'change', setSilentMode);
  on('emergency-stop-btn', 'click', stopScheduler);
  on('add-account-btn', 'click', addAccount);
  on('refresh-qianchuan-realtime-btn', 'click', () => refreshQianchuanRealtime('__all__'));
  on('refetch-account-info-btn', 'click', refetchFirstAccountInfo);
  on('add-feishu-btn', 'click', addFeishu);
  on('save-feishu-btn', 'click', saveFeishu);
  on('start-feishu-event-btn', 'click', startFeishuEvent);
  on('stop-feishu-event-btn', 'click', stopFeishuEvent);
  on('refresh-feishu-event-btn', 'click', loadFeishuEventStatus);
  on('save-recent-chat-target-btn', 'click', () => saveRecentFeishuTarget('chat'));
  on('save-recent-user-target-btn', 'click', () => saveRecentFeishuTarget('user'));
  on('check-feishu-connection-btn', 'click', checkFeishuConnection);
  on('save-report-btn', 'click', saveReport);
  on('run-report-btn', 'click', runReport);
  on('add-alert-rule-btn', 'click', addAlertRule);
  on('save-alert-btn', 'click', saveAlerts);
  on('run-alert-btn', 'click', runAlerts);
  on('select-material-folder-btn', 'click', selectMaterialFolder);
  on('scan-material-btn', 'click', scanMaterial);
  on('save-material-config-btn', 'click', saveMaterialConfig);
  on('test-parse-btn', 'click', testParse);
  on('filter-material-btn', 'click', renderMaterialRows);
  on('save-smart-btn', 'click', saveSmart);
  on('run-smart-btn', 'click', uploadSelectedMaterials);
  on('run-smart-header-btn', 'click', uploadSelectedMaterials);
  on('run-smart-step2-btn', 'click', runSmartStep2SelectedMode);
  on('product-link-sync-toggle-btn', 'click', toggleProductLinkMaterialSync);
  on('preview-product-link-sync-btn', 'click', previewProductLinkMaterialSync);
  on('run-product-link-sync-btn', 'click', runProductLinkMaterialSync);
  on('product-link-sync-interval', 'change', () => renderProductLinkSyncPanel());
  on('fetch-plans-btn', 'click', fetchPlans);
  on('fetch-product-links-btn', 'click', () => fetchProductLinks({ force: true }));
  on('fetch-smart-tags-btn', 'click', () => fetchSmartMaterialTags());
  on('save-smart-cleanup-switch-btn', 'click', saveSmartCleanupSwitch);
  on('smart-automation-mode', 'change', () => {
    applySmartAutomationUi();
    scheduleSmartTaskRefresh({ ensureMaterials: true });
  });
  on('smart-auto-interval', 'input', applySmartAutomationUi);
  on('smart-start-automation-btn', 'click', startSmartAutomation);
  on('smart-stop-automation-btn', 'click', stopSmartAutomation);
  on('smart-auto-review-cleanup', 'change', () => {
    renderSmartTasks(buildSmartUploadPayload(false).tasks);
  });
  on('smart-run-tag-trigger', 'click', (event) => {
    event.preventDefault();
    toggleSmartTagMenu();
  });
  on('smart-run-date-trigger', 'click', (event) => {
    event.preventDefault();
    toggleSmartDatePicker();
  });
  on('smart-date-prev-year', 'click', () => shiftSmartDatePickerMonths(-12));
  on('smart-date-prev-month', 'click', () => shiftSmartDatePickerMonths(-1));
  on('smart-date-next-month', 'click', () => shiftSmartDatePickerMonths(1));
  on('smart-date-next-year', 'click', () => shiftSmartDatePickerMonths(12));
  on('smart-run-date-apply', 'click', () => toggleSmartDatePicker(false));
  on('smart-run-tag-search', 'input', renderSmartMaterialTagOptions);
  on('fetch-qcv-btn', 'click', fetchQianchuanVideoLibrary);
  on('qcv-search-btn', 'click', fetchQianchuanVideoLibrary);
  on('qcv-status-filter', 'change', renderQianchuanVideoLibrary);
  on('qcv-source-filter', 'change', renderQianchuanVideoLibrary);
  on('qcv-tag-filter', 'input', renderQianchuanVideoLibrary);
  on('qcv-keyword', 'keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      fetchQianchuanVideoLibrary();
    }
  });
  on('qcv-show-all-btn', 'click', () => {
    state.qianchuanVideoLibraryShowAll = !state.qianchuanVideoLibraryShowAll;
    renderQianchuanVideoLibrary();
  });
  on('build-smart-tasks-btn', 'click', previewSmart);
  on('render-plan-filter-btn', 'click', renderSmartPlans);
  on('smart-plan-filter', 'input', renderSmartPlans);
  on('smart-account-select', 'change', loadSmartAccountWorkspace);
  on('smart-material-source', 'change', async () => {
    if (smartAccountUuid() && $('smart-material-source').value !== 'local_registry' && !state.qianchuanVideoLibrary.length) {
      await fetchQianchuanVideoLibrary();
    }
    scheduleSmartTaskRefresh({ ensureMaterials: true });
  });
  ['smart-mode', 'smart-old-ratio', 'smart-hot-ratio', 'smart-new-ratio', 'smart-date-range', 'smart-date-order', 'smart-weekly-weight'].forEach((id) => {
    on(id, 'change', () => {
      renderSmartModeHint(false);
      scheduleSmartTaskRefresh({ ensureMaterials: true });
    });
    on(id, 'input', () => {
      renderSmartModeHint(false);
      scheduleSmartTaskRefresh({ ensureMaterials: true });
    });
  });
  on('smart-run-mode', 'change', () => {
    if (exists('smart-mode')) $('smart-mode').value = $('smart-run-mode').value;
    renderSmartModeHint(false);
    scheduleSmartTaskRefresh({ ensureMaterials: true });
  });
  ['smart-run-tag', 'smart-run-date-range', 'smart-run-date-order', 'smart-name-parse-filter'].forEach((id) => {
    on(id, id === 'smart-run-tag' ? 'input' : 'change', () => {
      if (id === 'smart-run-tag' && exists('smart-material-tag')) $('smart-material-tag').value = $('smart-run-tag').value.trim();
      if (id === 'smart-run-date-range') syncSmartDateHiddenFields();
      if (id === 'smart-run-date-order' && exists('smart-date-order')) $('smart-date-order').value = $('smart-run-date-order').value;
      renderSmartModeHint(false);
      scheduleSmartTaskRefresh({ ensureMaterials: true });
    });
  });
  on('smart-select-all-plans-btn', 'click', () => {
    document.querySelectorAll('.smart-plan-check').forEach((x) => { x.checked = true; });
    state.smartSelectedPlanIds = Array.from(new Set([
      ...(state.smartSelectedPlanIds || []),
      ...Array.from(document.querySelectorAll('.smart-plan-check')).map((x) => x.value),
    ]));
    updatePlanRowSelection();
    scheduleFetchProductLinks();
    scheduleSmartTaskRefresh({ ensureMaterials: true });
  });
  on('select-all-qcv-btn', 'click', () => {
    document.querySelectorAll('#qcv-body .qcv-item-check').forEach((x) => { x.checked = true; });
    updateQcvSelectedCount();
    renderSmartTasks(buildSmartUploadPayload(false).tasks);
  });
  on('clear-qcv-selection-btn', 'click', () => {
    state.qianchuanSelectedMaterialKeys = [];
    document.querySelectorAll('#qcv-body .qcv-item-check').forEach((x) => { x.checked = false; });
    updateQcvSelectedCount();
    renderSmartTasks(buildSmartUploadPayload(false).tasks);
  });
  on('smart-scan-btn', 'click', scanMaterial);
  on('smart-select-btn', 'click', previewSmart);
  on('smart-upload-btn', 'click', uploadSelectedMaterials);
  on('smart-review-btn', 'click', reviewCheck);
  on('smart-cleanup-btn', 'click', cleanupMaterial);
  on('smart-clear-log-btn', 'click', clearSystemLogs);
  on('smart-plan-id', 'change', () => fetchProductLinks({ force: true }));
  on('review-check-btn', 'click', reviewCheck);
  on('cleanup-btn', 'click', cleanupMaterial);
  on('save-mapping-btn', 'click', saveMapping);
  on('clear-report-runs-btn', 'click', () => clearRuns('report'));
  on('clear-alert-runs-btn', 'click', () => clearRuns('alert'));
  on('clear-material-runs-btn', 'click', () => clearRuns('material'));
  on('start-scheduler-btn', 'click', startScheduler);
  on('stop-scheduler-btn', 'click', stopScheduler);
  on('open-data-dir-btn', 'click', openDataDir);
  on('reload-all-btn', 'click', reloadAll);
  on('save-selectors-btn', 'click', saveSelectors);
  on('test-account-selector-btn', 'click', () => selectorTest('account'));
  on('test-plan-selector-btn', 'click', () => selectorTest('plan'));
  on('test-upload-selector-btn', 'click', () => selectorTest('upload'));
  on('start-probe-btn', 'click', startProbe);
  on('load-probe-result-btn', 'click', loadProbeResult);
  on('save-api-rules-btn', 'click', saveApiRules);
  on('export-logs-btn', 'click', exportSystemLogs);
  on('clear-logs-btn', 'click', clearSystemLogs);
  document.querySelectorAll('.acceptance-btn').forEach((btn) => btn.addEventListener('click', () => runAcceptance(btn.dataset.action)));
  document.querySelectorAll('.run-tab').forEach((btn) => btn.addEventListener('click', async () => {
    runFilter = btn.dataset.runFilter || 'all';
    document.querySelectorAll('.run-tab').forEach((x) => x.classList.toggle('active', x === btn));
    await loadRuns();
  }));
  document.addEventListener('change', (event) => {
    if (event.target && event.target.classList && event.target.classList.contains('qcv-item-check')) {
      updateQcvSelectedCount();
      renderSmartTasks(buildSmartUploadPayload(false).tasks);
    }
    if (event.target && event.target.classList && event.target.classList.contains('smart-tag-check')) {
      updateSmartMaterialTagsFromChecks();
    }
    if (event.target && event.target.classList && (event.target.classList.contains('smart-plan-check') || event.target.classList.contains('smart-link-check'))) {
      if (event.target.classList.contains('smart-plan-check')) {
        updatePlanRowSelection(event.target);
        scheduleFetchProductLinks();
      }
      if (event.target.classList.contains('smart-link-check')) updateLinkRowSelection();
      scheduleSmartTaskRefresh({ ensureMaterials: true });
    }
  });
  document.addEventListener('click', (event) => {
    const shortcut = event.target.closest && event.target.closest('[data-smart-date-shortcut]');
    if (shortcut) {
      const range = shortcut.dataset.smartDateShortcut;
      setSmartDateRange(range);
      if (range !== 'custom') toggleSmartDatePicker(false);
      return;
    }
    const day = event.target.closest && event.target.closest('[data-smart-date-day]');
    if (day) {
      chooseSmartCalendarDay(day.dataset.smartDateDay);
      return;
    }
    const uploadDetail = event.target.closest && event.target.closest('[data-smart-upload-detail]');
    if (uploadDetail) {
      const key = uploadDetail.dataset.smartUploadDetail;
      const expanded = new Set(state.smartExpandedUploadBatches || []);
      if (expanded.has(key)) expanded.delete(key);
      else expanded.add(key);
      state.smartExpandedUploadBatches = Array.from(expanded);
      renderSmartUploadRecords(state.smartUploadRecords || []);
      return;
    }
    const tagSelect = exists('smart-run-tag-select') ? $('smart-run-tag-select') : null;
    if (tagSelect && !tagSelect.contains(event.target)) toggleSmartTagMenu(false);
    const datePicker = exists('smart-run-date-picker') ? $('smart-run-date-picker') : null;
    if (datePicker && !datePicker.contains(event.target)) toggleSmartDatePicker(false);
    const planRow = event.target.closest && event.target.closest('.smart-plan-row');
    if (planRow && !event.target.closest('input,button,a,select,textarea')) {
      const input = planRow.querySelector('.smart-plan-check');
      if (input) {
        input.checked = !input.checked;
        input.dispatchEvent(new Event('change', { bubbles: true }));
      }
    }
    const linkRow = event.target.closest && event.target.closest('.smart-link-row');
    if (linkRow && !event.target.closest('input,button,a,select,textarea')) {
      const input = linkRow.querySelector('.smart-link-check');
      if (input) {
        input.checked = !input.checked;
        input.dispatchEvent(new Event('change', { bubbles: true }));
      }
    }
  });
}

Object.assign(window, {
  addAccount,
  editAccount,
  deleteAccount,
  openLogin,
  checkLogin,
  fetchAccountInfo,
  testFeishu,
  removeFeishu,
  removeAlertRule,
  renderQianchuanVideoLibrary,
  showPanel,
});

document.addEventListener('DOMContentLoaded', async () => {
  bindEvents();
  updateClock();
  await reloadAll();
  await refreshStartupData();
  if (smartAccountUuid()) loadSmartAccountWorkspace();
  setInterval(updateClock, 1000);
  setInterval(loadDashboard, 15000);
  setInterval(loadAccounts, 5000);
  setInterval(maybeAutoRefreshQianchuanRealtime, 30000);
  setInterval(loadSystemLogs, 6000);
});
