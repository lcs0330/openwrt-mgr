/* OpenWrt Manager console - vanilla JS, no build step. */
(function () {
  'use strict';

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));
  const state = { devices: [], statuses: {}, selected: new Set(), current: null, ws: null };

  function api(path, options) {
    return fetch(path, options).then((r) => {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      if (r.status === 204) return null;
      return r.json();
    });
  }

  function toast(msg) {
    const el = $('#toast');
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(toast._t);
    toast._t = setTimeout(() => { el.hidden = true; }, 2400);
  }

  function fmtUptime(sec) {
    if (!sec || sec < 0) return '—';
    const d = Math.floor(sec / 86400);
    const h = Math.floor((sec % 86400) / 3600);
    if (d) return d + '天 ' + h + '小时';
    return h + '小时 ' + Math.floor((sec % 3600) / 60) + '分';
  }

  function fmtBytes(n) {
    if (n === undefined || n === null) return '—';
    const u = ['B', 'KB', 'MB', 'GB'];
    let i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return n.toFixed(i ? 1 : 0) + ' ' + u[i];
  }

  /* ---------- load ---------- */
  async function loadDevices() {
    state.devices = await api('/api/devices');
    renderList();
    refreshStatuses();
  }

  async function refreshStatuses() {
    try {
      const rows = await api('/api/monitor');
      state.statuses = {};
      rows.forEach((r) => { state.statuses[r.id] = r; });
      renderList();
      updateSummary();
    } catch (e) {
      toast('状态刷新失败: ' + e.message);
    }
  }

  function updateSummary() {
    const total = state.devices.length;
    const online = state.devices.filter((d) => state.statuses[d.id] && state.statuses[d.id].status === 'online').length;
    $('#stat-total').textContent = total;
    $('#stat-online').textContent = online;
    $('#stat-offline').textContent = total - online;
  }

  /* ---------- device list ---------- */
  function renderList() {
    const grid = $('#device-list');
    const empty = $('#empty');
    grid.innerHTML = '';
    if (!state.devices.length) {
      empty.hidden = false;
      updateBatchBar();
      return;
    }
    empty.hidden = true;
    state.devices.forEach((d) => {
      const st = state.statuses[d.id] || {};
      const online = st.status === 'online';
      const card = document.createElement('article');
      card.className = 'device-card' + (state.selected.has(d.id) ? ' selectable' : '');
      card.innerHTML = `
        <label class="card-check"><input type="checkbox" ${state.selected.has(d.id) ? 'checked' : ''}></label>
        <div class="card-top">
          <div>
            <div class="card-name">${esc(d.name)}</div>
            <div class="card-host">${esc(d.host)}:${d.port}</div>
          </div>
          <span class="status ${online ? 'status-online' : 'status-offline'}">
            <span class="status-dot"></span>${online ? '在线' : '离线'}
          </span>
        </div>
        <div class="card-meta">
          <div class="meta-item"><span class="meta-key">型号</span><span class="meta-val">${esc(st.model || '—')}</span></div>
          <div class="meta-item"><span class="meta-key">固件</span><span class="meta-val">${esc(shortVer(st.version))}</span></div>
          <div class="meta-item"><span class="meta-key">运行</span><span class="meta-val">${fmtUptime(st.uptime)}</span></div>
        </div>
        <div class="card-actions">
          <button class="btn btn-quiet" data-open="${d.id}">管理</button>
          <button class="btn btn-quiet" data-act="wifi_on" data-id="${d.id}">WiFi 开</button>
          <button class="btn btn-quiet" data-act="wifi_off" data-id="${d.id}">WiFi 关</button>
          <button class="btn btn-danger" data-act="reboot" data-id="${d.id}">重启</button>
        </div>`;
      card.querySelector('.card-check input').addEventListener('change', (e) => {
        e.stopPropagation();
        if (e.target.checked) state.selected.add(d.id); else state.selected.delete(d.id);
        card.classList.toggle('selectable', e.target.checked);
        updateBatchBar();
      });
      card.querySelector('[data-open]').addEventListener('click', (e) => {
        e.stopPropagation(); openDrawer(d.id);
      });
      card.querySelectorAll('[data-act]').forEach((b) => {
        b.addEventListener('click', (e) => {
          e.stopPropagation();
          runAction([d.id], b.dataset.act);
        });
      });
      grid.appendChild(card);
    });
    updateBatchBar();
  }

  function shortVer(v) {
    if (!v) return '—';
    return String(v).split('/').pop().slice(0, 18);
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
  }

  function updateBatchBar() {
    const bar = $('#batchbar');
    bar.hidden = state.selected.size === 0;
    $('#batch-count').textContent = '已选 ' + state.selected.size + ' 台';
  }

  async function runAction(ids, action) {
    const label = { reboot: '重启', restart_network: '重启网络', wifi_on: '开启 WiFi', wifi_off: '关闭 WiFi' }[action];
    if (action === 'reboot' && !confirm('确定要重启选中的 ' + ids.length + ' 台设备吗？')) return;
    toast('正在执行: ' + label + '…');
    try {
      const results = await api('/api/actions/batch', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids, action })
      });
      const ok = results.filter((r) => r.ok).length;
      toast(label + ' 完成: ' + ok + '/' + results.length + ' 成功');
      setTimeout(refreshStatuses, 1500);
    } catch (e) {
      toast('操作失败: ' + e.message);
    }
  }

  /* ---------- drawer ---------- */
  function openDrawer(id) {
    state.current = state.devices.find((d) => d.id === id);
    if (!state.current) return;
    $('#drawer-title').textContent = state.current.name;
    $('#drawer-host').textContent = state.current.host + ':' + state.current.port;
    $('#drawer').hidden = false;
    $('#drawer-backdrop').hidden = false;
    closeTerminal();
    switchTab('overview');
    loadOverview(id);
    fillEditForm(state.current);
  }

  function closeDrawer() {
    $('#drawer').hidden = true;
    $('#drawer-backdrop').hidden = true;
    closeTerminal();
    state.current = null;
  }

  function switchTab(name) {
    $$('.tab').forEach((t) => t.classList.toggle('active', t.dataset.tab === name));
    $$('.panel').forEach((p) => p.classList.toggle('active', p.id === 'panel-' + name));
    if (name === 'terminal') {
      // terminal opens on demand via input focus
    } else {
      closeTerminal();
    }
  }

  async function loadOverview(id) {
    const panel = $('#panel-overview');
    panel.innerHTML = '<p class="muted">正在读取设备状态…</p>';
    try {
      const r = await api('/api/monitor/' + id);
      if (!r.ok) { panel.innerHTML = '<p class="msg">连接失败: ' + esc(r.error) + '</p>'; return; }
      const s = r.sysinfo || {};
      const mem = s.memory || {};
      const total = mem.total || 0;
      const free = mem.free || 0;
      const usedPct = total ? Math.round((total - free) / total * 100) : 0;
      const load = (s.loadavg || [])[0];
      panel.innerHTML = `
        <dl class="kv">
          <dt>主机名</dt><dd>${esc(s.hostname || '—')}</dd>
          <dt>型号</dt><dd>${esc(s.model || '—')}</dd>
          <dt>固件版本</dt><dd>${esc(s.version || '—')}</dd>
          <dt>运行时间</dt><dd>${fmtUptime(s.uptime)}</dd>
          <dt>本地时间</dt><dd>${esc(s.localtime || '—')}</dd>
        </dl>
        <div class="section-title">系统负载</div>
        ${barRow('负载 (1m)', load === undefined ? 0 : Math.min(100, load * 100), load === undefined ? '—' : load)}
        ${barRow('内存占用', usedPct, usedPct + '%')}
        <div class="section-title">网络接口</div>
        <div id="iface-list"><p class="muted">加载中…</p></div>
        <div class="panel-actions">
          <button class="btn btn-quiet" data-act="wifi_on">开启 WiFi</button>
          <button class="btn btn-quiet" data-act="wifi_off">关闭 WiFi</button>
          <button class="btn btn-quiet" data-act="restart_network">重启网络</button>
          <button class="btn btn-danger" data-act="reboot">重启设备</button>
        </div>`;
      panel.querySelectorAll('[data-act]').forEach((b) => {
        b.addEventListener('click', () => runAction([id], b.dataset.act));
      });
      loadInterfaces(id);
    } catch (e) {
      panel.innerHTML = '<p class="msg">读取失败: ' + esc(e.message) + '</p>';
    }
  }

  function barRow(label, pct, text) {
    return `<div class="bar-row">
      <span class="bar-label">${esc(label)}</span>
      <span class="bar-track"><span class="bar-fill" style="width:${Math.max(0, Math.min(100, pct))}%"></span></span>
      <span class="bar-val">${esc(text)}</span>
    </div>`;
  }

  async function loadInterfaces(id) {
    try {
      const r = await api('/api/monitor/' + id + '/traffic');
      const box = $('#iface-list');
      if (!box) return;
      if (!r.ok || !r.interfaces.length) { box.innerHTML = '<p class="muted">无接口数据</p>'; return; }
      box.innerHTML = r.interfaces.map((i) => `
        <div class="bar-row">
          <span class="bar-label">${esc(i.name)} ${i.up ? '↑' : '↓'}</span>
          <span class="bar-val" style="text-align:left;flex:1">RX ${fmtBytes(i.rx_bytes)} · TX ${fmtBytes(i.tx_bytes)}</span>
        </div>`).join('');
    } catch (e) { /* ignore */ }
  }

  function fillEditForm(d) {
    const f = $('#edit-form');
    f.name.value = d.name;
    f.host.value = d.host;
    f.port.value = d.port;
    f.username.value = d.username;
    f.password.value = '';
    f.ssh_port.value = d.ssh_port;
    f.use_https.checked = d.use_https;
    $('#edit-msg').textContent = d.has_password ? '凭据已加密保存，留空则不修改。' : '尚未保存密码，部分功能不可用。';
  }

  /* ---------- terminal ---------- */
  const termEl = $('#terminal');
  const termInput = $('#terminal-input');
  let termReady = false;

  function termWrite(text) {
    termEl.textContent += text;
    termEl.scrollTop = termEl.scrollHeight;
  }

  function openTerminal() {
    if (!state.current || state.ws) return;
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
    const url = scheme + '://' + location.host + '/ws/terminal/' + state.current.id;
    termEl.textContent = '正在连接 ' + state.current.host + ' …\r\n';
    const ws = new WebSocket(url);
    state.ws = ws;
    ws.binaryType = 'arraybuffer';
    ws.onopen = () => { termReady = true; termInput.focus(); };
    ws.onmessage = (e) => {
      let text;
      if (e.data instanceof ArrayBuffer) {
        text = new TextDecoder().decode(e.data);
      } else {
        text = e.data;
      }
      termWrite(text);
    };
    ws.onclose = () => { termReady = false; state.ws = null; termWrite('\r\n[连接已关闭]'); };
    ws.onerror = () => { termWrite('\r\n[连接错误，请检查 SSH 是否开启及密码是否正确]'); };
  }

  function closeTerminal() {
    if (state.ws) { try { state.ws.close(); } catch (e) {} state.ws = null; }
    termReady = false;
  }

  termInput.addEventListener('focus', () => { if (!state.ws) openTerminal(); });
  termInput.addEventListener('keydown', (e) => {
    if (!termReady || !state.ws) return;
    let data = null;
    if (e.key === 'Enter') data = '\r';
    else if (e.key === 'Backspace') data = '\x7f';
    else if (e.key === 'ArrowUp') data = '\x1b[A';
    else if (e.key === 'ArrowDown') data = '\x1b[B';
    else if (e.key === 'ArrowLeft') data = '\x1b[D';
    else if (e.key === 'ArrowRight') data = '\x1b[C';
    else if (e.key === 'Tab') data = '\t';
    else if (e.key === 'c' && e.ctrlKey) data = '\x03';
    else if (e.key === 'l' && e.ctrlKey) { e.preventDefault(); termEl.textContent = ''; data = null; }
    else if (e.key.length === 1 && !e.ctrlKey && !e.altKey) data = e.key;
    if (data !== null) {
      e.preventDefault();
      state.ws.send(new TextEncoder().encode(data));
    }
  });
  $('#btn-term-clear').addEventListener('click', () => { termEl.textContent = ''; });

  /* ---------- backup ---------- */
  $('#btn-export').addEventListener('click', async () => {
    if (!state.current) return;
    try {
      const r = await api('/api/backup/' + state.current.id + '/export');
      const blob = new Blob([JSON.stringify(r, null, 2)], { type: 'application/json' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'openwrt-backup-' + state.current.host + '.json';
      a.click();
      URL.revokeObjectURL(a.href);
      toast('配置已导出');
    } catch (e) { toast('导出失败: ' + e.message); }
  });

  $('#btn-import').addEventListener('click', async () => {
    if (!state.current) return;
    const file = $('#import-file').files[0];
    if (!file) { toast('请先选择配置文件'); return; }
    if (!confirm('确定要恢复配置到 ' + state.current.name + ' 吗？恢复后建议重启路由器。')) return;
    try {
      const text = await file.text();
      const data = JSON.parse(text);
      const r = await api('/api/backup/' + state.current.id + '/import', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
      });
      const box = $('#backup-result');
      box.hidden = false;
      box.textContent = JSON.stringify(r, null, 2);
      toast(r.ok ? '配置已恢复，请重启设备生效' : '恢复未完全成功');
    } catch (e) { toast('恢复失败: ' + e.message); }
  });

  /* ---------- add / edit forms ---------- */
  function formToPayload(form) {
    return {
      name: form.name.value.trim(),
      host: form.host.value.trim(),
      port: parseInt(form.port.value, 10) || 80,
      username: form.username.value.trim(),
      password: form.password.value,
      ssh_port: parseInt(form.ssh_port.value, 10) || 22,
      use_https: form.use_https.checked
    };
  }

  $('#btn-add').addEventListener('click', () => {
    $('#add-modal').hidden = false;
    $('#modal-backdrop').hidden = false;
    $('#add-msg').textContent = '';
  });
  ['#modal-close', '#add-cancel'].forEach((s) => $(s).addEventListener('click', closeAdd));
  function closeAdd() { $('#add-modal').hidden = true; $('#modal-backdrop').hidden = true; }

  $('#add-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await api('/api/devices', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(formToPayload(e.target))
      });
      closeAdd(); toast('设备已添加'); await loadDevices();
    } catch (err) { $('#add-msg').textContent = '添加失败: ' + err.message; }
  });

  $('#edit-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!state.current) return;
    try {
      await api('/api/devices/' + state.current.id, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(formToPayload(e.target))
      });
      toast('已保存'); await loadDevices(); openDrawer(state.current.id);
    } catch (err) { $('#edit-msg').textContent = '保存失败: ' + err.message; }
  });

  $('#btn-delete').addEventListener('click', async () => {
    if (!state.current || !confirm('确定删除设备 ' + state.current.name + ' 吗？')) return;
    await api('/api/devices/' + state.current.id, { method: 'DELETE' });
    toast('已删除'); closeDrawer(); await loadDevices();
  });

  /* ---------- scan ---------- */
  $('#btn-scan').addEventListener('click', async () => {
    $('#scan-modal').hidden = false;
    $('#scan-results').innerHTML = '';
    $('#scan-progress').hidden = true;
    try {
      const r = await api('/api/devices/discover/suggest');
      $('#scan-subnet').value = r.subnet;
    } catch (e) { $('#scan-subnet').value = '192.168.1.0/24'; }
  });
  $('#scan-close').addEventListener('click', () => { $('#scan-modal').hidden = true; });
  $('#scan-run').addEventListener('click', async () => {
    const subnet = $('#scan-subnet').value.trim();
    const btn = $('#scan-run');
    btn.disabled = true; btn.textContent = '扫描中…';
    $('#scan-results').innerHTML = '<p class="muted">正在探测主机，请稍候…</p>';
    try {
      const r = await api('/api/devices/discover', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ subnet })
      });
      const box = $('#scan-results');
      if (!r.found.length) {
        box.innerHTML = '<p class="muted">未发现 LuCI 设备，请确认网段是否正确。</p>';
      } else {
        box.innerHTML = r.found.map((f, i) => `
          <div class="scan-item">
            <div>
              <div class="card-name">${esc(f.name)}</div>
              <div class="addr">${esc(f.host)}:${f.port}${f.use_https ? ' (HTTPS)' : ''}${f.backend ? ' · ' + esc(f.backend.toUpperCase()) : ''}</div>
            </div>
            <button class="btn btn-quiet" data-add="${i}">添加</button>
          </div>`).join('');
        box.querySelectorAll('[data-add]').forEach((b) => {
          b.addEventListener('click', async () => {
            const f = r.found[parseInt(b.dataset.add, 10)];
            await api('/api/devices', {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                name: f.host, host: f.host, port: f.port,
                username: 'root', password: '', ssh_port: 22, use_https: f.use_https
              })
            });
            toast('已添加 ' + f.host + '，请在设置中填写密码');
            await loadDevices();
          });
        });
      }
    } catch (e) {
      $('#scan-results').innerHTML = '<p class="msg">扫描失败: ' + esc(e.message) + '</p>';
    } finally {
      btn.disabled = false; btn.textContent = '开始扫描';
    }
  });

  /* ---------- global events ---------- */
  $('#btn-add-empty').addEventListener('click', () => $('#btn-add').click());
  $('#btn-refresh-all').addEventListener('click', refreshStatuses);
  $('#drawer-close').addEventListener('click', closeDrawer);
  $('#drawer-backdrop').addEventListener('click', closeDrawer);
  $('#modal-backdrop').addEventListener('click', closeAdd);
  $$('.tab').forEach((t) => t.addEventListener('click', () => switchTab(t.dataset.tab)));
  $$('[data-batch]').forEach((b) => b.addEventListener('click', () => {
    runAction(Array.from(state.selected), b.dataset.batch);
  }));
  $('#btn-batch-clear').addEventListener('click', () => {
    state.selected.clear(); renderList();
  });

  loadDevices().catch((e) => toast('加载失败: ' + e.message));
  setInterval(refreshStatuses, 30000);
})();
