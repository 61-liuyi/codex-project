function installFeishuWizard() {
  const panel = document.getElementById('panel-feishu');
  if (!panel) return;
  panel.innerHTML = `
    <div class="page-header-card">
      <div class="page-icon">✦</div>
      <div>
        <h1 class="page-title">飞书机器人配置</h1>
        <p class="page-subtitle">配置消息发送、长连接事件接收、机器人回复和主动通知</p>
      </div>
      <button class="btn btn-secondary" id="feishu-copy-guide-btn">复制后台配置说明</button>
    </div>
    <div class="feishu-progress">
      <span>1 应用信息</span><span>2 权限订阅</span><span>3 长连接</span><span>4 主动目标</span><span>5 回复测试</span><span>6 连通检查</span>
    </div>

    <div class="card wizard-card">
      <div class="card-title">1. 飞书应用信息</div>
      <div class="card-body">
        <div class="grid two compact">
          <div class="form-row"><label class="form-label">App ID</label><input class="form-control" id="feishu-app-id" placeholder="cli_xxx"></div>
          <div class="form-row"><label class="form-label">App Secret</label><input class="form-control" id="feishu-app-secret" type="password" placeholder="本地保存，界面脱敏显示"></div>
          <div class="form-row"><label class="form-label">Encrypt Key</label><input class="form-control" id="feishu-encrypt-key" type="password"></div>
          <div class="form-row"><label class="form-label">Verification Token</label><input class="form-control" id="feishu-verification-token" type="password"></div>
          <div class="form-row"><label class="form-label">机器人名称</label><input class="form-control" id="feishu-bot-name" value="智贸千川控制台"></div>
        </div>
        <div class="actions"><button class="btn btn-primary" id="feishu-save-app-btn">保存应用信息</button></div>
      </div>
    </div>

    <div class="card wizard-card">
      <div class="card-title">2. 权限与事件订阅检查</div>
      <div class="card-body checklist-grid">
        ${[
          ['fs-check-bot-enabled', '已添加机器人能力'],
          ['fs-check-send-permission', '已开通发送消息权限'],
          ['fs-check-receive-permission', '已开通接收消息事件权限'],
          ['fs-check-long-connection', '事件订阅方式已选择长连接'],
          ['fs-check-message-event', '已订阅 im.message.receive_v1'],
          ['fs-check-bot-in-group', '已将机器人加入测试群'],
          ['fs-check-app-info', '已保存 App ID 和 App Secret'],
        ].map(([id, label]) => `<label class="check"><input type="checkbox" id="${id}"> ${label}</label>`).join('')}
        <div class="actions"><button class="btn btn-secondary" id="feishu-save-checklist-btn">保存检查进度</button></div>
      </div>
    </div>

    <div class="card wizard-card">
      <div class="card-title">3. 长连接事件接收</div>
      <div class="card-body">
        <label class="check"><input type="checkbox" id="feishu-event-enabled" checked> 启用长连接接收 im.message.receive_v1</label>
        <div class="actions">
          <button class="btn btn-primary" id="start-feishu-event-btn">启动长连接</button>
          <button class="btn btn-secondary" id="stop-feishu-event-btn">停止长连接</button>
          <button class="btn btn-secondary" id="feishu-refresh-event-btn">刷新最近事件</button>
          <button class="btn btn-danger" id="feishu-clear-event-btn">清空事件记录</button>
        </div>
        <pre id="feishu-event-status" class="log-panel compact-log"></pre>
        <div id="feishu-recent-ids" class="notice notice-success"></div>
        <div id="feishu-event-runs" class="run-list log-panel"></div>
      </div>
    </div>

    <div class="card wizard-card">
      <div class="card-title">4. 主动消息目标（message/create）</div>
      <div class="card-body">
        <div class="actions">
          <button class="btn btn-primary" id="feishu-save-chat-target-btn">把最近群聊保存为运营群</button>
          <button class="btn btn-secondary" id="feishu-save-user-target-btn">把最近发送人保存为管理员</button>
          <button class="btn btn-secondary" id="add-feishu-btn">手动添加目标</button>
          <button class="btn btn-primary" id="save-feishu-btn">保存目标配置</button>
        </div>
        <div class="table-wrap">
          <table class="table">
            <thead><tr><th>名称</th><th>发送对象</th><th>系统用途</th><th>启用</th><th>操作</th></tr></thead>
            <tbody id="feishu-list"></tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="card wizard-card">
      <div class="card-title">5. 机器人回复测试（message/reply）</div>
      <div class="card-body">
        <div class="notice notice-info">先在飞书里给机器人发送“帮助”。系统收到后会自动提取最近消息，下面按钮会直接用最近消息回复，不需要你填写 message_id。</div>
        <div class="actions">
          <button class="btn btn-primary" id="feishu-reply-help-btn">回复帮助说明</button>
          <button class="btn btn-secondary" id="feishu-reply-status-btn">回复状态结果</button>
        </div>
        <pre id="feishu-reply-result" class="log-panel compact-log"></pre>
      </div>
    </div>

    <div class="card wizard-card">
      <div class="card-title">6. 一键连通测试</div>
      <div class="card-body">
        <div class="actions">
          <button class="btn btn-primary" id="feishu-connection-check-btn">生成配置诊断报告</button>
          <button class="btn btn-secondary" id="feishu-test-create-btn">测试主动发送</button>
        </div>
        <pre id="feishu-connection-result" class="log-panel"></pre>
      </div>
    </div>
  `;
  if (!document.getElementById('feishu-wizard-style')) {
    const style = document.createElement('style');
    style.id = 'feishu-wizard-style';
    style.textContent = `
      .feishu-progress{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px;margin:12px 0 18px}
      .feishu-progress span{padding:10px 8px;border:1px solid #dbe6ef;border-radius:8px;background:#f8fafc;text-align:center;font-weight:700;color:#21415f}
      .wizard-card{margin-bottom:16px}
      .checklist-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
      .target-usage{display:flex;flex-wrap:wrap;gap:8px}
      .target-usage label{white-space:nowrap}
      #feishu-recent-ids{margin:12px 0}
    `;
    document.head.appendChild(style);
  }
}

function feishuApp() {
  return (state.feishuConfig && state.feishuConfig.app) || {};
}

function feishuChecklist() {
  return (state.feishuConfig && state.feishuConfig.setup_checklist) || {};
}

function feishuTargets() {
  state.feishuConfig = state.feishuConfig || {};
  state.feishuConfig.message_targets = state.feishuConfig.message_targets || state.feishuConfig.targets || [];
  return state.feishuConfig.message_targets;
}

function setChecked(id, value) {
  const el = document.getElementById(id);
  if (el) el.checked = Boolean(value);
}

function getChecked(id) {
  const el = document.getElementById(id);
  return Boolean(el && el.checked);
}

async function loadFeishuWizard() {
  const res = await api('py_get_feishu_config');
  if (!res.ok) return;
  state.feishuConfig = res.data || {};
  const app = feishuApp();
  if (exists('feishu-app-id')) $('feishu-app-id').value = app.app_id || state.feishuConfig.app_id || '';
  if (exists('feishu-app-secret')) $('feishu-app-secret').value = app.app_secret || state.feishuConfig.app_secret || '';
  if (exists('feishu-encrypt-key')) $('feishu-encrypt-key').value = app.encrypt_key || state.feishuConfig.encrypt_key || '';
  if (exists('feishu-verification-token')) $('feishu-verification-token').value = app.verification_token || state.feishuConfig.verification_token || '';
  if (exists('feishu-bot-name')) $('feishu-bot-name').value = app.bot_name || state.feishuConfig.bot_name || '智贸千川控制台';
  const checklist = feishuChecklist();
  setChecked('fs-check-bot-enabled', checklist.bot_enabled);
  setChecked('fs-check-send-permission', checklist.message_send_permission_enabled);
  setChecked('fs-check-receive-permission', checklist.message_receive_event_enabled);
  setChecked('fs-check-long-connection', checklist.long_connection_selected);
  setChecked('fs-check-message-event', checklist.message_receive_event_subscribed);
  setChecked('fs-check-bot-in-group', checklist.bot_added_to_group);
  setChecked('fs-check-app-info', checklist.app_info_saved);
  setChecked('feishu-event-enabled', ((state.feishuConfig.event_receive || {}).enabled !== false));
  renderFeishuWizardTargets();
  await refreshFeishuRuntime();
}

function renderFeishuWizardTargets() {
  if (!exists('feishu-list')) return;
  const targets = feishuTargets();
  $('feishu-list').innerHTML = targets.map((target, idx) => {
    const usage = new Set(target.usage || []);
    return `<tr>
      <td><input data-fs="${idx}" data-key="name" value="${escapeAttr(target.name || '')}"></td>
      <td>
        <select data-fs="${idx}" data-key="receive_id_type">
          ${['chat_id', 'open_id', 'user_id', 'email', 'webhook'].map((type) => `<option value="${type}" ${target.receive_id_type === type ? 'selected' : ''}>${type}</option>`).join('')}
        </select>
        <input data-fs="${idx}" data-key="receive_id" value="${escapeAttr(target.receive_id || target.chat_id || target.open_id || target.webhook_url || '')}" placeholder="系统可从最近消息一键保存">
      </td>
      <td class="target-usage">
        ${['report:日报', 'alert:预警', 'material:素材通知', 'system:系统通知'].map((item) => {
          const [value, label] = item.split(':');
          return `<label><input type="checkbox" data-fs-usage="${idx}" value="${value}" ${usage.has(value) ? 'checked' : ''}> ${label}</label>`;
        }).join('')}
      </td>
      <td><label class="check"><input type="checkbox" data-fs="${idx}" data-key="enabled" ${target.enabled !== false ? 'checked' : ''}> 启用</label></td>
      <td class="actions">
        <button class="btn btn-secondary small" onclick="testFeishuWizardTarget(${idx})">测试</button>
        <button class="btn btn-danger small" onclick="removeFeishuWizardTarget(${idx})">删除</button>
      </td>
    </tr>`;
  }).join('') || '<tr><td colspan="5">暂无目标。启动长连接后，在飞书里发送“帮助”，再点“一键保存”。</td></tr>';
}

function collectFeishuWizard() {
  const cfg = state.feishuConfig || {};
  cfg.app = {
    app_id: exists('feishu-app-id') ? $('feishu-app-id').value.trim() : '',
    app_secret: exists('feishu-app-secret') ? $('feishu-app-secret').value.trim() : '',
    encrypt_key: exists('feishu-encrypt-key') ? $('feishu-encrypt-key').value.trim() : '',
    verification_token: exists('feishu-verification-token') ? $('feishu-verification-token').value.trim() : '',
    bot_name: exists('feishu-bot-name') ? $('feishu-bot-name').value.trim() : '智贸千川控制台',
  };
  cfg.setup_checklist = {
    bot_enabled: getChecked('fs-check-bot-enabled'),
    message_send_permission_enabled: getChecked('fs-check-send-permission'),
    message_receive_event_enabled: getChecked('fs-check-receive-permission'),
    long_connection_selected: getChecked('fs-check-long-connection'),
    message_receive_event_subscribed: getChecked('fs-check-message-event'),
    bot_added_to_group: getChecked('fs-check-bot-in-group'),
    app_info_saved: getChecked('fs-check-app-info') || Boolean(cfg.app.app_id && cfg.app.app_secret),
  };
  cfg.event_receive = cfg.event_receive || {};
  cfg.event_receive.enabled = getChecked('feishu-event-enabled');
  cfg.event_receive.mode = 'long_connection';
  cfg.event_receive.subscribed_events = ['im.message.receive_v1'];
  const targets = feishuTargets();
  document.querySelectorAll('[data-fs]').forEach((el) => {
    const idx = Number(el.dataset.fs);
    const key = el.dataset.key;
    targets[idx][key] = el.type === 'checkbox' ? el.checked : el.value;
  });
  targets.forEach((target, idx) => {
    target.usage = Array.from(document.querySelectorAll(`[data-fs-usage="${idx}"]:checked`)).map((el) => el.value);
    target.type = target.receive_id_type;
    if (target.receive_id_type === 'chat_id') target.chat_id = target.receive_id;
    if (target.receive_id_type === 'open_id') target.open_id = target.receive_id;
    if (target.receive_id_type === 'webhook') target.webhook_url = target.receive_id;
  });
  cfg.message_targets = targets;
  cfg.targets = targets;
  cfg.default_report_target_ids = targets.filter((x) => (x.usage || []).includes('report')).map((x) => x.id);
  cfg.default_alert_target_ids = targets.filter((x) => (x.usage || []).includes('alert')).map((x) => x.id);
  cfg.default_material_target_ids = targets.filter((x) => (x.usage || []).includes('material')).map((x) => x.id);
  cfg.default_system_target_ids = targets.filter((x) => (x.usage || []).includes('system')).map((x) => x.id);
  state.feishuConfig = cfg;
  return cfg;
}

async function saveFeishuWizard() {
  const res = await api('py_save_feishu_config', collectFeishuWizard());
  toast(textStatus(res));
  await loadFeishuWizard();
}

function addFeishuWizardTarget() {
  feishuTargets().push({
    id: `target_${Date.now()}`,
    name: '运营群',
    receive_id_type: 'chat_id',
    receive_id: '',
    usage: ['report', 'alert', 'material', 'system'],
    enabled: true,
  });
  renderFeishuWizardTargets();
}

function removeFeishuWizardTarget(idx) {
  feishuTargets().splice(idx, 1);
  renderFeishuWizardTargets();
}

async function testFeishuWizardTarget(idx) {
  collectFeishuWizard();
  const target = feishuTargets()[idx];
  const res = await api('py_send_feishu_message_test', { target, content: '【智贸千川控制台｜测试】message/create 主动发送成功' });
  renderJson('feishu-connection-result', res);
  toast(textStatus(res));
}

async function refreshFeishuRuntime() {
  const [status, runs, ids] = await Promise.all([
    api('py_get_feishu_event_status'),
    api('py_get_feishu_event_runs', 20),
    api('py_get_recent_feishu_ids'),
  ]);
  if (status.ok) renderJson('feishu-event-status', status.data);
  if (runs.ok) renderRuns('feishu-event-runs', runs.data || []);
  if (ids.ok && exists('feishu-recent-ids')) {
    const data = ids.data || {};
    $('feishu-recent-ids').innerHTML = data.last_event_at
      ? `检测到最近消息：<strong>${escapeHtml(data.last_text || '-')}</strong><br>可保存的群聊：<code>${escapeHtml(data.last_chat_id || '-')}</code><br>可保存的发送人：<code>${escapeHtml(data.last_sender_open_id || '-')}</code>`
      : '还没有收到消息。启动长连接后，在飞书里给机器人发送“帮助”。';
  }
}

async function startFeishuWizardEvent() {
  await saveFeishuWizard();
  const res = await api('py_start_feishu_event_client');
  renderJson('feishu-event-status', res);
  toast(textStatus(res));
  await refreshFeishuRuntime();
}

async function stopFeishuWizardEvent() {
  const res = await api('py_stop_feishu_event_client');
  renderJson('feishu-event-status', res);
  toast(textStatus(res));
}

async function saveRecentFeishu(kind) {
  const payload = kind === 'chat'
    ? { kind: 'chat', name: '运营群', usage: ['report', 'alert', 'material', 'system'] }
    : { kind: 'admin', name: '管理员', usage: ['alert', 'system'] };
  const res = await api('py_save_recent_feishu_id_as_target', payload);
  renderJson('feishu-connection-result', res);
  toast(textStatus(res));
  await loadFeishuWizard();
}

async function replyRecentFeishu(type) {
  const content = type === 'status'
    ? '【智贸千川控制台｜状态】\n这是一条 message/reply 状态测试回复'
    : '【智贸千川控制台｜帮助】\n可用指令：状态、日报、预警、素材状态、运行记录、启动调度、停止调度、帮助';
  const res = await api('py_reply_feishu_message_test', { content });
  renderJson('feishu-reply-result', res);
  toast(textStatus(res));
}

async function runFeishuWizardCheck() {
  const res = await api('py_run_feishu_connection_check');
  renderJson('feishu-connection-result', res);
  toast(textStatus(res));
}

async function clearFeishuEvents() {
  const res = await api('py_clear_feishu_event_runs');
  toast(textStatus(res));
  await refreshFeishuRuntime();
}

function copyFeishuGuide() {
  const text = [
    '请在飞书开放平台完成：',
    '1. 添加机器人能力。',
    '2. 权限管理中开通消息发送和消息接收相关权限。',
    '3. 事件订阅中选择“使用长连接接收事件”。',
    '4. 订阅事件：im.message.receive_v1。',
    '5. 保存并发布应用。',
    '6. 将机器人添加到测试群。',
    '7. 回到智贸千川控制台点击“启动长连接”。',
    '8. 在飞书群里发送“帮助”，控制台会自动提取群聊和发送人信息。',
  ].join('\n');
  navigator.clipboard?.writeText(text);
  toast('已复制飞书后台配置说明');
}

function bindFeishuWizardEvents() {
  document.querySelectorAll('[data-panel="feishu"]').forEach((btn) => btn.addEventListener('click', () => {
    setTimeout(() => {
      const title = document.querySelector('#panel-feishu .page-title');
      if (title) title.textContent = '飞书机器人配置';
    }, 0);
  }));
  on('feishu-copy-guide-btn', 'click', copyFeishuGuide);
  on('feishu-save-app-btn', 'click', saveFeishuWizard);
  on('feishu-save-checklist-btn', 'click', saveFeishuWizard);
  on('start-feishu-event-btn', 'click', startFeishuWizardEvent);
  on('stop-feishu-event-btn', 'click', stopFeishuWizardEvent);
  on('feishu-refresh-event-btn', 'click', refreshFeishuRuntime);
  on('feishu-clear-event-btn', 'click', clearFeishuEvents);
  on('feishu-save-chat-target-btn', 'click', () => saveRecentFeishu('chat'));
  on('feishu-save-user-target-btn', 'click', () => saveRecentFeishu('user'));
  on('add-feishu-btn', 'click', addFeishuWizardTarget);
  on('save-feishu-btn', 'click', saveFeishuWizard);
  on('feishu-reply-help-btn', 'click', () => replyRecentFeishu('help'));
  on('feishu-reply-status-btn', 'click', () => replyRecentFeishu('status'));
  on('feishu-connection-check-btn', 'click', runFeishuWizardCheck);
  on('feishu-test-create-btn', 'click', () => testFeishuWizardTarget(0));
}

Object.assign(window, {
  loadFeishuWizard,
  saveFeishuWizard,
  testFeishuWizardTarget,
  removeFeishuWizardTarget,
});

document.addEventListener('DOMContentLoaded', async () => {
  installFeishuWizard();
  bindFeishuWizardEvents();
  await loadFeishuWizard();
  setTimeout(loadFeishuWizard, 1800);
});
