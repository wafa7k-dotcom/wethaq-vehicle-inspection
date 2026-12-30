(function(){
  "use strict";

  // غيّري هذا لعنوان الباك إند الفعلي عند النشر (أو مرّريه عبر
  // window.WETHAQ_API_BASE قبل تحميل هذا الملف)
  const API_BASE = window.WETHAQ_API_BASE || "http://localhost:8000";

  const carIcon = `<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 16l1.5-5.5A2 2 0 0 1 7.4 9h9.2a2 2 0 0 1 1.9 1.5L20 16"/><rect x="3" y="16" width="18" height="4" rx="1.3"/><circle cx="7.5" cy="20.2" r="1.4"/><circle cx="16.5" cy="20.2" r="1.4"/></svg>`;
  const checkIcon = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="M5 13l4 4L19 7"/></svg>`;

  function esc(value){
    return String(value ?? '').replace(/[&<>"']/g, ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
  }
  function safeHttpUrl(value){
    try{ const u = new URL(value); return ['http:','https:'].includes(u.protocol) ? u.href : null; }catch(e){ return null; }
  }

  // ---------------------------------------------------------------
  // الحالة العامة - تُحفظ بـ sessionStorage حتى تنجو من تحديث الصفحة
  // ---------------------------------------------------------------
  const state = {
    token: sessionStorage.getItem('wethaq_token') || null,
    user: JSON.parse(sessionStorage.getItem('wethaq_user') || 'null'),
    assetId: sessionStorage.getItem('wethaq_asset_id') || null,
    sessionId: sessionStorage.getItem('wethaq_session_id') || null,
    angleConfig: [],       // شبكة الزوايا القادمة من /sessions/{id}/progress (label/title/sub/done/image_url)
    activeAngleIndex: 0,
    cameraStream: null,
    analysisRunning: false,
    currentReport: null,
  };

  function persist(){
    if(state.token) sessionStorage.setItem('wethaq_token', state.token); else sessionStorage.removeItem('wethaq_token');
    if(state.user) sessionStorage.setItem('wethaq_user', JSON.stringify(state.user)); else sessionStorage.removeItem('wethaq_user');
    if(state.assetId) sessionStorage.setItem('wethaq_asset_id', state.assetId); else sessionStorage.removeItem('wethaq_asset_id');
    if(state.sessionId) sessionStorage.setItem('wethaq_session_id', state.sessionId); else sessionStorage.removeItem('wethaq_session_id');
  }

  // ---------------------------------------------------------------
  // طبقة الاتصال بالـ API
  // ---------------------------------------------------------------
  async function api(path, {method='GET', body=null} = {}){
    const headers = {};
    if(state.token) headers['Authorization'] = `Bearer ${state.token}`;
    if(body) headers['Content-Type'] = 'application/json';
    const res = await fetch(`${API_BASE}${path}`, {
      method, headers, body: body ? JSON.stringify(body) : undefined,
    });
    if(!res.ok){
      let detail = `خطأ غير متوقع (${res.status})`;
      try{ const j = await res.json(); if(j.detail) detail = j.detail; }catch(e){}
      const err = new Error(detail);
      err.status = res.status;
      throw err;
    }
    const ct = res.headers.get('content-type') || '';
    return ct.includes('application/json') ? res.json() : res.blob();
  }

  async function apiBlob(path){
    const headers = {};
    if(state.token) headers['Authorization'] = `Bearer ${state.token}`;
    const res = await fetch(`${API_BASE}${path}`, {headers});
    if(!res.ok) throw new Error(`تعذّر الجلب (${res.status})`);
    return res.blob();
  }

  // ---------------------------------------------------------------
  // الأدوار
  // ---------------------------------------------------------------
  function applyRole(){
    const views = (state.user && state.user.allowed_views) || [];
    document.querySelectorAll('.sb-link').forEach(link=>{
      link.style.display = views.includes(link.dataset.view) ? '' : 'none';
    });
    document.body.classList.remove('role-inspector','role-supervisor');
    document.body.classList.add('role-'+state.user.role);

    document.getElementById('sb-user-avatar').textContent = state.user.avatar;
    document.getElementById('sb-user-name').textContent = state.user.role_label;
    document.getElementById('sb-user-role').textContent = '';
    const topAv = document.getElementById('topbar-avatar');
    if(topAv) topAv.textContent = state.user.avatar;

    const noteEl = document.getElementById('review-role-note');
    if(noteEl){
      noteEl.textContent = state.user.role === 'supervisor'
        ? 'كمشرف: تقدرين تعتمدي التقرير النهائي، أو ترفضي/تتجاوزي اعتمادًا سابقًا مع ذكر السبب.'
        : 'كمعاين: راجعي كل كشف (اعتماد/تعديل) - الاعتماد النهائي يحتاج مشرفًا.';
    }
  }

  // ---------------------------------------------------------------
  // لوحة التحكم + الأصول
  // ---------------------------------------------------------------
  function pillClass(t){ return t==='ok' ? 'pill-ok' : (t==='warn' ? 'pill-warn' : 'pill-danger'); }

  function renderAssetRow(a, full){
    const relPct = Math.round(a.reliability || 0);
    const scoreVal = Math.round(a.score || 0);
    return `<tr class="row-click" onclick="Wethaq.openAssetReport('${a.id}')">
      <td><div class="asset-cell"><div class="asset-thumb">${carIcon}</div><div><b style="font-size:13.5px;">${a.name}</b></div></div></td>
      <td class="mono">${a.plate || '—'}</td>
      ${full ? `<td class="mono">${a.odo || '—'}</td>` : ''}
      <td><span class="pill ${pillClass(a.status_type)}">${a.status}</span></td>
      <td><div class="rel-mini"><div class="rel-bar"><i style="width:${relPct}%"></i></div><span class="mono" style="font-size:12px;">${relPct}٪</span></div></td>
      <td><b class="mono">${scoreVal}</b>/100</td>
      ${full ? `<td><button class="btn btn-outline btn-sm" onclick="event.stopPropagation();Wethaq.openAssetReport('${a.id}')">عرض التقرير</button></td>` : ''}
    </tr>`;
  }

  function renderAssets(assets){
    const dashBody = document.getElementById('dash-assets-body');
    const fullBody = document.getElementById('assets-full-body');
    if(!assets.length){
      dashBody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:var(--muted);padding:24px;">لا توجد مركبات مسجّلة بعد</td></tr>`;
      fullBody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--muted);padding:24px;">لا توجد مركبات مسجّلة بعد</td></tr>`;
    } else {
      dashBody.innerHTML = assets.slice(0,5).map(a=>renderAssetRow(a,false)).join('');
      fullBody.innerHTML = assets.map(a=>renderAssetRow(a,true)).join('');
    }
    document.getElementById('assets-count').textContent = assets.length;
  }

  async function refreshAssets(){
    try{
      const assets = await api('/assets');
      renderAssets(assets);
    }catch(err){ console.error('assets fetch failed', err); }
  }

  async function refreshDashboard(){
    try{
      const stats = await api('/dashboard/stats');
      const nums = document.querySelectorAll('#view-dashboard .stat-card b');
      if(nums[0]) nums[0].textContent = stats.total_inspections;
      if(nums[1]) nums[1].textContent = stats.completed_inspections;
      if(nums[2]) nums[2].textContent = stats.avg_photo_quality + '٪';
      if(nums[3]) nums[3].textContent = stats.pending_review;
    }catch(err){ console.error('stats fetch failed', err); }
    await refreshAssets();
  }

  // ---------------------------------------------------------------
  // كتالوج أسعار الإصلاح (مشرف فقط)
  // ---------------------------------------------------------------
  function priceScopeLabel(scope){ return scope === 'company' ? '<span class="pill pill-ok">سعر المركز</span>' : '<span class="pill pill-muted">مرجع سوق</span>'; }
  function priceSeverityLabel(s){ return ({low:'منخفضة',medium:'متوسطة',high:'عالية'})[s] || 'أي شدة'; }
  function priceConfidenceLabel(c){ return ({high:'ثقة عالية',medium:'ثقة متوسطة',low:'ثقة منخفضة'})[c] || c || '—'; }

  function renderPricingRules(items){
    const tbody = document.getElementById('pricing-table-body');
    if(!tbody) return;
    const company = items.filter(x=>x.scope==='company');
    const market = items.filter(x=>x.scope==='market');
    document.getElementById('pricing-company-count').textContent = company.length;
    document.getElementById('pricing-market-count').textContent = market.length;
    const dates = items.map(x=>x.source_checked_at || x.updated_at).filter(Boolean).sort();
    document.getElementById('pricing-last-update').textContent = dates.length ? new Date(dates[dates.length-1]).toLocaleDateString('ar-SA') : '—';
    if(!items.length){
      tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">لا توجد قواعد أسعار بعد.</td></tr>`;
      return;
    }
    tbody.innerHTML = items.map(r=>{
      const vehicle = [r.manufacturer, r.model].filter(Boolean).join(' ') || 'كل المركبات';
      const years = r.year_from || r.year_to ? `${r.year_from || '…'}–${r.year_to || '…'}` : 'كل السنوات';
      const srcUrl = safeHttpUrl(r.source_url);
      const src = r.source_name ? esc(r.source_name) : (r.scope==='company' ? 'إدخال داخلي' : 'غير محدد');
      const checked = r.source_checked_at ? new Date(r.source_checked_at).toLocaleDateString('ar-SA') : '—';
      const staleBadge = r.stale ? '<span class="pill pill-danger" style="margin-top:5px;">مرجع قديم — غير مستخدم تلقائيًا</span>' : '';
      return `<tr>
        <td>${priceScopeLabel(r.scope)}<div class="pricing-confidence">${esc(priceConfidenceLabel(r.confidence_level))}</div></td>
        <td><b>${esc(vehicle)}</b><span class="pricing-sub">${esc(years)}</span></td>
        <td><b>${esc(r.part_label_ar)}</b><span class="pricing-sub">${esc(r.damage_type)} · ${esc(priceSeverityLabel(r.severity))}</span></td>
        <td><div class="pricing-total">${Number(r.total_min||0).toLocaleString('ar-SA')}–${Number(r.total_max||0).toLocaleString('ar-SA')} ر.س</div><span class="pricing-sub">قطعة ${Number(r.part_cost_min||0).toLocaleString('ar-SA')}–${Number(r.part_cost_max||0).toLocaleString('ar-SA')} · خدمة ${Number(r.labor_cost_min||0).toLocaleString('ar-SA')}–${Number(r.labor_cost_max||0).toLocaleString('ar-SA')}</span></td>
        <td><b>${src}</b><span class="pricing-sub">تحقق ${esc(checked)}</span>${staleBadge}${srcUrl ? `<a class="pricing-source-link" href="${esc(srcUrl)}" target="_blank" rel="noopener">فتح المصدر ↗</a>` : ''}</td>
        <td>${r.scope==='company' ? `<button class="btn btn-outline btn-sm" onclick="Wethaq.deletePriceRule('${esc(r.id)}')">حذف</button>` : ''}</td>
      </tr>`;
    }).join('');
  }

  async function loadPricing(){
    const tbody = document.getElementById('pricing-table-body');
    if(!tbody) return;
    try{
      const data = await api('/pricing/rules');
      renderPricingRules(data.items || []);
    }catch(err){
      tbody.innerHTML = `<tr><td colspan="6" class="empty-cell" style="color:var(--danger)">${esc(err.message)}</td></tr>`;
    }
  }

  function numVal(id){ const v = document.getElementById(id).value; return v === '' ? 0 : Number(v); }
  async function createPriceRule(){
    const errEl = document.getElementById('pricing-error');
    const btn = document.getElementById('pricing-submit-btn');
    errEl.classList.add('hidden');
    const yf = document.getElementById('price-year-from').value;
    const yt = document.getElementById('price-year-to').value;
    const payload = {
      manufacturer: document.getElementById('price-manufacturer').value.trim() || null,
      model: document.getElementById('price-model').value.trim() || null,
      year_from: yf ? Number(yf) : null, year_to: yt ? Number(yt) : null,
      part_key: document.getElementById('price-part-key').value,
      damage_type: document.getElementById('price-damage-type').value,
      severity: document.getElementById('price-severity').value || null,
      action_ar: document.getElementById('price-action').value.trim(),
      part_cost_min: numVal('price-part-min'), part_cost_max: numVal('price-part-max'),
      labor_cost_min: numVal('price-labor-min'), labor_cost_max: numVal('price-labor-max'),
      materials_cost_min: numVal('price-materials-min'), materials_cost_max: numVal('price-materials-max'),
      currency: 'SAR', source_kind: 'center_contract',
      source_name: document.getElementById('price-source-name').value.trim() || 'سعر مركز الفحص',
      source_url: document.getElementById('price-source-url').value.trim() || null,
      confidence_level: document.getElementById('price-confidence').value, active: true,
    };
    const nums = ['part_cost_min','part_cost_max','labor_cost_min','labor_cost_max','materials_cost_min','materials_cost_max'];
    if(!payload.action_ar || nums.some(k=>!Number.isFinite(payload[k]) || payload[k] < 0)){
      errEl.textContent = 'اكتبي الإجراء وتأكدي أن جميع الأسعار أرقام صحيحة وغير سالبة.'; errEl.classList.remove('hidden'); return;
    }
    btn.disabled = true;
    try{
      await api('/pricing/rules', {method:'POST', body:payload});
      document.getElementById('price-action').value = '';
      document.getElementById('price-source-url').value = '';
      await loadPricing();
    }catch(err){ errEl.textContent = err.message; errEl.classList.remove('hidden'); }
    finally{ btn.disabled = false; }
  }

  async function deletePriceRule(ruleId){
    if(!confirm('حذف قاعدة السعر الخاصة بالمركز؟')) return;
    try{ await api(`/pricing/rules/${ruleId}`, {method:'DELETE'}); await loadPricing(); }
    catch(err){ alert('تعذّر حذف القاعدة: ' + err.message); }
  }

  // ---------------------------------------------------------------
  // تسجيل أصل جديد
  // ---------------------------------------------------------------
  // ---------------------------------------------------------------
  // إدارة المستخدمين (مشرف فقط)
  // ---------------------------------------------------------------
  function renderUsersTable(users){
    const tbody = document.getElementById('users-table-body');
    if(!users.length){
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--muted);">لا يوجد مستخدمون بعد</td></tr>`;
      return;
    }
    tbody.innerHTML = users.map(u=>`
      <tr>
        <td>${u.name}</td>
        <td class="mono">${u.email}</td>
        <td><span class="pill pill-muted">${u.role_label}</span></td>
        <td>${esc(u.branch_name || '—')}</td>
        <td>${u.last_login_at ? new Date(u.last_login_at).toLocaleString('ar-SA') : 'لم يسجل بعد'}</td>
        <td><span class="pill ${u.active ? 'pill-ok' : 'pill-danger'}">${u.active ? 'نشط' : 'معطّل'}</span></td>
        <td><button class="btn btn-outline btn-sm" onclick="Wethaq.setUserStatus('${u.id}', ${!u.active})">${u.active ? 'تعطيل الحساب' : 'تفعيل الحساب'}</button></td>
      </tr>`).join('');
  }

  async function loadBranchesForUsers(){
    const select = document.getElementById('user-branch');
    if(!select) return;
    try{
      const branches = await api('/branches');
      select.innerHTML = '<option value="">الفرع الافتراضي</option>' + branches.filter(b=>b.active).map(b=>`<option value="${b.id}">${esc(b.name)} — ${esc(b.city||b.code)}</option>`).join('');
    }catch(err){ console.error('branches fetch failed', err); }
  }

  async function refreshUsers(){
    try{
      const users = await api('/auth/users');
      renderUsersTable(users);
    }catch(err){
      document.getElementById('users-table-body').innerHTML =
        `<tr><td colspan="7" style="text-align:center;color:var(--danger);">${err.message}</td></tr>`;
    }
  }

  async function createUser(){
    const btn = document.getElementById('user-submit-btn');
    const errEl = document.getElementById('user-error');
    errEl.classList.add('hidden');

    const payload = {
      name: document.getElementById('user-name').value.trim(),
      email: document.getElementById('user-email').value.trim(),
      password: document.getElementById('user-password').value,
      role: document.getElementById('user-role').value,
      branch_id: document.getElementById('user-branch').value || null,
    };
    if(!payload.name || !payload.email || !payload.password){
      errEl.textContent = 'كل الحقول إلزامية.';
      errEl.classList.remove('hidden');
      return;
    }

    btn.disabled = true;
    try{
      await api('/auth/users', {method:'POST', body: payload});
      document.getElementById('user-name').value = '';
      document.getElementById('user-email').value = '';
      document.getElementById('user-password').value = '';
      await refreshUsers();
    }catch(err){
      errEl.textContent = err.message;
      errEl.classList.remove('hidden');
    }finally{
      btn.disabled = false;
    }
  }

  async function setUserStatus(userId, active){
    const action = active ? 'تفعيل' : 'تعطيل';
    if(!confirm(`تأكيد ${action} هذا الحساب؟`)) return;
    try{
      await api(`/auth/users/${userId}/status?active=${active}`, {method:'PATCH'});
      await refreshUsers();
    }catch(err){
      alert(`تعذّر ${action} الحساب: ` + err.message);
    }
  }

  async function registerAsset(){
    const btn = document.getElementById('reg-submit-btn');
    const errEl = document.getElementById('reg-error');
    errEl.classList.add('hidden');

    const stageValue = 'initial'; // فحص مركبة أساسي
    const payload = {
      asset_type: 'مركبة',
      manufacturer: document.getElementById('reg-manufacturer').value.trim(),
      model: document.getElementById('reg-model').value.trim(),
      year: document.getElementById('reg-year').value.trim() || null,
      plate: document.getElementById('reg-plate').value.trim() || null,
      vin: document.getElementById('reg-vin').value.trim() || null,
      odometer: document.getElementById('reg-odometer').value.trim() || null,
      notes: document.getElementById('reg-notes').value.trim() || null,
      inspection_type: 'فحص مركبة',
    };

    if(!payload.manufacturer || !payload.model){
      errEl.textContent = 'الشركة المصنّعة والموديل حقول إلزامية.';
      errEl.classList.remove('hidden');
      return;
    }

    btn.disabled = true;
    try{
      const asset = await api('/assets', {method:'POST', body: payload});
      const session = await api(`/assets/${asset.id}/sessions`, {method:'POST', body:{stage: stageValue}});
      state.assetId = asset.id;
      state.sessionId = session.session_id;
      state.activeAngleIndex = 0;
      state.analysisRunning = false;
      persist();
      Wethaq.go('capture');
    }catch(err){
      errEl.textContent = err.message;
      errEl.classList.remove('hidden');
    }finally{
      btn.disabled = false;
    }
  }

  // ---------------------------------------------------------------
  // الكاميرا
  // ---------------------------------------------------------------
  async function startCamera(){
    if(state.cameraStream) return;
    try{
      state.cameraStream = await navigator.mediaDevices.getUserMedia({video:{facingMode:'environment'}});
      const video = document.getElementById('cam-video');
      if(video) video.srcObject = state.cameraStream;
    }catch(err){
      console.warn('تعذّر تشغيل الكاميرا - استخدمي خيار الرفع من الاستوديو', err);
    }
  }
  function stopCamera(){
    if(state.cameraStream){
      state.cameraStream.getTracks().forEach(t=>t.stop());
      state.cameraStream = null;
    }
  }

  // ---------------------------------------------------------------
  // التصوير الحي الموجّه
  // ---------------------------------------------------------------
  function angleIcon(a){
    if(a.image_url) return `<img src="${API_BASE}${a.image_url}" alt="">`;
    if(a.done) return checkIcon;
    return carIcon;
  }

  const QUALITY_NAMES = {
    resolution: 'الدقة', blur: 'الوضوح', brightness: 'الإضاءة', framing: 'حجم السيارة بالإطار'
  };

  function renderActivePhotoQuality(){
    const el = document.getElementById('active-photo-quality');
    if(!el) return;
    const a = state.angleConfig[state.activeAngleIndex];
    if(!a || !a.uploaded){ el.classList.add('hidden'); el.innerHTML=''; return; }
    const checks = a.quality_report || [];
    const failed = checks.filter(c=>c.passed === false);
    const qualityScore = Number.isFinite(Number(a.quality_score)) ? Math.max(0, Math.min(100, Math.round(Number(a.quality_score)))) : null;
    const scoreClass = qualityScore === null ? '' : (qualityScore >= 85 ? 'excellent' : qualityScore >= 70 ? 'good' : 'low');
    el.classList.remove('hidden');
    el.innerHTML = `
      <div class="quality-score-head">
        <h4>تفاصيل جودة الصورة — ${esc(a.label)}</h4>
        ${qualityScore !== null ? `<div class="quality-score-badge ${scoreClass}"><b>${qualityScore}</b><span>/100</span></div>` : ''}
      </div>
      ${qualityScore !== null ? `<div class="quality-score-track"><span class="${scoreClass}" style="width:${qualityScore}%"></span></div>
        <div class="quality-score-note">درجة الجودة تجمع: الوضوح 35% · الإضاءة 25% · الدقة 20% · حجم السيارة 20%. القبول يتطلب اجتياز كل الشروط الإلزامية.</div>` : ''}
      ${checks.map(c=>`<div class="quality-check-row ${c.passed?'pass':'fail'}">
        <span class="q-name">${c.passed?'✓':'✕'} ${esc(QUALITY_NAMES[c.name] || c.name)}</span>
        <span class="q-message">${esc(c.message_ar || '')}${Number.isFinite(Number(c.score)) ? ` <b class="q-subscore">${Math.round(Number(c.score))}/100</b>` : ''}${Number.isFinite(Number(c.value)) ? ` <span class="mono">(${esc(c.value)})</span>` : ''}</span>
      </div>`).join('')}
      ${failed.length ? `<div class="quality-reject-reason"><b>سبب الرفض:</b> ${failed.map(c=>esc(c.message_ar)).join(' — ')}</div>` : '<div class="quality-feedback ok">✓ اجتازت الصورة جميع معايير الجودة.</div>'}
    `;
  }

  function renderAngleGrid(){
    const grid = document.getElementById('angle-grid');
    if(!grid) return;
    grid.innerHTML = state.angleConfig.map((a,i)=>`
      <div class="angle-tile ${i===state.activeAngleIndex?'active':''} ${a.done?'done':''} ${a.uploaded && !a.quality_accepted?'rejected':''}" data-i="${i}" onclick="Wethaq.selectAngle(${i})">
        ${a.uploaded ? `<button type="button" class="angle-delete-btn" title="حذف الصورة" aria-label="حذف الصورة" onclick="event.stopPropagation();Wethaq.deletePhoto('${esc(a.key)}')">×</button>` : ''}
        <div class="ic">${angleIcon(a)}</div>
        <span>${esc(a.label)}</span>
        ${a.uploaded ? `<span class="angle-status ${a.quality_accepted?'ok':'fail'}">${a.quality_accepted?'مقبولة':'مرفوضة'}${Number.isFinite(Number(a.quality_score)) ? ` · ${Math.round(Number(a.quality_score))}/100` : ''}</span>` : ''}
      </div>`).join('');
    renderActivePhotoQuality();
  }

  async function loadQualityCriteria(){
    const el = document.getElementById('quality-criteria-list');
    if(!el) return;
    try{
      const data = await api('/capture/quality-criteria');
      el.innerHTML = (data.criteria || []).map(c=>`<div class="quality-criterion">
        <b>${esc(c.label)}${Number.isFinite(Number(c.weight)) ? ` <span class="criterion-weight">${Math.round(Number(c.weight))}% من الدرجة</span>` : ''}</b><span class="rule">${esc(c.rule)}</span><p>${esc(c.why)}</p>
      </div>`).join('');
    }catch(err){
      el.innerHTML = '<div class="quality-feedback fail">تعذّر تحميل معايير الجودة من الخادم.</div>';
    }
  }

  async function deletePhoto(angleKey){
    if(!state.sessionId) return;
    if(!confirm('حذف هذه الصورة؟ ستحتاجين إلى تصوير/رفع صورة بديلة لهذه الزاوية.')) return;
    try{
      await api(`/sessions/${state.sessionId}/photos/${encodeURIComponent(angleKey)}`, {method:'DELETE'});
      const feedback = document.getElementById('upload-quality-feedback');
      if(feedback) feedback.innerHTML = '<div class="quality-feedback ok">تم حذف الصورة. يمكنك رفع صورة بديلة الآن.</div>';
      await refreshCaptureProgress();
    }catch(err){
      alert('تعذّر حذف الصورة: ' + err.message);
    }
  }

  function updateCamText(){
    const a = state.angleConfig[state.activeAngleIndex];
    if(!a) return;
    document.getElementById('cam-title').textContent = a.title;
    document.getElementById('cam-sub').textContent = a.sub;
  }

  function updateCaptureProgressUI(doneCount, total, readyForAnalysis, analyzed){
    document.getElementById('capture-progress-txt').textContent = `${doneCount} / ${total}`;
    document.getElementById('capture-progress-bar').style.width = (total ? doneCount/total*100 : 0) + '%';
    const button = document.getElementById('capture-continue');
    button.disabled = !readyForAnalysis || analyzed || state.analysisRunning;
    if(analyzed) button.textContent = 'تم التحليل تلقائيًا ✓';
  }

  async function refreshCaptureProgress(){
    if(!state.sessionId) return;
    try{
      const data = await api(`/sessions/${state.sessionId}/progress`);
      state.angleConfig = data.grid;
      const nextIdx = state.angleConfig.findIndex(a=>!a.done);
      state.activeAngleIndex = nextIdx === -1 ? 0 : nextIdx;
      renderAngleGrid();
      updateCamText();
      updateCaptureProgressUI(data.done_count, data.total, data.ready_for_analysis, data.analyzed);
      if(data.ready_for_analysis && !data.analyzed && !state.analysisRunning){
        await runAnalysis();
      }
    }catch(err){
      console.error('تعذّر جلب تقدّم التصوير', err);
    }
  }

  function showQualityFeedback(containerId, result){
    const el = document.getElementById(containerId);
    if(!el) return;
    const scoreText = Number.isFinite(Number(result.quality_score)) ? ` — جودة الصورة <b>${Math.round(Number(result.quality_score))}/100</b>` : '';
    if(result.accepted){
      el.innerHTML = `<div class="quality-feedback ok">✅ الصورة مقبولة${scoreText}.</div>`;
    } else {
      const failedChecks = (result.checks || []).filter(c=>c.passed === false);
      const items = failedChecks.length
        ? failedChecks.map(c=>`<li>${c.message_ar}</li>`).join('')
        : `<li>${result.checks && result.checks[0] && result.checks[0].message_ar || 'الصورة غير مقبولة'}</li>`;
      el.innerHTML = `<div class="quality-feedback fail">⚠️ الصورة غير مقبولة${scoreText}:<ul>${items}</ul></div>`;
    }
  }

  async function submitPhotoForAngle(angleKey, dataUrl, source){
    if(!state.sessionId) return {accepted:false, checks:[{message_ar:'لا توجد جلسة معاينة نشطة'}]};
    try{
      return await api(`/sessions/${state.sessionId}/photos`, {
        method:'POST', body: {angle_key: angleKey, image_base64: dataUrl, source},
      });
    }catch(err){
      return {accepted:false, checks:[{message_ar: err.message}]};
    }
  }

  async function submitPhoto(dataUrl, source){
    const angle = state.angleConfig[state.activeAngleIndex];
    if(!angle || !state.sessionId) return;
    const feedbackId = source === 'camera' ? 'cam-quality-feedback' : 'upload-quality-feedback';
    const result = await submitPhotoForAngle(angle.key, dataUrl, source);
    showQualityFeedback(feedbackId, result);
    await refreshCaptureProgress();
  }

  function readFileAsDataUrl(file){
    return new Promise((resolve, reject)=>{
      const r = new FileReader();
      r.onload = ()=>resolve(r.result);
      r.onerror = reject;
      r.readAsDataURL(file);
    });
  }

  async function handleUploadedFiles(fileList){
    const files = [...fileList].filter(f=>f.type.startsWith('image/'));
    const uploadPreview = document.getElementById('upload-preview');
    const feedbackEl = document.getElementById('upload-quality-feedback');

    // نثبّت قائمة الزوايا الناقصة *قبل* أي رفع - حتى لو صورة انرفضت
    // بمنتصف الدفعة، الصور التالية تروح لزوايا مختلفة لا نفس الزاوية
    // العالقة (هذا كان سبب "الصور ما تنعرف" لما ترفعين أكثر من صورة
    // دفعة وحدة وأول وحدة ترفض).
    const pendingAngles = state.angleConfig.filter(a => !a.done);
    const summary = [];

    for(let i = 0; i < files.length; i++){
      const file = files[i];
      const dataUrl = await readFileAsDataUrl(file);
      const targetAngle = pendingAngles[i];

      if(!targetAngle){
        summary.push({ok:false, text:`⚠️ ${file.name}: تم تجاهلها - كل الزوايا مكتملة أو محجوزة بهذي الدفعة بالفعل.`});
        continue;
      }

      const result = await submitPhotoForAngle(targetAngle.key, dataUrl, 'upload');
      if(result.accepted){
        summary.push({ok:true, text:`✅ ${targetAngle.label}: الصورة مقبولة.`});
      }else{
        const reasons = (result.checks || []).filter(c=>c.passed === false).map(c=>c.message_ar);
        summary.push({ok:false, text:`⚠️ ${targetAngle.label}: ${reasons[0] || 'الصورة غير مقبولة'}`});
      }

      const thumb = document.createElement('img');
      thumb.src = dataUrl;
      uploadPreview.appendChild(thumb);
      while(uploadPreview.children.length > 8){ uploadPreview.removeChild(uploadPreview.firstChild); }
    }

    await refreshCaptureProgress();

    if(feedbackEl){
      feedbackEl.innerHTML = summary.map(s =>
        `<div class="quality-feedback ${s.ok ? 'ok' : 'fail'}">${s.text}</div>`
      ).join('');
    }
  }

  // ---------------------------------------------------------------
  // التحليل
  // ---------------------------------------------------------------
  async function runAnalysis(){
    if(state.analysisRunning || !state.sessionId) return;
    const btn = document.getElementById('capture-continue');
    const originalText = btn.textContent;
    btn.disabled = true;
    btn.textContent = 'جارٍ التحليل بالذكاء الاصطناعي...';
    state.analysisRunning = true;
    try{
      stopCamera();
      await api(`/sessions/${state.sessionId}/analyze`, {method:'POST'});
      await loadReport(state.sessionId);
      Wethaq.go('report');
    }catch(err){
      alert('تعذّر التحليل: ' + err.message);
    }finally{
      state.analysisRunning = false;
      btn.textContent = originalText;
    }
  }

  // ---------------------------------------------------------------
  // تقرير فحص المركبة
  // ---------------------------------------------------------------
  function escapeHtml(value){
    return String(value ?? '').replace(/[&<>'"]/g, ch=>({
      '&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'
    })[ch]);
  }

  function formatDate(value){
    if(!value) return '—';
    try{ return new Date(value).toLocaleString('ar-SA'); }catch(e){ return '—'; }
  }

  function severityClass(severity){
    return severity === 'high' ? 'severity-high' : (severity === 'medium' ? 'severity-medium' : (severity === 'low' ? 'severity-low' : 'severity-unknown'));
  }

  function reviewLabel(status){
    if(status === 'edited') return 'مُعدّل من الفاحص';
    if(status === 'accepted' || status === 'accept') return 'صحيح حسب الفاحص';
    if(status === 'rejected') return 'اكتشاف خاطئ';
    return 'بانتظار المراجعة';
  }

  function reviewClass(status){
    return status === 'pending' || !status ? 'pill-warn' : 'pill-ok';
  }

  function decisionToneClass(tone){
    return ['ok','warn','danger','muted'].includes(tone) ? `tone-${tone}` : 'tone-muted';
  }

  function renderDamageOverlay(img){
    const card = img.closest('.report-photo-card');
    if(!card || !state.currentReport) return;
    const svg = card.querySelector('.damage-overlay');
    if(!svg || !img.naturalWidth || !img.naturalHeight) return;
    const angle = card.dataset.angle;
    const findings = (state.currentReport.damages || []).filter(d=>d.panel === angle && d.bbox);
    svg.setAttribute('viewBox', `0 0 ${img.naturalWidth} ${img.naturalHeight}`);
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.innerHTML = '';
    findings.forEach((d, idx)=>{
      const b = d.bbox || {};
      if([b.x,b.y,b.width,b.height].some(v=>typeof v !== 'number')) return;
      const group = document.createElementNS('http://www.w3.org/2000/svg','g');
      const rect = document.createElementNS('http://www.w3.org/2000/svg','rect');
      rect.setAttribute('x', b.x); rect.setAttribute('y', b.y);
      rect.setAttribute('width', Math.max(1,b.width)); rect.setAttribute('height', Math.max(1,b.height));
      rect.setAttribute('class', `damage-box ${severityClass(d.severity)}`);
      const text = document.createElementNS('http://www.w3.org/2000/svg','text');
      text.setAttribute('x', Math.max(4,b.x)); text.setAttribute('y', Math.max(18,b.y - 6));
      text.setAttribute('class','damage-box-label');
      text.textContent = `${idx+1} · ${d.damage_type_ar || 'ضرر'}`;
      group.appendChild(rect); group.appendChild(text); svg.appendChild(group);
    });
    const count = card.querySelector('.photo-damage-count');
    if(count){ count.textContent = findings.length ? `${findings.length} ضرر` : 'لا ضرر محدد'; }
  }

  async function loadReport(sessionId){
    try{
      const p = await api(`/sessions/${sessionId}/report`);
      state.currentReport = p;
      document.getElementById('report-session-id').value = sessionId;

      document.getElementById('ph-asset-name').textContent = p.asset.name || '—';
      document.getElementById('ph-report-number').textContent = `WTH-${sessionId.slice(0,8).toUpperCase()}`;
      document.getElementById('ph-asset-number').textContent = p.asset.asset_number || '—';
      document.getElementById('ph-plate').textContent = p.asset.plate || '—';
      document.getElementById('ph-year').textContent = [p.asset.model, p.asset.year].filter(Boolean).join(' · ') || '—';
      document.getElementById('ph-vin').textContent = p.asset.vin || '—';
      document.getElementById('ph-odometer').textContent = p.asset.odometer || '—';
      document.getElementById('ph-inspection-type').textContent = p.asset.inspection_type || '—';
      document.getElementById('ph-status').textContent = p.asset.status || '—';

      const rel = Math.round(p.reliability_score || 0);
      document.getElementById('ph-reliability-text').textContent = rel + '%';
      document.getElementById('ph-reliability-grade').textContent = rel + '٪';
      document.getElementById('ph-reliability-num').textContent = rel + '٪';

      const score = Math.round(p.damage_score || 0);
      document.getElementById('ph-score-grade').textContent = p.damage_grade || '—';
      document.getElementById('ph-score-num').textContent = score + ' / 100';

      const summary = p.summary || {};
      const totalDamage = summary.damage_count || 0;
      const reviewed = summary.reviewed_count || 0;
      const pending = summary.pending_review_count || 0;
      document.getElementById('ph-damage-count').textContent = totalDamage.toLocaleString('ar-SA');
      document.getElementById('ph-reviewed-count').textContent = `${reviewed} / ${totalDamage}`;
      const severityBits = [];
      if(summary.high_severity_count) severityBits.push(`${summary.high_severity_count} عالي`);
      if(summary.medium_severity_count) severityBits.push(`${summary.medium_severity_count} متوسط`);
      if(summary.low_severity_count) severityBits.push(`${summary.low_severity_count} منخفض`);
      document.getElementById('ph-damage-severity-summary').textContent = severityBits.join(' · ') || 'لا أضرار مرصودة';
      document.getElementById('ph-review-progress-text').textContent = pending ? `${pending} بانتظار المراجعة` : (totalDamage ? 'مراجعة مكتملة' : 'لا كشوفات');
      document.getElementById('damage-table-count').textContent = `${totalDamage} كشف`;

      const decision = p.decision || {};
      document.getElementById('ph-decision-label').textContent = decision.label_ar || '—';
      document.getElementById('ph-decision-note').textContent = decision.note_ar || '—';
      const decisionPill = document.getElementById('ph-decision-pill');
      decisionPill.textContent = decision.label_ar || 'مسودة';
      decisionPill.className = `decision-badge ${decisionToneClass(decision.tone)}`;
      const decisionCard = document.getElementById('executive-decision-card');
      decisionCard.dataset.tone = decision.tone || 'muted';

      const damages = p.damages || [];
      const damageTbody = document.getElementById('damage-report-tbody');
      if(damages.length){
        damageTbody.innerHTML = damages.map((d,idx)=>{
          const confPct = Math.round((d.confidence||0)*100);
          const severity = d.severity_ar || 'غير محددة';
          const costMin = (d.estimated_cost_min||0).toLocaleString('ar-SA');
          const costMax = (d.estimated_cost_max||0).toLocaleString('ar-SA');
          return `<tr>
            <td><b>${escapeHtml(d.panel_ar || '—')}</b></td>
            <td><span class="damage-name">${escapeHtml(d.damage_type_ar || 'ضرر')}</span></td>
            <td><span class="severity-pill ${severityClass(d.severity)}">${escapeHtml(severity)}</span></td>
            <td><div class="confidence-cell"><b>${confPct}٪</b><div class="confidence-bar"><i style="width:${confPct}%"></i></div></div></td>
            <td><span class="pill ${reviewClass(d.review_status)}">${escapeHtml(reviewLabel(d.review_status))}</span></td>
            <td>${escapeHtml(d.recommended_action_ar || 'يحدده الفاحص')}</td>
            <td class="cost-cell"><b>${costMin}–${costMax}</b><span>ر.س</span>${(()=>{
              const pr=d.pricing||{}, br=pr.breakdown||{};
              const source=pr.source_name || (pr.basis==='inspector_review' ? 'مراجعة الفاحص' : (pr.basis==='prototype_fallback' ? 'تقدير احتياطي' : '—'));
              const link=safeHttpUrl(pr.source_url);
              const checked=pr.source_checked_at ? new Date(pr.source_checked_at).toLocaleDateString('ar-SA') : '';
              const details=`قطعة ${Number(br.part_min||0).toLocaleString('ar-SA')}–${Number(br.part_max||0).toLocaleString('ar-SA')} · خدمة ${Number(br.service_min||0).toLocaleString('ar-SA')}–${Number(br.service_max||0).toLocaleString('ar-SA')}`;
              return `<small class="cost-source">${escapeHtml(details)}</small><small class="cost-source">${escapeHtml(source)}${checked ? ` · ${escapeHtml(checked)}` : ''}${link ? ` · <a href="${escapeHtml(link)}" target="_blank" rel="noopener">المصدر ↗</a>` : ''}</small>`;
            })()}</td>
          </tr>`;
        }).join('');
      } else {
        damageTbody.innerHTML = `<tr><td colspan="7" class="empty-cell">لا توجد أضرار مكتشفة في هذه المعاينة.</td></tr>`;
      }

      const repair = p.repair_estimate || {};
      const repairText = `${(repair.total_min||0).toLocaleString('ar-SA')} – ${(repair.total_max||0).toLocaleString('ar-SA')}`;
      document.getElementById('ph-repair-total').textContent = repairText;
      document.getElementById('ph-repair-total-top').textContent = repairText;
      const pricingBits = [];
      if(repair.market_sourced_count) pricingBits.push(`${repair.market_sourced_count} بسعر مرجعي/عقد`);
      if(repair.reviewed_count) pricingBits.push(`${repair.reviewed_count} عدّله الفاحص`);
      if(repair.fallback_count) pricingBits.push(`${repair.fallback_count} يحتاج تحديث كتالوج`);
      document.getElementById('ph-repair-note').textContent = `${repair.status || 'تقدير مرجعي يخضع لمراجعة الفاحص.'}${pricingBits.length ? ' · ' + pricingBits.join(' · ') : ''}`;

      document.getElementById('report-photos').innerHTML = (p.photos || []).map(ph=>{
        const n = damages.filter(d=>d.panel === ph.angle_key).length;
        return `<article class="report-photo-card" data-angle="${escapeHtml(ph.angle_key)}">
          <div class="report-photo-stage">
            <img src="${API_BASE}${ph.image_url}" alt="${escapeHtml(ph.label_ar)}" onload="Wethaq.renderDamageOverlay(this)">
            <svg class="damage-overlay" aria-hidden="true"></svg>
            <span class="photo-damage-count">${n ? `${n} ضرر` : 'لا ضرر محدد'}</span>
          </div>
          <div class="report-photo-caption"><b>${escapeHtml(ph.label_ar)}</b><span>${n ? 'يحتوي كشفًا آليًا' : 'لا يوجد صندوق ضرر'}</span></div>
        </article>`;
      }).join('') || `<p class="empty-cell">لا صور بعد.</p>`;

      document.getElementById('ph-formula-equation').textContent = p.formula.equation_ar;
      const lines = p.formula.lines || [];
      const linesHtml = lines.map(l=>`<div><span>${escapeHtml(l.label_ar)}</span><b>-${l.deduction}</b></div>`).join('');
      document.getElementById('formula-list').innerHTML = linesHtml +
        `<div class="total"><span>الدرجة النهائية</span><b>${p.formula.final_score} / 100</b></div>`;

      document.getElementById('ph-fp-sha').textContent = p.fingerprint.sha256 ? p.fingerprint.sha256.slice(0,24)+'…' : '—';
      document.getElementById('ph-fp-time').textContent = formatDate(p.fingerprint.inspected_at);
      document.getElementById('ph-fp-location').textContent = p.fingerprint.location_approx || 'غير متوفر';
      document.getElementById('ph-fp-inspector').textContent = p.fingerprint.inspector_name || '—';
      document.getElementById('ph-fp-approval').textContent = p.fingerprint.approval_status_ar || '—';

      const inspection = p.inspection || {};
      document.getElementById('audit-created-at').textContent = formatDate(inspection.created_at);
      document.getElementById('audit-analyzed-at').textContent = inspection.analyzed_at ? formatDate(inspection.analyzed_at) : 'بانتظار التحليل';
      document.getElementById('audit-analysis-dot').className = inspection.analyzed_at ? 'done' : '';
      document.getElementById('audit-review-status').textContent = pending ? `${pending} كشف بانتظار المراجعة` : (inspection.analyzed_at ? 'مكتملة' : 'لم تبدأ');
      document.getElementById('audit-review-dot').className = inspection.analyzed_at && !pending ? 'done' : '';
      document.getElementById('audit-approved-at').textContent = inspection.approved
        ? `${inspection.approved_by || 'المشرف'} · ${formatDate(inspection.approved_at)}` : 'بانتظار اعتماد المشرف';
      document.getElementById('audit-approval-dot').className = inspection.approved ? 'done' : '';
      const approvalChip = document.getElementById('approval-status-chip');
      const draftPill = document.getElementById('report-draft-pill');
      if(inspection.approved){
        approvalChip.textContent = 'معتمد'; approvalChip.className = 'pill pill-ok';
        draftPill.textContent = 'معتمد'; draftPill.className = 'pill pill-ok';
      } else {
        approvalChip.textContent = 'مسودة'; approvalChip.className = 'pill pill-warn';
        draftPill.textContent = 'مسودة'; draftPill.className = 'pill pill-warn';
      }
      document.getElementById('report-qr-image').src = `${API_BASE}/sessions/${sessionId}/qr.png`;
    }catch(err){
      alert('تعذّر تحميل التقرير: ' + err.message);
    }
  }

  function printReport(){
    window.print();
  }

  async function copyVerificationLink(){
    const sessionId = document.getElementById('report-session-id').value || state.sessionId;
    if(!sessionId) return;
    const url = `${API_BASE}/verify/${sessionId}`;
    try{
      await navigator.clipboard.writeText(url);
      alert('تم نسخ رابط التحقق.');
    }catch(e){
      prompt('انسخي رابط التحقق:', url);
    }
  }

  async function downloadReportPdf(){
    const sessionId = document.getElementById('report-session-id').value || state.sessionId;
    if(!sessionId) return;
    try{
      const blob = await apiBlob(`/sessions/${sessionId}/report.pdf`);
      const link = document.createElement('a');
      link.href = URL.createObjectURL(blob);
      link.download = `wethaq-vehicle-report-${sessionId.slice(0,8)}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
    }catch(err){
      alert('تعذّر تحميل ملف PDF: ' + err.message);
    }
  }

  // ---------------------------------------------------------------
  // مقارنة الحالة
  // ---------------------------------------------------------------
  async function loadCompare(assetId){
    document.getElementById('compare-asset-id').value = assetId;
    const tbody = document.getElementById('compare-table-body');
    try{
      const data = await api(`/assets/${assetId}/compare`);

      document.getElementById('compare-suggested-action').textContent = data.suggested_action_ar;
      document.getElementById('compare-diff-label').textContent = data.verdict_ar;

      const beforeEl = document.getElementById('compare-before');
      const afterEl = document.getElementById('compare-after');
      if(data.before_image_url){
        beforeEl.style.backgroundImage = `url(${API_BASE}${data.before_image_url})`;
        beforeEl.style.backgroundSize = 'cover'; beforeEl.style.backgroundPosition = 'center';
      }
      if(data.after_image_url){
        afterEl.style.backgroundImage = `url(${API_BASE}${data.after_image_url})`;
        afterEl.style.backgroundSize = 'cover'; afterEl.style.backgroundPosition = 'center';
      }

      if(data.rows && data.rows.length){
        tbody.innerHTML = data.rows.map(r=>`
          <tr>
            <td>${r.panel_ar}</td>
            <td>${r.initial_state_ar}</td>
            <td>${r.delivery_state_ar}</td>
            <td><span class="pill ${pillClass(r.pill_type)}">${r.result_ar}</span></td>
          </tr>`).join('');
      } else {
        tbody.innerHTML = `<tr><td colspan="4" style="text-align:center;color:var(--muted);">لا فروقات مكتشفة</td></tr>`;
      }
    }catch(err){
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--danger);">${err.message}</td></tr>`;
    }
  }

  // ---------------------------------------------------------------
  // اعتماد المعاين / المشرف
  // ---------------------------------------------------------------
  function renderReviewList(items){
    const container = document.getElementById('review-list');
    if(!items.length){
      container.innerHTML = `<p style="font-size:13px;color:var(--muted);">لا توجد كشوفات بحاجة مراجعة في هذه الجلسة.</p>`;
      return;
    }
    container.innerHTML = items.map((it, idx)=>`
      <div class="card review-item" data-finding-id="${it.id}">
        <div class="dmg-thumb" style="width:46px;height:46px;">${carIcon}</div>
        <div class="dmg-info" style="flex:1;"><b>${it.panel_ar}</b><span>${it.damage_type_ar} — ثقة ${Math.round(it.confidence*100)}٪</span><span>${it.recommended_action_ar || ''} · ${(it.estimated_cost_min||0).toLocaleString('ar-SA')}–${(it.estimated_cost_max||0).toLocaleString('ar-SA')} ر.س</span></div>
        <div class="radio-group">
          <label class="mini-radio ${it.review_status==='accept' ? 'chosen-accept' : ''}">
            <input type="radio" name="r${idx}" ${it.review_status==='accept'?'checked':''} onclick="Wethaq.reviewChoice('${it.id}', this, 'accept')"> اعتماد
          </label>
          <label class="mini-radio ${it.review_status==='edited' ? 'chosen-edit' : ''}">
            <input type="radio" name="r${idx}" ${it.review_status==='edited'?'checked':''} onclick="Wethaq.reviewChoice('${it.id}', this, 'edit', ${Number(it.estimated_cost_min||0)}, ${Number(it.estimated_cost_max||0)})"> يحتاج تعديل
          </label>
          <label class="mini-radio ${it.review_status==='rejected' ? 'chosen-reject' : ''}">
            <input type="radio" name="r${idx}" ${it.review_status==='rejected'?'checked':''} onclick="Wethaq.reviewChoice('${it.id}', this, 'reject')"> اكتشاف خاطئ
          </label>
        </div>
      </div>`).join('');
  }

  async function loadReview(sessionId){
    document.getElementById('review-session-id').value = sessionId;
    try{
      const data = await api(`/sessions/${sessionId}/review`);
      renderReviewList(data.items);
      document.getElementById('review-count').textContent = data.reviewed;
      document.getElementById('review-total').textContent = data.total;
      const approveBtn = document.getElementById('final-approve-btn');
      if(data.approved){
        approveBtn.textContent = 'تم اعتماد التقرير ✓';
        approveBtn.disabled = true;
      } else {
        approveBtn.textContent = 'اعتماد التقرير النهائي';
        approveBtn.disabled = !data.ready_for_final_approve;
      }
    }catch(err){
      alert('تعذّر تحميل قائمة المراجعة: ' + err.message);
    }
  }

  async function reviewChoice(findingId, el, kind, currentMin=0, currentMax=0){
    let editedText = null;
    let minCost = null;
    let maxCost = null;
    if(kind === 'edit'){
      editedText = prompt('اكتبي وصف الكشف بعد التعديل:');
      if(!editedText){ el.checked = false; return; }
      minCost = Number(prompt('الحد الأدنى لتكلفة الإصلاح بالريال:', String(currentMin)));
      maxCost = Number(prompt('الحد الأعلى لتكلفة الإصلاح بالريال:', String(currentMax)));
      if(!Number.isFinite(minCost) || !Number.isFinite(maxCost) || minCost < 0 || maxCost < minCost){
        alert('نطاق التكلفة غير صالح.'); el.checked = false; return;
      }
    }
    try{
      await api(`/findings/${findingId}/review`, {method:'POST', body:{decision: kind, edited_detail_ar: editedText, estimated_cost_min:minCost, estimated_cost_max:maxCost}});
      const label = el.closest('.mini-radio');
      const group = label.closest('.radio-group');
      group.querySelectorAll('.mini-radio').forEach(l=>l.classList.remove('chosen-accept','chosen-edit','chosen-reject'));
      label.classList.add(kind==='accept' ? 'chosen-accept' : (kind==='edit' ? 'chosen-edit' : 'chosen-reject'));
      await loadReview(state.sessionId);
    }catch(err){
      alert('تعذّر حفظ المراجعة: ' + err.message);
      el.checked = false;
    }
  }

  async function finalApprove(){
    try{
      await api(`/sessions/${state.sessionId}/approve`, {method:'POST'});
      await loadReview(state.sessionId);
      await refreshAssets();
    }catch(err){
      alert('تعذّر الاعتماد: ' + err.message);
    }
  }

  async function rejectSession(){
    const reason = prompt('اكتبي سبب الرفض/التجاوز (إلزامي للتدقيق):');
    if(!reason) return;
    try{
      await api(`/sessions/${state.sessionId}/reject`, {method:'POST', body:{reason}});
      alert('تم تسجيل الإجراء بنجاح.');
      await loadReview(state.sessionId);
      await refreshAssets();
    }catch(err){
      alert('تعذّر تنفيذ الإجراء: ' + err.message);
    }
  }

  // ---------------------------------------------------------------
  // فتح تقرير فحص مركبة من جدول المركبات
  // ---------------------------------------------------------------
  async function openAssetReport(assetId){
    try{
      const asset = await api(`/assets/${assetId}`);
      state.assetId = assetId;
      if(asset.latest_session_id){
        state.sessionId = asset.latest_session_id;
        persist();
        await loadReport(state.sessionId);
        Wethaq.go('report');
      } else {
        alert('لا يوجد فحص لهذه المركبة بعد - ابدئي جلسة فحص جديدة.');
      }
    }catch(err){
      alert('تعذّر فتح المركبة: ' + err.message);
    }
  }

  // ---------------------------------------------------------------
  // كائن Wethaq العام (المستخدَم من onclick بالـ HTML)
  // ---------------------------------------------------------------
  const Wethaq = {
    go(view){
      stopCamera();
      document.querySelectorAll('.view').forEach(v=>v.classList.remove('active'));
      const target = document.getElementById('view-'+view);
      if(target) target.classList.add('active');
      document.querySelectorAll('.sb-link').forEach(l=>l.classList.toggle('active', l.dataset.view===view));
      document.querySelector('.content').scrollTo?.(0,0);
      window.scrollTo(0,0);
      closeSidebarMobile();

      if(view==='dashboard') refreshDashboard();
      else if(view==='assets') refreshAssets();
      else if(view==='capture'){ startCamera(); loadQualityCriteria(); refreshCaptureProgress(); }
      else if(view==='report' && state.sessionId) loadReport(state.sessionId);
      else if(view==='compare' && state.assetId) loadCompare(state.assetId);
      else if(view==='review' && state.sessionId) loadReview(state.sessionId);
      else if(view==='users'){ loadBranchesForUsers(); refreshUsers(); }
      else if(view==='pricing') loadPricing();

      if(view==='report'){
        const sealEl = document.querySelector('#view-report .seal');
        if(sealEl){ sealEl.classList.remove('seal-pop'); void sealEl.offsetWidth; sealEl.classList.add('seal-pop'); }
      }
    },
    selectAngle(i){
      state.activeAngleIndex = i;
      updateCamText();
      renderAngleGrid();
      renderActivePhotoQuality();
    },
    registerAsset,
    createUser,
    setUserStatus,
    createPriceRule,
    deletePriceRule,
    deletePhoto,
    runAnalysis,
    downloadReportPdf,
    printReport,
    copyVerificationLink,
    renderDamageOverlay,
    reviewChoice,
    finalApprove,
    rejectSession,
    openAssetReport,
    setCaptureMode(mode){
      document.querySelectorAll('.mode-btn').forEach(b=>b.classList.toggle('active', b.dataset.mode===mode));
      document.getElementById('capture-camera-block').classList.toggle('hidden', mode!=='camera');
      document.getElementById('capture-upload-block').classList.toggle('hidden', mode!=='upload');
      if(mode==='camera') startCamera(); else stopCamera();
    },
  };
  window.Wethaq = Wethaq;

  // ---------------------------------------------------------------
  // ربط أحداث DOM الثابتة
  // ---------------------------------------------------------------
  document.getElementById('shutter-btn').addEventListener('click', async function(){
    const flash = document.getElementById('cam-flash');
    flash.classList.remove('go'); void flash.offsetWidth; flash.classList.add('go');

    const video = document.getElementById('cam-video');
    const canvas = document.getElementById('cam-canvas');
    if(!video.videoWidth){
      showQualityFeedback('cam-quality-feedback', {accepted:false, checks:[{message_ar:'الكاميرا غير متاحة على هذا الجهاز/المتصفح - جرّبي خيار الرفع من الاستوديو.'}]});
      return;
    }
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext('2d').drawImage(video, 0, 0);
    const dataUrl = canvas.toDataURL('image/jpeg', 0.9);
    await submitPhoto(dataUrl, 'camera');
  });

  const uploadZone = document.getElementById('upload-zone');
  const uploadInput = document.getElementById('upload-input');
  if(uploadZone){
    uploadZone.addEventListener('click', ()=> uploadInput.click());
    uploadInput.addEventListener('change', e=> handleUploadedFiles(e.target.files));
    ['dragover','dragenter'].forEach(evt=>{
      uploadZone.addEventListener(evt, e=>{ e.preventDefault(); uploadZone.classList.add('dragover'); });
    });
    ['dragleave','drop'].forEach(evt=>{
      uploadZone.addEventListener(evt, e=>{ e.preventDefault(); uploadZone.classList.remove('dragover'); });
    });
    uploadZone.addEventListener('drop', e=>{
      e.preventDefault();
      if(e.dataTransfer?.files?.length) handleUploadedFiles(e.dataTransfer.files);
    });
  }

  const slider = document.getElementById('compare-slider');
  const afterImg = document.getElementById('compare-after');
  const handle = document.getElementById('compare-handle');
  function setCompare(val){
    afterImg.style.clipPath = `inset(0 0 0 ${val}%)`;
    handle.style.left = val + '%';
  }
  if(slider){ slider.addEventListener('input', e=> setCompare(e.target.value)); setCompare(50); }

  document.querySelectorAll('.sb-link').forEach(link=>{
    link.addEventListener('click', function(e){
      e.preventDefault();
      Wethaq.go(this.dataset.view);
    });
  });

  const sidebar = document.getElementById('sidebar');
  const overlay = document.getElementById('overlay');
  function closeSidebarMobile(){ sidebar.classList.remove('open'); overlay.classList.remove('show'); }
  document.getElementById('hamburger-btn').addEventListener('click', function(){
    sidebar.classList.toggle('open');
    overlay.classList.toggle('show');
  });
  overlay.addEventListener('click', closeSidebarMobile);

  // تعبئة تلقائية لبيانات الحسابات التجريبية عند اختيار الدور - للتجربة
  // فقط، احذفيها عند الربط بحسابات حقيقية
  const DEMO_CREDENTIALS = {
    inspector: '', supervisor: '',
  };
  document.querySelectorAll('.role-tab').forEach(tab=>{
    tab.addEventListener('click', function(){
      document.querySelectorAll('.role-tab').forEach(t=>t.classList.remove('active'));
      this.classList.add('active');
      const role = this.dataset.role;
      document.getElementById('login-email').value = '';
      document.getElementById('login-pass').value = '';
    });
  });

  const forgotModal = document.getElementById('forgot-modal');
  document.getElementById('forgot-password-link').addEventListener('click', function(e){
    e.preventDefault();
    forgotModal.classList.remove('hidden');
    document.getElementById('forgot-email').value = document.getElementById('login-email').value || '';
  });
  document.getElementById('forgot-close').addEventListener('click', ()=>forgotModal.classList.add('hidden'));
  document.getElementById('forgot-send').addEventListener('click', async function(){
    const email = document.getElementById('forgot-email').value.trim();
    if(!email) return alert('أدخلي البريد الإلكتروني');
    try{
      const data = await api('/auth/forgot-password', {method:'POST', body:{email}});
      document.getElementById('reset-step').classList.remove('hidden');
      document.getElementById('forgot-reset').classList.remove('hidden');
      document.getElementById('forgot-send').classList.add('hidden');
      document.getElementById('forgot-msg').textContent = data.dev_reset_code ? `رمز الاستعادة المحلي: ${data.dev_reset_code}` : data.message;
    }catch(err){ alert(err.message); }
  });
  document.getElementById('forgot-reset').addEventListener('click', async function(){
    const email = document.getElementById('forgot-email').value.trim();
    const reset_code = document.getElementById('reset-code').value.trim();
    const new_password = document.getElementById('reset-new-pass').value;
    try{
      await api('/auth/reset-password', {method:'POST', body:{email, reset_code, new_password}});
      alert('تم تحديث كلمة المرور. يمكنك تسجيل الدخول الآن.');
      forgotModal.classList.add('hidden');
      document.getElementById('login-email').value = email;
    }catch(err){ alert(err.message); }
  });

  document.getElementById('login-form').addEventListener('submit', async function(e){
    e.preventDefault();
    const email = document.getElementById('login-email').value.trim();
    const password = document.getElementById('login-pass').value;
    const submitBtn = this.querySelector('button[type=submit]');
    submitBtn.disabled = true;
    try{
      const data = await api('/auth/login', {method:'POST', body:{email, password}});
      state.token = data.token;
      state.user = {
        id: data.user_id, name: data.name, role: data.role,
        role_label: data.role_label, avatar: data.avatar, allowed_views: data.allowed_views,
      };
      persist();
      document.getElementById('login-screen').classList.add('hidden');
      document.getElementById('app-shell').classList.remove('hidden');
      applyRole();
      Wethaq.go('dashboard');
    }catch(err){
      alert('فشل تسجيل الدخول: ' + err.message);
    }finally{
      submitBtn.disabled = false;
    }
  });

  document.getElementById('logout-btn').addEventListener('click', function(){
    stopCamera();
    sessionStorage.clear();
    state.token = null; state.user = null; state.assetId = null; state.sessionId = null;
    document.getElementById('app-shell').classList.add('hidden');
    document.getElementById('login-screen').classList.remove('hidden');
    document.getElementById('login-form').reset();
  });

  // ---------------------------------------------------------------
  // استرجاع جلسة محفوظة عند إعادة تحميل الصفحة
  // ---------------------------------------------------------------
  if(state.token && state.user){
    document.getElementById('login-screen').classList.add('hidden');
    document.getElementById('app-shell').classList.remove('hidden');
    applyRole();
    Wethaq.go('dashboard');
  }
})();
