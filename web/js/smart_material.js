(function () {
  function getVideoKey(item) {
    return String(item.material_id || item.qianchuan_material_id || item.video_id || item.video_search_key || item.material_name || '');
  }

  function reviewText(item) {
    const code = String(item.audit_status_code || item.review_status || item.status || '');
    const map = { 1: '正常', 2: '需关注', 4: '可优化' };
    return map[code] || item.review_status || item.status || 'unknown';
  }

  function injectVideoLibraryPanel() {
    if (!exists('qcv-card')) {
      const panel = $('panel-smart');
      if (!panel) return;
      const anchor = panel.querySelector('.grid.two');
      const card = document.createElement('div');
      card.className = 'card';
      card.id = 'qcv-card';
      card.innerHTML = `
        <div class="card-header">
          <div>
            <div class="card-title">千川视频库素材</div>
            <div class="card-subtitle">读取当前千川户的视频库，按素材 ID、名称、标签参与智能上素材</div>
          </div>
          <div class="actions">
            <button class="btn btn-secondary" id="qcv-load-btn">读取缓存</button>
            <button class="btn btn-primary" id="qcv-fetch-btn">拉取视频库</button>
          </div>
        </div>
        <div class="card-body">
          <div class="inline-form">
            <input class="form-control" id="qcv-keyword" placeholder="按名称 / 素材 ID / 标签搜索">
            <input class="form-control" id="qcv-wait-seconds" type="number" min="3" max="30" value="8" title="等待页面接口返回的秒数">
            <button class="btn btn-secondary" id="qcv-select-all-btn">全选当前页</button>
            <button class="btn btn-secondary" id="qcv-clear-selected-btn">清空选择</button>
          </div>
          <div class="notice notice-warning" id="qcv-tip">拉取时会打开该账号的千川视频库页面；请先完成登录并关闭登录窗口。</div>
          <div class="table-wrap">
            <table class="table">
              <thead>
                <tr>
                  <th>选择</th>
                  <th>素材名称</th>
                  <th>素材 ID</th>
                  <th>标签</th>
                  <th>来源</th>
                  <th>消耗 / ROI</th>
                  <th>时长 / 尺寸</th>
                  <th>创建时间</th>
                </tr>
              </thead>
              <tbody id="qcv-body"></tbody>
            </table>
          </div>
        </div>`;
      if (anchor) anchor.insertAdjacentElement('afterend', card);
      else panel.appendChild(card);
    }
    bindVideoLibraryEvents();
  }

  function bindOnce(id, event, fn) {
    const el = $(id);
    if (!el || el.dataset.bound === '1') return;
    el.dataset.bound = '1';
    el.addEventListener(event, fn);
  }

  function bindVideoLibraryEvents() {
    bindOnce('qcv-fetch-btn', 'click', fetchQianchuanVideoLibrary);
    bindOnce('qcv-load-btn', 'click', loadQianchuanVideoLibrary);
    bindOnce('qcv-keyword', 'input', renderQianchuanVideoLibrary);
    bindOnce('smart-account', 'change', loadQianchuanVideoLibrary);
    bindOnce('qcv-select-all-btn', 'click', () => {
      document.querySelectorAll('.qcv-item-check').forEach((x) => { x.checked = true; });
      updateQcvTip();
    });
    bindOnce('qcv-clear-selected-btn', 'click', () => {
      document.querySelectorAll('.qcv-item-check').forEach((x) => { x.checked = false; });
      updateQcvTip();
    });
  }

  function selectedAccountUuid() {
    return (exists('smart-account') ? $('smart-account').value.trim() : '') || ((state.accounts[0] || {}).uuid || '');
  }

  async function fetchQianchuanVideoLibrary() {
    const accountUuid = selectedAccountUuid();
    if (!accountUuid) return toast('请先选择千川账户');
    const keyword = (exists('qcv-keyword') ? $('qcv-keyword').value.trim() : '') || (exists('smart-material-tag') ? $('smart-material-tag').value.trim() : '');
    const captureSeconds = Number(exists('qcv-wait-seconds') ? $('qcv-wait-seconds').value || 8 : 8);
    if (exists('qcv-tip')) $('qcv-tip').textContent = '正在打开千川视频库并读取素材列表...';
    const res = await api('py_fetch_qianchuan_video_library', accountUuid, { keyword, capture_seconds: captureSeconds });
    if (res.ok) {
      state.qianchuanVideoLibrary = (res.data && res.data.items) || [];
      renderQianchuanVideoLibrary();
    }
    renderJson('smart-preview', res);
    toast(textStatus(res));
    await loadSystemLogs();
  }

  async function loadQianchuanVideoLibrary() {
    const accountUuid = selectedAccountUuid();
    if (!accountUuid) return;
    const res = await api('py_get_qianchuan_video_library', accountUuid, 500);
    if (res.ok) {
      state.qianchuanVideoLibrary = res.data || [];
      renderQianchuanVideoLibrary();
    }
  }

  function renderQianchuanVideoLibrary() {
    if (!exists('qcv-body')) return;
    const keyword = exists('qcv-keyword') ? $('qcv-keyword').value.trim() : '';
    let rows = state.qianchuanVideoLibrary || [];
    if (keyword) {
      rows = rows.filter((item) => {
        const haystack = `${item.material_name || ''} ${item.name || ''} ${item.material_id || ''} ${item.qianchuan_material_id || ''} ${(item.tags || []).join(' ')}`;
        return haystack.includes(keyword);
      });
    }
    $('qcv-body').innerHTML = rows.map((item) => {
      const key = getVideoKey(item);
      const tags = (item.tags || []).join('、') || '-';
      const size = [item.duration, [item.width, item.height].filter(Boolean).join('x')].filter(Boolean).join(' / ');
      const spend = [item.cost ? `消耗 ${item.cost}` : '', item.roi ? `ROI ${item.roi}` : ''].filter(Boolean).join(' / ');
      return `<tr>
        <td><input class="qcv-item-check" type="checkbox" value="${escapeAttr(key)}" onchange="window.updateQcvTip && window.updateQcvTip()"></td>
        <td><strong>${escapeHtml(item.material_name || item.name || item.file_name || '-')}</strong><div class="muted">${escapeHtml(reviewText(item))}</div></td>
        <td><code>${escapeHtml(item.qianchuan_material_id || item.material_id || item.video_id || '-')}</code></td>
        <td>${escapeHtml(tags)}</td>
        <td>${escapeHtml(item.material_source || item.source || '-')}</td>
        <td>${escapeHtml(spend || '-')}</td>
        <td>${escapeHtml(size || '-')}</td>
        <td>${escapeHtml(item.created_time || item.fetched_at || '-')}</td>
      </tr>`;
    }).join('') || '<tr><td colspan="8">暂无视频库素材，请点击“拉取视频库”。</td></tr>';
    updateQcvTip();
  }

  function updateQcvTip() {
    if (!exists('qcv-tip')) return;
    const total = (state.qianchuanVideoLibrary || []).length;
    const selected = document.querySelectorAll('.qcv-item-check:checked').length;
    $('qcv-tip').textContent = total
      ? `已加载 ${total} 条千川视频库素材，当前勾选 ${selected} 条；如果不勾选但填写素材标签，上传时会自动选中标签匹配素材。`
      : '拉取时会打开该账号的千川视频库页面；请先完成登录并关闭登录窗口。';
  }

  window.fetchQianchuanVideoLibrary = window.fetchQianchuanVideoLibrary || fetchQianchuanVideoLibrary;
  window.loadQianchuanVideoLibrary = window.loadQianchuanVideoLibrary || loadQianchuanVideoLibrary;
  window.renderQianchuanVideoLibrary = window.renderQianchuanVideoLibrary || renderQianchuanVideoLibrary;
  window.updateQcvTip = window.updateQcvTip || updateQcvTip;

  document.addEventListener('DOMContentLoaded', () => {
    const smartPanel = $('panel-smart');
    if (smartPanel && smartPanel.dataset.smartWorkbench === '1') return;
    if (exists('qcv-body')) return;
    injectVideoLibraryPanel();
    setTimeout(loadQianchuanVideoLibrary, 1200);
  });
}());
