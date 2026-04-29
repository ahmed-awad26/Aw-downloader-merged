/* AW Downloader — Web UI front-end */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  // ──────────────────────────────────────────────────────────
  // State
  // ──────────────────────────────────────────────────────────
  const state = {
    detected: null,        // {url, canonical_url, url_type, target_name, ...}
    quality: null,         // preset key
    mode: null,            // channel mode key (only when channel)
    customPl: '',          // custom playlist URL
    targetName: '',        // override
    jobs: {},
    settings: { download_root: '' },
    activeFolder: null,
    sse: null,
  };

  // ──────────────────────────────────────────────────────────
  // Tabs
  // ──────────────────────────────────────────────────────────
  $$('#tabs .tab').forEach((t) => {
    t.addEventListener('click', () => {
      const target = t.dataset.tab;
      $$('#tabs .tab').forEach((x) => x.classList.toggle('active', x === t));
      $$('.panel').forEach((p) => p.classList.toggle('hidden', p.dataset.panel !== target));
      if (target === 'jobs') refreshJobs();
      if (target === 'folders') refreshFolders();
      if (target === 'system') { refreshSystem(); runDoctor(); }
      if (target === 'settings') loadSettings();
    });
  });

  // ──────────────────────────────────────────────────────────
  // Toast
  // ──────────────────────────────────────────────────────────
  const toastEl = $('#toast');
  let toastTimer = null;
  function toast(msg, kind = '') {
    toastEl.textContent = msg;
    toastEl.className = `toast ${kind}`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.add('hidden'), 4500);
  }

  // ──────────────────────────────────────────────────────────
  // API helper
  // ──────────────────────────────────────────────────────────
  async function api(path, opts = {}) {
    const init = { headers: { 'Content-Type': 'application/json' }, ...opts };
    if (init.body && typeof init.body !== 'string') init.body = JSON.stringify(init.body);
    const r = await fetch(path, init);
    let data = {};
    try { data = await r.json(); } catch (e) { /* non-json (e.g. SSE) */ }
    if (!r.ok) {
      throw new Error(data.error || r.statusText || 'request failed');
    }
    return data;
  }

  // ──────────────────────────────────────────────────────────
  // Step 1: Detect URL
  // ──────────────────────────────────────────────────────────
  const QUALITY_PRESETS = {
    best:   { label: 'Best (auto)',     hint: 'picks best available', icon: '◈' },
    '2160p':{ label: '4K · 2160p',      hint: 'ultra HD',             icon: '4K' },
    '1080p':{ label: '1080p HD',        hint: 'recommended',          icon: 'HD' },
    '720p': { label: '720p HD',         hint: 'high quality',         icon: 'HD' },
    '480p': { label: '480p SD',         hint: 'mobile',               icon: 'SD' },
    '360p': { label: '360p LQ',         hint: 'smallest',             icon: 'LQ' },
    mp3:    { label: 'MP3 audio',       hint: 'high quality MP3',     icon: '♫' },
    m4a:    { label: 'M4A audio',       hint: 'AAC / M4A',            icon: '♫' },
  };

  const CHANNEL_MODES = {
    playlists:         { label: 'Playlists only',          hint: 'named playlists' },
    uploads:           { label: 'Uploads only',            hint: 'all channel videos' },
    all:               { label: 'Playlists + Uploads',     hint: 'both, dedup' },
    all_uncategorized: { label: 'All + Uncategorized',     hint: 'not in any playlist' },
    latest:            { label: 'Latest since last run',   hint: 'only new videos' },
    custom_playlist:   { label: 'Custom Playlist URL',     hint: 'unlisted / private' },
  };

  $('#btn-detect').addEventListener('click', detectUrl);
  $('#btn-clear').addEventListener('click', resetFlow);
  $('#url').addEventListener('keydown', (e) => { if (e.key === 'Enter') detectUrl(); });
  $('#btn-reset').addEventListener('click', resetFlow);
  $('#btn-start').addEventListener('click', startDownload);
  $('#target-name').addEventListener('input', (e) => {
    state.targetName = e.target.value.trim();
    updateConfirmSummary();
    updateTargetPreview();
  });
  $('#custom-pl').addEventListener('input', (e) => {
    state.customPl = e.target.value.trim();
    updateConfirmSummary();
  });

  function resetFlow() {
    state.detected = null;
    state.quality = null;
    state.mode = null;
    state.customPl = '';
    state.targetName = '';
    $('#url').value = '';
    $('#detect-out').classList.add('hidden');
    $('#card-quality').classList.add('hidden');
    $('#card-mode').classList.add('hidden');
    $('#card-target').classList.add('hidden');
    $('#card-confirm').classList.add('hidden');
    $('#custom-pl').value = '';
    $('#custom-pl-row').classList.add('hidden');
    $('#playlist-picker').classList.add('hidden');
    $('#playlist-results').innerHTML = '';
    $('#target-name').value = '';
  }

  async function detectUrl() {
    const url = $('#url').value.trim();
    if (!url) return toast('Paste a URL first', 'error');
    $('#btn-detect').disabled = true;
    try {
      const res = await api('/api/url/detect', { method: 'POST', body: { url } });
      state.detected = res;
      renderDetect(res);
      // For channels, ask for mode; otherwise straight to quality
      if (res.is_channel) showModeStep();
      showQualityStep();
      showTargetStep();
      // Probe file size in background for file-hosts
      if (res.is_filehost) probeFile(res.canonical_url);
      else fetchMetadata(res.canonical_url);
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      $('#btn-detect').disabled = false;
    }
  }

  function renderDetect(r) {
    const el = $('#detect-out');
    el.classList.remove('hidden');
    el.innerHTML = `
      <div><span class="detect-pill">${r.url_type_label}</span></div>
      <div class="kv">
        <span>URL</span><strong>${escapeHtml(r.canonical_url)}</strong>
        <span>Suggested folder</span><strong>${escapeHtml(r.target_name)}</strong>
      </div>
      <div id="detect-meta" class="muted small" style="margin-top:8px"></div>
    `;
    state.targetName = state.targetName || r.target_name;
    $('#target-name').value = state.targetName;
    updateTargetPreview();
  }

  async function probeFile(url) {
    const meta = $('#detect-meta');
    if (meta) meta.textContent = 'Probing file…';
    try {
      const r = await api('/api/url/probe', { method: 'POST', body: { url } });
      if (!r.ok) throw new Error(r.error || 'probe failed');
      const lines = [];
      if (r.filename) lines.push(`Filename: ${r.filename}`);
      if (r.filesize_human) lines.push(`Size: ${r.filesize_human}`);
      if (r.content_type) lines.push(`Type: ${r.content_type}`);
      if (r.extractor) lines.push(`Extractor: ${r.extractor}`);
      if (meta) meta.textContent = lines.join('  ·  ') || 'No metadata available.';
    } catch (e) {
      if (meta) meta.textContent = 'Could not probe file: ' + e.message;
    }
  }

  async function fetchMetadata(url) {
    const meta = $('#detect-meta');
    if (meta) meta.textContent = 'Loading metadata…';
    try {
      const r = await api('/api/url/metadata', { method: 'POST', body: { url } });
      if (!r.ok) {
        if (meta) meta.textContent = '';
        return;
      }
      const lines = [];
      if (r.title) lines.push(`Title: ${r.title}`);
      if (r.channel) lines.push(`Channel: ${r.channel}`);
      if (r.duration_string) lines.push(`Duration: ${r.duration_string}`);
      if (r.playlist_count) lines.push(`Items: ${r.playlist_count}`);
      else if (r.n_entries) lines.push(`Items: ${r.n_entries}`);
      if (r.extractor) lines.push(`Site: ${r.extractor}`);
      if (meta) meta.textContent = lines.join('  ·  ');
    } catch {
      if (meta) meta.textContent = '';
    }
  }

  // ──────────────────────────────────────────────────────────
  // Step 2: Quality
  // ──────────────────────────────────────────────────────────
  function showQualityStep() {
    if (state.detected.is_filehost) {
      // No quality choice for file-host downloads — original file
      state.quality = 'best';
      $('#card-quality').classList.add('hidden');
      showConfirmStep();
      return;
    }
    const grid = $('#quality-grid');
    grid.innerHTML = '';
    Object.entries(QUALITY_PRESETS).forEach(([key, val]) => {
      const btn = document.createElement('div');
      btn.className = 'q-opt' + (state.quality === key ? ' selected' : '');
      btn.innerHTML = `<strong>${val.icon} · ${val.label}</strong><small>${val.hint}</small>`;
      btn.addEventListener('click', () => {
        state.quality = key;
        $$('#quality-grid .q-opt').forEach((x) => x.classList.remove('selected'));
        btn.classList.add('selected');
        showConfirmStep();
      });
      grid.appendChild(btn);
    });
    $('#card-quality').classList.remove('hidden');
  }

  // ──────────────────────────────────────────────────────────
  // Step 3: Channel mode
  // ──────────────────────────────────────────────────────────
  function showModeStep() {
    const grid = $('#mode-grid');
    grid.innerHTML = '';
    Object.entries(CHANNEL_MODES).forEach(([key, val]) => {
      const btn = document.createElement('div');
      btn.className = 'm-opt' + (state.mode === key ? ' selected' : '');
      btn.innerHTML = `<strong>${val.label}</strong><small>${val.hint}</small>`;
      btn.addEventListener('click', () => {
        state.mode = key;
        $$('#mode-grid .m-opt').forEach((x) => x.classList.remove('selected'));
        btn.classList.add('selected');
        $('#custom-pl-row').classList.toggle('hidden', key !== 'custom_playlist');
        $('#playlist-picker').classList.toggle('hidden', key !== 'custom_playlist');
        updateConfirmSummary();
      });
      grid.appendChild(btn);
    });
    $('#card-mode').classList.remove('hidden');
  }

  $('#btn-list-playlists').addEventListener('click', async () => {
    if (!state.detected) return;
    $('#playlist-results').textContent = 'Loading…';
    try {
      const r = await api('/api/url/playlists', { method: 'POST', body: { url: state.detected.canonical_url } });
      if (!r.ok) throw new Error(r.error);
      const wrap = $('#playlist-results');
      wrap.innerHTML = '';
      if (!r.playlists.length) { wrap.textContent = 'No playlists found.'; return; }
      r.playlists.forEach((pl) => {
        const row = document.createElement('div');
        row.className = 'pl-row';
        row.innerHTML = `<span title="${escapeHtml(pl.id)}">${escapeHtml(pl.title)}</span>`;
        const btn = document.createElement('button');
        btn.className = 'btn ghost';
        btn.textContent = 'Use';
        btn.addEventListener('click', () => {
          state.customPl = pl.url;
          $('#custom-pl').value = pl.url;
          updateConfirmSummary();
        });
        row.appendChild(btn);
        wrap.appendChild(row);
      });
    } catch (e) {
      $('#playlist-results').textContent = 'Error: ' + e.message;
    }
  });

  // ──────────────────────────────────────────────────────────
  // Step 4: Target / Step 5: Confirm
  // ──────────────────────────────────────────────────────────
  function showTargetStep() {
    $('#card-target').classList.remove('hidden');
  }

  function updateTargetPreview() {
    const root = state.settings.download_root || '~/Download/AW-DL';
    const safe = (state.targetName || '').replace(/[^A-Za-z0-9_\-]/g, '').slice(0, 60) || 'auto';
    $('#target-path-preview').textContent = `Saves to: ${root}/${safe}`;
  }

  function showConfirmStep() {
    if (!state.detected) return;
    if (!state.detected.is_filehost && !state.quality) return;
    if (state.detected.is_channel && !state.mode) {
      $('#card-confirm').classList.add('hidden');
      return;
    }
    updateConfirmSummary();
    $('#card-confirm').classList.remove('hidden');
  }

  function updateConfirmSummary() {
    if (!state.detected) return;
    const items = [
      ['URL', state.detected.canonical_url],
      ['Type', state.detected.url_type_label],
      ['Folder', state.targetName || state.detected.target_name],
    ];
    if (!state.detected.is_filehost) {
      items.push(['Quality', state.quality ? QUALITY_PRESETS[state.quality]?.label || state.quality : '(pending)']);
    } else {
      items.push(['Quality', 'Original file']);
    }
    if (state.detected.is_channel) {
      items.push(['Mode', state.mode ? CHANNEL_MODES[state.mode].label : '(pending)']);
      if (state.mode === 'custom_playlist') {
        items.push(['Custom playlist', state.customPl || '(empty)']);
      }
    }
    $('#confirm-summary').innerHTML = items
      .map(([k, v]) => `<li><span>${k}</span><span>${escapeHtml(v || '')}</span></li>`)
      .join('');
  }

  async function startDownload() {
    if (!state.detected) return;
    if (state.detected.is_channel && !state.mode) return toast('Pick a mode first', 'error');
    if (state.detected.is_channel && state.mode === 'custom_playlist' && !state.customPl) {
      return toast('Custom playlist URL is required', 'error');
    }
    $('#btn-start').disabled = true;
    try {
      const body = {
        url: state.detected.canonical_url,
        url_type: state.detected.url_type,
        quality: state.detected.is_filehost ? 'best' : state.quality,
        mode: state.detected.is_channel ? state.mode : 'single',
        target_name: state.targetName || state.detected.target_name,
        custom_playlist_url: state.customPl || null,
      };
      const res = await api('/api/jobs', { method: 'POST', body });
      toast(`Job queued — ${res.job.id}`, 'success');
      switchTab('jobs');
      resetFlow();
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      $('#btn-start').disabled = false;
    }
  }

  function switchTab(name) {
    const t = document.querySelector(`#tabs .tab[data-tab="${name}"]`);
    if (t) t.click();
  }

  // ──────────────────────────────────────────────────────────
  // Jobs
  // ──────────────────────────────────────────────────────────
  $('#btn-refresh-jobs').addEventListener('click', refreshJobs);
  $('#btn-resume-last').addEventListener('click', async () => {
    try {
      const r = await api('/api/jobs/resume-last', { method: 'POST' });
      toast('Resumed last session', 'success');
      switchTab('jobs');
    } catch (e) {
      toast(e.message, 'error');
    }
  });

  async function refreshJobs() {
    try {
      const r = await api('/api/jobs');
      state.jobs = {};
      r.jobs.forEach((j) => (state.jobs[j.id] = j));
      renderJobs();
    } catch (e) {
      toast(e.message, 'error');
    }
  }

  function renderJobs() {
    const list = $('#jobs-list');
    const items = Object.values(state.jobs).sort((a, b) => b.created_at - a.created_at);
    $('#jobs-badge').textContent = items.filter((j) => ['queued','running','paused','stopping'].includes(j.state)).length;
    if (!items.length) {
      list.innerHTML = '<div class="empty muted">No jobs yet — start one from the Downloader tab.</div>';
      return;
    }
    list.innerHTML = items.map(jobCard).join('');
    list.querySelectorAll('[data-act]').forEach((btn) => {
      btn.addEventListener('click', () => doJobAction(btn.dataset.id, btn.dataset.act));
    });
    list.querySelectorAll('[data-log]').forEach((btn) => {
      btn.addEventListener('click', () => fetchJobLog(btn.dataset.log));
    });
  }

  function jobCard(j) {
    const pct = j.audio_only || j.url_type === 'channel' ? Math.max(j.overall, j.progress) : j.progress;
    const showPause = j.state === 'running';
    const showResume = j.state === 'paused';
    const showStop = ['running','paused','queued'].includes(j.state);
    const meta = [];
    if (j.url_type) meta.push(`<span><strong>Type</strong> ${escapeHtml(j.url_type)}</span>`);
    if (j.quality_label) meta.push(`<span><strong>Quality</strong> ${escapeHtml(j.quality_label)}</span>`);
    if (j.mode_label) meta.push(`<span><strong>Mode</strong> ${escapeHtml(j.mode_label)}</span>`);
    if (j.speed) meta.push(`<span><strong>Speed</strong> ${escapeHtml(j.speed)}</span>`);
    if (j.eta) meta.push(`<span><strong>ETA</strong> ${escapeHtml(j.eta)}</span>`);
    if (j.size) meta.push(`<span><strong>Size</strong> ${escapeHtml(j.size)}</span>`);
    if (j.n_total) meta.push(`<span><strong>Items</strong> ${j.n_done}/${j.n_total}</span>`);
    else if (j.n_done || j.n_skip) meta.push(`<span><strong>Items</strong> dl ${j.n_done} · skip ${j.n_skip}</span>`);
    if (j.target_dir) meta.push(`<span><strong>Folder</strong> ${escapeHtml(j.target_dir)}</span>`);

    return `
    <div class="job" id="job-${j.id}">
      <div class="job-head">
        <h3>${escapeHtml(j.target_name || j.url)} <small class="muted">· ${escapeHtml(j.url_type)}</small></h3>
        <span class="state ${j.state}">${j.state}</span>
      </div>
      <div class="bar"><span style="width:${Math.min(100, pct || 0)}%"></span></div>
      <div class="muted small">${escapeHtml(j.current_title || j.last_message || j.url)}</div>
      <div class="job-meta">${meta.join('')}</div>
      ${j.error ? `<div class="muted small" style="color:#ff8a8a">${escapeHtml(j.error)}</div>` : ''}
      <div class="job-actions">
        ${showPause ? `<button class="btn ghost" data-act="pause" data-id="${j.id}">⏸ Pause</button>` : ''}
        ${showResume ? `<button class="btn ghost" data-act="resume" data-id="${j.id}">▶ Resume</button>` : ''}
        ${showStop ? `<button class="btn danger" data-act="stop" data-id="${j.id}">⏹ Stop</button>` : ''}
        <button class="btn ghost" data-log="${j.id}">📜 Log</button>
      </div>
      <div class="job-log">
        <details>
          <summary>Tail log</summary>
          <pre class="logbox" id="log-${j.id}">…</pre>
        </details>
      </div>
    </div>`;
  }

  async function doJobAction(id, act) {
    try {
      await api(`/api/jobs/${id}/${act}`, { method: 'POST' });
      toast(`Job ${act}`, 'success');
    } catch (e) {
      toast(e.message, 'error');
    }
  }

  async function fetchJobLog(id) {
    const target = $(`#log-${id}`);
    if (!target) return;
    target.textContent = 'loading…';
    try {
      const r = await api(`/api/jobs/${id}/log?tail=400`);
      target.textContent = r.log || '(empty)';
      target.scrollTop = target.scrollHeight;
    } catch (e) {
      target.textContent = 'Error: ' + e.message;
    }
  }

  // ──────────────────────────────────────────────────────────
  // SSE — global stream of all job updates
  // ──────────────────────────────────────────────────────────
  function connectSSE() {
    if (state.sse) state.sse.close();
    const sse = new EventSource('/api/stream');
    state.sse = sse;
    sse.onmessage = (ev) => {
      try {
        const m = JSON.parse(ev.data);
        if (m.kind === 'snapshot') {
          if (Array.isArray(m.jobs)) {
            state.jobs = {};
            m.jobs.forEach((j) => (state.jobs[j.id] = j));
            renderJobs();
          }
        } else if (m.job) {
          state.jobs[m.job.id] = m.job;
          renderJobs();
        }
      } catch {}
    };
    sse.onerror = () => {
      // Auto-reconnect after a delay
      sse.close();
      setTimeout(connectSSE, 3000);
    };
  }

  // ──────────────────────────────────────────────────────────
  // Folders / Library
  // ──────────────────────────────────────────────────────────
  $('#btn-refresh-folders').addEventListener('click', refreshFolders);
  $('#btn-folder-back').addEventListener('click', () => {
    state.activeFolder = null;
    $('#folder-detail-card').style.display = 'none';
  });
  $('#btn-folder-delete').addEventListener('click', async () => {
    if (!state.activeFolder) return;
    if (!confirm(`Delete folder "${state.activeFolder}" and all its contents?`)) return;
    try {
      await api(`/api/folders/${encodeURIComponent(state.activeFolder)}`, { method: 'DELETE' });
      toast('Folder deleted', 'success');
      state.activeFolder = null;
      $('#folder-detail-card').style.display = 'none';
      refreshFolders();
    } catch (e) {
      toast(e.message, 'error');
    }
  });
  $('#btn-folder-report').addEventListener('click', async () => {
    if (!state.activeFolder) return;
    try {
      const r = await api(`/api/folders/${encodeURIComponent(state.activeFolder)}/latest-report`);
      $('#folder-extra').innerHTML = `<pre class="logbox">${escapeHtml(r.report)}</pre>`;
    } catch (e) {
      $('#folder-extra').textContent = e.message;
    }
  });
  $('#btn-folder-logs').addEventListener('click', async () => {
    if (!state.activeFolder) return;
    try {
      const r = await api(`/api/folders/${encodeURIComponent(state.activeFolder)}/logs`);
      $('#folder-extra').innerHTML =
        `<div class="files-list">` +
        r.logs.map(
          (l) =>
            `<div class="file"><span>${escapeHtml(l.name)} <small>${l.size_human}</small></span>` +
            `<a href="/api/folders/${encodeURIComponent(state.activeFolder)}/file?path=${encodeURIComponent(l.name)}">Download</a></div>`
        ).join('') +
        `</div>`;
    } catch (e) {
      $('#folder-extra').textContent = e.message;
    }
  });

  async function refreshFolders() {
    try {
      const r = await api('/api/folders');
      const list = $('#folders-list');
      $('#folders-summary').textContent = `${r.folders.length} folder(s)`;
      if (!r.folders.length) {
        list.innerHTML = '<div class="empty muted">No downloads yet.</div>';
        return;
      }
      list.innerHTML = r.folders.map((f) => `
        <div class="folder" data-name="${escapeHtml(f.name)}">
          <strong>${escapeHtml(f.name)}</strong>
          <small>${f.files} file(s) · ${f.size_human}${f.last_run ? ' · last run ' + escapeHtml(f.last_run) : ''}</small>
          <small class="muted">${escapeHtml(f.path)}</small>
        </div>
      `).join('');
      list.querySelectorAll('.folder').forEach((el) => {
        el.addEventListener('click', () => openFolder(el.dataset.name));
      });
    } catch (e) {
      toast(e.message, 'error');
    }
  }

  async function openFolder(name) {
    state.activeFolder = name;
    $('#folder-detail-title').textContent = `📁  ${name}`;
    $('#folder-detail-card').style.display = '';
    $('#folder-extra').textContent = '';
    try {
      const r = await api(`/api/folders/${encodeURIComponent(name)}/files`);
      const wrap = $('#folder-files');
      if (!r.files.length) {
        wrap.innerHTML = '<div class="empty muted">No files in this folder yet.</div>';
        return;
      }
      wrap.innerHTML = r.files.map((f) => `
        <div class="file">
          <span>${escapeHtml(f.rel)} <small>${f.size_human}</small></span>
          <a href="/api/folders/${encodeURIComponent(name)}/file?path=${encodeURIComponent(f.rel)}">Download</a>
        </div>
      `).join('');
    } catch (e) {
      toast(e.message, 'error');
    }
  }

  // ──────────────────────────────────────────────────────────
  // System info
  // ──────────────────────────────────────────────────────────
  $('#btn-refresh-sys').addEventListener('click', refreshSystem);
  $('#btn-doctor').addEventListener('click', runDoctor);
  $('#btn-repair-all').addEventListener('click', () => repairTools(null));

  async function runDoctor() {
    const out = $('#doctor-out');
    out.innerHTML = '<span>Running…</span><strong></strong>';
    try {
      const r = await api('/api/system/doctor');
      renderDoctor(r.doctor);
    } catch (e) {
      toast(e.message, 'error');
    }
  }

  function renderDoctor(d) {
    $('#doctor-platform').textContent = `Platform: ${d.platform}` + (d.bootstrap_available ? '' : '  ·  bootstrap script missing');
    const out = $('#doctor-out');
    const rows = d.items.map((i) => {
      const status = i.ok ? '✔ OK' : (i.optional ? '◌ optional' : '✘ missing');
      const cls = i.ok ? 'success' : (i.optional ? 'muted' : 'danger');
      const ver = i.version ? ` (${i.version})` : '';
      const fix = (!i.ok && !i.optional)
        ? ` <button class="btn ghost" data-repair="${i.tool}" style="padding:2px 8px;font-size:11px">Fix</button>`
        : '';
      return `<span>${escapeHtml(i.tool)}</span><strong class="${cls}">${status}${escapeHtml(ver)}${fix}</strong>`;
    });
    out.innerHTML = rows.join('');
    out.querySelectorAll('[data-repair]').forEach((b) => {
      b.addEventListener('click', () => repairTools([b.dataset.repair]));
    });
  }

  async function repairTools(tools) {
    const log = $('#repair-log');
    log.style.display = '';
    log.textContent = `Repairing ${tools ? tools.join(', ') : 'all missing'}…`;
    try {
      const r = await api('/api/system/repair', { method: 'POST', body: { tools } });
      log.textContent = r.log || '(no output)';
      if (r.doctor) renderDoctor(r.doctor);
      toast(r.ok ? 'Repair finished' : 'Repair finished with warnings', r.ok ? 'success' : 'error');
    } catch (e) {
      log.textContent = 'Error: ' + e.message;
      toast(e.message, 'error');
    }
  }

  async function refreshSystem() {
    try {
      const r = await api('/api/system/info');
      const i = r.info;
      const lines = [];
      Object.entries(i.tools).forEach(([k, v]) => {
        lines.push([k, v || '(not found)']);
      });
      lines.push(['Download root', i.download_root]);
      lines.push(['Used', i.used_human]);
      if (i.disk_total_human) lines.push(['Disk total', i.disk_total_human]);
      if (i.disk_free_human) lines.push(['Disk free', i.disk_free_human]);
      lines.push(['Platform', i.platform]);
      lines.push(['Web UI', `v${i.version}`]);
      let html = lines.map(([k, v]) => `<span>${escapeHtml(k)}</span><strong>${escapeHtml(String(v))}</strong>`).join('');
      if (i.last_runs && i.last_runs.length) {
        html += `<span>Last runs</span><strong>${i.last_runs
          .map((r) => `${escapeHtml(r.channel)} → ${escapeHtml(r.date)}`)
          .join('<br>')}</strong>`;
      }
      $('#system-info').innerHTML = html;
    } catch (e) {
      toast(e.message, 'error');
    }
  }

  // ──────────────────────────────────────────────────────────
  // Settings
  // ──────────────────────────────────────────────────────────
  $('#btn-save-root').addEventListener('click', saveRoot);
  async function loadSettings() {
    try {
      const r = await api('/api/settings');
      state.settings = r;
      $('#dl-root').value = r.download_root || '';
      updateTargetPreview();
    } catch (e) {
      toast(e.message, 'error');
    }
  }

  async function saveRoot() {
    const v = $('#dl-root').value.trim();
    if (!v) return toast('Folder is required', 'error');
    $('#save-root-status').textContent = 'Saving…';
    try {
      const r = await api('/api/settings', { method: 'POST', body: { download_root: v } });
      state.settings.download_root = r.download_root;
      $('#save-root-status').textContent = `Saved → ${r.download_root}`;
      toast('Saved', 'success');
      updateTargetPreview();
    } catch (e) {
      $('#save-root-status').textContent = '';
      toast(e.message, 'error');
    }
  }

  // ──────────────────────────────────────────────────────────
  // Update
  // ──────────────────────────────────────────────────────────
  $('#btn-update').addEventListener('click', async () => {
    const body = { packages: $('#upd-pkg').checked, git: $('#upd-git').checked };
    $('#btn-update').disabled = true;
    $('#update-status').textContent = 'Running…';
    $('#update-log').textContent = '';
    try {
      const r = await api('/api/system/update', { method: 'POST', body });
      $('#update-log').textContent = r.log || '(no output)';
      $('#update-status').textContent = r.ok
        ? `OK · yt-dlp ${r.yt_dlp_version || ''}`
        : `Finished with errors (${r.exit_code})`;
      toast(r.ok ? 'Updated' : 'Update finished with warnings', r.ok ? 'success' : 'error');
    } catch (e) {
      $('#update-status').textContent = '';
      toast(e.message, 'error');
    } finally {
      $('#btn-update').disabled = false;
    }
  });

  // ──────────────────────────────────────────────────────────
  // Boot
  // ──────────────────────────────────────────────────────────
  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  loadSettings();
  refreshJobs();
  connectSSE();
})();
