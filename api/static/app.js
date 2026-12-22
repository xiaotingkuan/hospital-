const $ = (selector) => document.querySelector(selector);
const view = $('#view');
const dialog = $('#editor');
const roles = { patient: '患者', doctor: '医生', campus_admin: '院区管理员', super_admin: '总管理员' };
const statuses = { draft: '未发布', open: '已放号', closed: '已停号', booked: '已预约', cancelled: '已退号', visiting: '接诊中', completed: '已完成' };
const menus = {
  guest: [['booking', '⌕', '预约挂号']],
  patient: [['booking', '⌕', '预约挂号'], ['history', '▤', '我的挂号']],
  doctor: [['doctor', '▤', '我的排班']],
  campus_admin: [['admin-schedules', '▦', '排班与号源'], ['departments', '▣', '科室管理'], ['doctors', '♙', '医生管理'], ['admin-orders', '▤', '本院挂号']],
  super_admin: [['statistics', '▦', '院区统计'], ['all-doctors', '♙', '全院医生管理'], ['accounts', '♙', '开通后台账号']]
};
const portals = {
  patient: { name: '患者端', roles: ['patient'], icon: '✚', description: '查询院区号源、预约挂号与个人挂号记录。' },
  doctor: { name: '医生端', roles: ['doctor'], icon: '♙', description: '查看本人排班、患者预约名单和接诊状态。' },
  admin: { name: '管理员端', roles: ['campus_admin', 'super_admin'], icon: '▦', description: '维护院区资源、排班号源及全院挂号统计。' }
};
const portal = location.pathname.replace(/^\//, '') || 'home';
const currentPortal = portals[portal];

let session = null;
try { session = JSON.parse(sessionStorage.getItem('hospital-session')); } catch { sessionStorage.removeItem('hospital-session'); }
const state = { page: '', campuses: [], campus: null, department: '', date: '', schedule: null, statisticsPeriod: 'last7', generation: 0 };
let dialogAction = null;
let actions = new Map();
let actionId = 0;

function escape(value) {
  return String(value ?? '').replace(/[&<>"']/g, (character) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[character]);
}

async function api(path, method = 'GET', data) {
  const headers = { Accept: 'application/json' };
  if (session) headers.Authorization = `Bearer ${session.token}`;
  if (data !== undefined) headers['Content-Type'] = 'application/json';
  const response = await fetch(path, { method, headers, body: data === undefined ? undefined : JSON.stringify(data) });
  let body;
  try { body = await response.json(); } catch { throw new Error('服务暂时不可用，请稍后重试。'); }
  if (!response.ok) throw new Error(body.error || `请求失败 (${response.status})`);
  return body;
}

function notify(message, error = false) {
  const notice = $('#notice');
  notice.textContent = message;
  notice.classList.toggle('error', error);
  notice.hidden = false;
}

function clearNotice() { $('#notice').hidden = true; }
function campusName(id) { return state.campuses.find((campus) => campus.campus_id === Number(id))?.name || `院区 ${id}`; }
function userRole() { return session?.user?.role || 'guest'; }
function badge(status) { return `<span class="badge ${escape(status)}">${escape(statuses[status] || status)}</span>`; }

function formatDate(value) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return escape(value);
  return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }).format(date);
}

function localDate(value) {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return new Date(date.getTime() + 8 * 3600 * 1000).toISOString().slice(0, 16);
}

function shortId(id) { return `<span title="${escape(id)}" class="mono">${escape(id?.slice(0, 10) || '—')}</span>`; }

function button(label, handler, style = '', disabled = false) {
  const id = String(++actionId);
  actions.set(id, handler);
  return `<button type="button" class="${escape(style)}" data-action="${id}" ${disabled ? 'disabled' : ''}>${escape(label)}</button>`;
}

function headline(title, subtitle, extra = '') {
  return `<div class="headline"><div><h1>${escape(title)}</h1><p>${escape(subtitle)}</p></div>${extra}</div>`;
}

function table(headers, rows, empty = '暂无记录') {
  if (!rows.length) return `<div class="empty"><strong>${escape(empty)}</strong></div>`;
  return `<div class="table-wrap"><table><thead><tr>${headers.map((header) => `<th>${escape(header)}</th>`).join('')}</tr></thead><tbody>${rows.map((row) => `<tr>${row.map((cell) => `<td>${cell}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}

function panel(title, content, extra = '') {
  return `<section class="panel"><div class="panel-title"><h2>${escape(title)}</h2>${extra}</div>${content}</section>`;
}

function options(items, selected = '') {
  return items.map(([value, label]) => `<option value="${escape(value)}" ${String(value) === String(selected) ? 'selected' : ''}>${escape(label)}</option>`).join('');
}

function field(name, label, type = 'text', value = '', choices = [], attributes = '') {
  const control = type === 'select'
    ? `<select name="${escape(name)}" required>${options(choices, value)}</select>`
    : `<input name="${escape(name)}" type="${escape(type)}" value="${escape(value)}" ${attributes} required>`;
  return `<label class="field"><span>${escape(label)}</span>${control}</label>`;
}

function openDialog(title, fields, action, label = '确认') {
  $('#dialog-title').textContent = title;
  $('#dialog-fields').innerHTML = fields;
  $('#dialog-error').textContent = '';
  $('#dialog-submit').textContent = label;
  $('#dialog-submit').disabled = false;
  dialogAction = action;
  dialog.showModal();
}

function closeDialog() { if (dialog.open) dialog.close(); }
$('#dialog-close').addEventListener('click', closeDialog);
$('#dialog-cancel').addEventListener('click', closeDialog);
$('#dialog-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!dialogAction) return;
  const submit = $('#dialog-submit');
  submit.disabled = true;
  $('#dialog-error').textContent = '';
  try { await dialogAction(Object.fromEntries(new FormData(event.currentTarget))); }
  catch (error) { $('#dialog-error').textContent = error.message; }
  finally { submit.disabled = false; }
});

function setSession(value) {
  session = value;
  if (value) sessionStorage.setItem('hospital-session', JSON.stringify(value));
  else sessionStorage.removeItem('hospital-session');
  state.schedule = null;
  state.page = activeMenu()[0][0];
}

function activeMenu() {
  if (portal === 'home') return [['home', '⌂', '系统入口']];
  if (session) return menus[userRole()];
  if (portal === 'patient') return menus.guest;
  return [['staff-login', '♙', `${currentPortal.name}登录`]];
}

function authDialog(register = false) {
  const fields = [
    ...(register ? [field('display_name', '姓名', 'text', '', [], 'maxlength="80" autocomplete="name"')] : []),
    field('username', '账号', 'text', '', [], 'maxlength="40" autocomplete="username"'),
    field('password', '密码', 'password', '', [], `maxlength="128" ${register ? 'minlength="8" autocomplete="new-password"' : 'autocomplete="current-password"'}`)
  ].join('');
  openDialog(register ? '患者注册' : `${currentPortal.name}登录`, fields + (register ? '<p class="dialog-text">密码至少 8 位。</p>' : ''), async (data) => {
    if (register) await api('/auth/register', 'POST', data);
    const result = await api('/auth/login', 'POST', { username: data.username, password: data.password });
    if (!currentPortal.roles.includes(result.user.role)) throw new Error(`此账号属于${roles[result.user.role]}，请从对应入口登录。`);
    setSession(result);
    closeDialog();
    await render();
    notify(register ? '注册成功，已登录。' : '登录成功。');
  }, register ? '注册并登录' : '登录');
}

function renderNavigation() {
  const menu = activeMenu();
  if (!menu.some(([page]) => page === state.page)) state.page = menu[0][0];
  $('#navigation').innerHTML = menu.map(([page, icon, label]) => `<button type="button" class="nav-button ${page === state.page ? 'active' : ''}" data-page="${page}"><span class="nav-icon">${icon}</span>${label}</button>`).join('') + (portal === 'home' ? '' : '<a class="nav-button" href="/"><span class="nav-icon">⌂</span>返回系统入口</a>');
  $('#breadcrumb').textContent = portal === 'home' ? '澄州市安和医院 / 系统入口' : `${currentPortal.name} / ${menu.find(([page]) => page === state.page)[2]}`;
  $('#identity').innerHTML = portal === 'home' ? '' : session
    ? `<span class="identity-name">${escape(session.user.display_name)} <span class="identity-role">${escape(roles[session.user.role])}${session.user.campus_id ? ' · ' + escape(campusName(session.user.campus_id)) : ''}</span></span>${button('退出', async () => { setSession(null); await render(); }, 'secondary')}`
    : `${portal === 'patient' ? button('患者注册', () => authDialog(true), 'secondary') : ''}${button('登录', () => authDialog())}`;
}

function homePage() {
  return headline('澄州市安和医院', '多院区门诊挂号服务 · 请选择使用入口') +
    `<div class="portal-grid">${Object.entries(portals).map(([key, item]) => `<a href="/${key}" class="portal-card"><span class="portal-icon">${item.icon}</span><h2>${item.name}</h2><p>${item.description}</p><span class="portal-enter">进入${item.name} <span>→</span></span></a>`).join('')}</div>` +
    panel('服务院区', `<div class="portal-campus-list">${state.campuses.map((campus) => `<div><strong>${escape(campus.name)}</strong><p>${escape(campus.address)}</p></div>`).join('')}</div>`);
}

function staffLoginPage() {
  return headline(currentPortal.name, currentPortal.description) +
    `<section class="panel staff-login"><span class="portal-icon">${currentPortal.icon}</span><h2>${currentPortal.name}登录</h2><p>${portal === 'admin' ? '院区管理员与总管理员使用各自账号登录。' : '请使用医院开通的医生账号登录。'}</p>${button('登录工作台', () => authDialog())}</section>`;
}

async function mutate(path, method, data, message) {
  await api(path, method, data);
  closeDialog();
  await render();
  notify(message);
}

function confirmAction(title, description, action) {
  openDialog(title, `<p class="dialog-text">${escape(description)}</p>`, action);
}

async function bookingPage() {
  if (!state.campuses.length) return headline('预约挂号', '请选择就诊院区') + panel('院区', '<div class="empty">当前没有可用院区，请稍后重试。</div>');
  if (!state.campuses.some((item) => item.campus_id === state.campus)) state.campus = state.campuses[0].campus_id;
  const campus = state.campus;
  const query = new URLSearchParams();
  if (state.department) query.set('department_id', state.department);
  if (state.date) query.set('date', state.date);
  const [departmentResult, scheduleResult] = await Promise.all([
    api(`/campuses/${campus}/departments`), api(`/campuses/${campus}/schedules?${query}`)
  ]);
  const departments = departmentResult.items;
  const cards = state.campuses.map((item) => `<button class="campus-card ${item.campus_id === campus ? 'active' : ''}" type="button" data-campus="${item.campus_id}"><span class="campus-symbol">✚</span><strong>${escape(item.name)}</strong><small>${escape(item.address)}</small></button>`).join('');
  const filters = `<div class="panel-body"><form id="booking-filter" class="filter-row"><label class="field"><span>科室</span><select name="department_id">${options([['', '全部科室'], ...departments.map((item) => [item.department_id, item.name])], state.department)}</select></label><label class="field"><span>就诊日期</span><input name="date" type="date" value="${escape(state.date)}"></label><button type="submit">查询号源</button></form></div>`;
  const rows = scheduleResult.items.map((item) => [
    `<strong>${escape(item.doctor_name)}</strong><small class="utility">${escape(departments.find((department) => department.department_id === item.department_id)?.name || '')}</small>`,
    formatDate(item.starts_at), formatDate(item.ends_at), `<strong>${escape(item.remaining)}</strong>`,
    button(item.remaining > 0 ? '预约挂号' : '已约满', () => {
      if (!session) { authDialog(); return; }
      confirmAction('确认挂号', `${campusName(campus)} · ${item.doctor_name} · ${formatDate(item.starts_at)}`, () => mutate('/patient/appointments', 'POST', { campus_id: campus, schedule_id: item.schedule_id }, '挂号成功，可在我的挂号中查看。'));
    }, '', item.remaining <= 0)
  ]);
  return headline('预约挂号', '选择院区、科室与就诊日期，查询实时号源。') +
    `<div class="home-banner"><div><strong>线上预约 · 就诊更便捷</strong><p>统一账号可查询各院区号源，并管理个人预约记录。</p></div><span class="banner-plus">✚</span></div><div class="campus-grid">${cards}</div>` +
    panel(`${campusName(campus)}号源查询`, filters) + panel('可预约排班', table(['医生 / 科室', '开诊时间', '结束时间', '剩余号源', '操作'], rows, '当前条件下暂无可预约排班'), `<span class="muted">共 ${rows.length} 条</span>`);
}

async function ordersPage(admin = false) {
  const { items } = await api(admin ? '/admin/appointments' : '/patient/appointments');
  if (admin) {
    const detail = (item) => {
      const info = [
        ['院区', campusName(item.campus_id)], ['患者姓名', item.patient_name], ['患者账号', item.patient_username],
        ['患者编号', item.patient_id], ['科室', item.department_name], ['医生姓名', item.doctor_name],
        ['医生职称', item.doctor_title], ['医生编号', item.doctor_id], ['开诊时间', formatDate(item.starts_at)],
        ['结束时间', formatDate(item.ends_at)], ['挂号状态', statuses[item.status]], ['预约时间', formatDate(item.created_at)],
        ['退号时间', formatDate(item.cancelled_at)], ['挂号单号', item.appointment_id], ['排班编号', item.schedule_id]
      ];
      openDialog('挂号详情', `<dl class="appointment-details">${info.map(([label, value]) => `<dt>${escape(label)}</dt><dd>${escape(value || '—')}</dd>`).join('')}</dl>`, () => closeDialog(), '关闭详情');
    };
    const rows = items.map((item) => [
      escape(campusName(item.campus_id)),
      `<strong>${escape(item.patient_name || '未知患者')}</strong><small class="utility">${escape(item.patient_username || '—')}</small>`,
      `${escape(item.department_name)}<small class="utility">${escape(item.doctor_name)} · ${escape(item.doctor_title)}</small>`,
      `${formatDate(item.starts_at)}<small class="utility">至 ${formatDate(item.ends_at)}</small>`,
      `${badge(item.status)}${item.cancelled_at ? `<small class="utility">退号 ${formatDate(item.cancelled_at)}</small>` : ''}`,
      formatDate(item.created_at),
      `${shortId(item.appointment_id)}<div class="actions" style="margin-top:5px">${button('详情', () => detail(item), 'secondary')}</div>`
    ]);
    return headline('本院挂号', '查看本院患者、医生、科室及预约信息。', button('刷新', render, 'secondary')) + panel('挂号记录', table(['院区', '患者 / 账号', '科室 / 医生', '就诊时段', '挂号状态', '预约时间', '挂号单号'], rows), `<span class="muted">共 ${rows.length} 条</span>`);
  }
  const rows = items.map((item) => [escape(campusName(item.campus_id)), shortId(item.appointment_id), shortId(item.schedule_id), badge(item.status), formatDate(item.created_at),
    item.status === 'booked' ? button('退号', () => confirmAction('确认退号', '退号后将释放该次预约的号源。', () => mutate(`/patient/appointments/${item.campus_id}/${item.appointment_id}/cancel`, 'POST', undefined, '退号成功。')), 'danger') : '—']);
  return headline('我的挂号', '查看各院区的全部个人预约记录。', button('刷新', render, 'secondary')) + panel('挂号记录', table(['院区', '挂号单号', '排班编号', '预约状态', '预约时间', '操作'], rows), `<span class="muted">共 ${rows.length} 条</span>`);
}

async function doctorPage() {
  const { items } = await api('/doctor/schedules');
  const rows = items.map((item) => [escape(campusName(item.campus_id)), formatDate(item.starts_at), formatDate(item.ends_at), badge(item.state), `${escape(item.capacity - item.remaining)} / ${escape(item.capacity)}`, button('查看预约', async () => { state.schedule = { id: item.schedule_id, campus: item.campus_id }; await render(); }, 'secondary')]);
  let patients = '';
  if (state.schedule && items.some((item) => item.schedule_id === state.schedule.id && item.campus_id === state.schedule.campus)) {
    const campus = state.schedule.campus;
    const { items: appointments } = await api(`/doctor/schedules/${state.schedule.id}/appointments?campus_id=${campus}`);
    const patientRows = appointments.map((item) => [escape(item.patient_name || '未知患者'), shortId(item.appointment_id), formatDate(item.created_at), badge(item.status),
      item.status === 'booked' || item.status === 'visiting' ? button(item.status === 'booked' ? '开始接诊' : '完成接诊', () => mutate(`/doctor/appointments/${item.appointment_id}?campus_id=${campus}`, 'PATCH', { status: item.status === 'booked' ? 'visiting' : 'completed' }, '接诊状态已更新。')) : '—']);
    patients = panel(`${campusName(campus)} · 预约患者名单`, table(['患者姓名', '挂号单号', '预约时间', '挂号状态', '操作'], patientRows), button('关闭名单', async () => { state.schedule = null; await render(); }, 'secondary'));
  }
  return headline('我的排班', '查看本人各院区的出诊安排与患者预约。', button('刷新', render, 'secondary')) + panel('出诊排班', table(['出诊院区', '开诊时间', '结束时间', '放号状态', '已预约 / 总号源', '操作'], rows)) + patients;
}

async function departmentsPage() {
  const { items } = await api(`/campuses/${session.user.campus_id}/departments`);
  const edit = (item) => openDialog(item ? '修改科室' : '新增科室', field('name', '科室名称', 'text', item?.name || '', [], 'maxlength="80"'), (data) => mutate(item ? `/admin/departments/${item.department_id}` : '/admin/departments', item ? 'PATCH' : 'POST', data, '科室已保存。'));
  return headline('科室管理', `${campusName(session.user.campus_id)} · 维护院区科室。`, button('新增科室', () => edit())) + panel('科室列表', table(['科室名称', '科室编号', '操作'], items.map((item) => [escape(item.name), shortId(item.department_id), button('编辑', () => edit(item), 'secondary')])));
}

async function doctorsPage() {
  const [{ items }, { items: departments }] = await Promise.all([api('/admin/doctors'), api(`/campuses/${session.user.campus_id}/departments`)]);
  const choices = departments.map((item) => [item.department_id, item.name]);
  const edit = (item) => openDialog(item ? '修改医生档案' : '新增医生档案', [
    item ? field('name', '医生姓名', 'text', item.name, [], 'maxlength="80"') : field('user_id', '医生账号编号', 'text', '', [], 'maxlength="32"'),
    field('department_id', '所属科室', 'select', item?.department_id, choices), field('title', '职称', 'text', item?.title || '', [], 'maxlength="50"')
  ].join('') + (!item ? '<p class="dialog-text">使用总管理员开通医生账号后返回的账号编号。</p>' : ''), (data) => mutate(item ? `/admin/doctors/${item.doctor_id}` : '/admin/doctors', item ? 'PATCH' : 'POST', data, '医生档案已保存。'));
  return headline('医生管理', `${campusName(session.user.campus_id)} · 新建和维护医生档案。`, button('新增医生', () => edit())) + panel('医生列表', table(['医生姓名', '科室', '职称', '出诊状态', '操作'], items.map((item) => [escape(item.name), escape(departments.find((department) => department.department_id === item.department_id)?.name), escape(item.title), item.active ? '<span class="badge">在院出诊</span>' : '<span class="badge closed">已调出</span>', item.active ? button('编辑', () => edit(item), 'secondary') : '—'])));
}

async function allDoctorsPage() {
  const [{ items }, ...departmentResults] = await Promise.all([api('/admin/all-doctors'), ...state.campuses.map((campus) => api(`/campuses/${campus.campus_id}/departments`))]);
  const departments = state.campuses.flatMap((campus, index) => departmentResults[index].items.map((department) => ({ ...department, campus: campus.campus_id })));
  function editProfile(item, profile) {
    openDialog('统一维护医生档案', field('name', '医生姓名', 'text', profile.name, [], 'maxlength="80"') + field('title', '职称', 'text', profile.title, [], 'maxlength="50"'), (data) => mutate(`/admin/all-doctors/${item.user_id}/profile`, 'PATCH', data, '医生档案已同步至全部相关院区。'));
  }
  function assign(item, move = false) {
    const active = item.assignments.filter((assignment) => assignment.active);
    const destinations = departments.filter((department) => move || !active.some((assignment) => assignment.campus_id === department.campus));
    const fields = (move ? field('source_campus_id', '调出院区', 'select', '', active.map((assignment) => [assignment.campus_id, campusName(assignment.campus_id)])) : '') +
      field('target', move ? '调入院区及科室' : '新增出诊院区及科室', 'select', '', destinations.map((department) => [`${department.campus}:${department.department_id}`, `${campusName(department.campus)} / ${department.name}`]));
    openDialog(move ? '办理医生调动' : '增加跨院区出诊', fields + (move ? '<p class="dialog-text">调动前须处理完原院区未完成的挂号。历史记录将保留。</p>' : ''), (data) => {
      const [campus, department] = data.target.split(':');
      const payload = { campus_id: Number(campus), department_id: department };
      if (move) payload.source_campus_id = Number(data.source_campus_id);
      return mutate(`/admin/all-doctors/${item.user_id}/assignments`, 'POST', payload, move ? '医生调动已完成。' : '已增加跨院区出诊。');
    });
  }
  const rows = items.map((item) => {
    const active = item.assignments.filter((assignment) => assignment.active);
    const profile = active.find((assignment) => assignment.campus_id === item.campus_id) || active[0] || item.assignments[0];
    const assignments = item.assignments.map((assignment) => {
      const department = departments.find((entry) => entry.campus === assignment.campus_id && entry.department_id === assignment.department_id);
      return `<div>${escape(campusName(assignment.campus_id))} · ${escape(department?.name || '未分科室')} ${assignment.active ? '' : '<small class="muted">（已调出）</small>'}</div>`;
    }).join('') || '<span class="muted">待建立档案</span>';
    return [`<strong>${escape(profile?.name || item.display_name)}</strong><small class="utility">${escape(item.username)}</small>`, escape(profile?.title || '—'), escape(campusName(item.campus_id)), assignments,
      profile && active.length ? `<div class="actions">${button('修改职称和姓名', () => editProfile(item, profile), 'secondary')}${button('增加出诊院区', () => assign(item), '', active.length >= state.campuses.length)}${button('办理调动', () => assign(item, true), 'secondary')}</div>` : '—'];
  });
  return headline('全院医生管理', '查看各院区医生档案，并统一维护职称、跨院区出诊及调动。', button('刷新', render, 'secondary')) + panel('全院医生名录', table(['医生 / 账号', '职称', '主执业院区', '出诊院区及科室', '操作'], rows));
}

async function adminSchedulesPage() {
  const [{ items }, { items: doctors }] = await Promise.all([api('/admin/schedules'), api('/admin/doctors')]);
  const choices = doctors.filter((item) => item.active).map((item) => [item.doctor_id, item.name]);
  const edit = (item) => {
    const dateFields = !item || item.state === 'draft';
    const fields = [
      !item ? field('doctor_id', '出诊医生', 'select', '', choices) : '',
      dateFields ? field('starts_at', '开诊时间（北京时间）', 'datetime-local', localDate(item?.starts_at)) + field('ends_at', '结束时间（北京时间）', 'datetime-local', localDate(item?.ends_at)) : '',
      field('capacity', '总号源', 'number', item?.capacity ?? 20, [], 'min="1" max="1000" step="1"')
    ].join('');
    openDialog(item ? '调整排班' : '新建排班', fields, (data) => {
      data.capacity = Number(data.capacity);
      if (dateFields) { data.starts_at += ':00+08:00'; data.ends_at += ':00+08:00'; }
      return mutate(item ? `/admin/schedules/${item.schedule_id}` : '/admin/schedules', item ? 'PATCH' : 'POST', data, '排班已保存。');
    });
  };
  const rows = items.map((item) => [escape(doctors.find((doctor) => doctor.doctor_id === item.doctor_id)?.name || item.doctor_id), formatDate(item.starts_at), formatDate(item.ends_at), `${escape(item.remaining)} / ${escape(item.capacity)}`, badge(item.state), `<div class="actions">${item.state !== 'closed' && new Date(item.starts_at) > new Date() ? button('调整', () => edit(item), 'secondary') : ''}${item.state === 'draft' && new Date(item.starts_at) > new Date() ? button('发布', () => mutate(`/admin/schedules/${item.schedule_id}`, 'PATCH', { state: 'open' }, '已发布号源。')) : ''}${item.state === 'open' ? button('停号', () => confirmAction('停止放号', '停止后该排班将不再接受新预约。', () => mutate(`/admin/schedules/${item.schedule_id}`, 'PATCH', { state: 'closed' }, '已停止放号。')), 'danger') : ''}</div>`]);
  return headline('排班与号源', `${campusName(session.user.campus_id)} · 创建、发布与维护门诊排班。`, button('新建排班', () => edit(), '', !choices.length)) + panel('排班列表', table(['医生', '开诊时间', '结束时间', '剩余 / 总号源', '状态', '操作'], rows));
}

async function statisticsPage() {
  const period = state.statisticsPeriod;
  const result = await api(`/admin/statistics?period=${period}`);
  const { items } = result;
  const statusKeys = ['booked', 'visiting', 'completed', 'cancelled'];
  const counts = (records) => statusKeys.map((key) => records.filter((item) => item.status === key).reduce((sum, item) => sum + Number(item.total), 0));
  const totals = counts(items);
  const sum = (values) => values.reduce((total, value) => total + value, 0);
  const periodNames = { today: '今日', last7: '近7天', all: '全部' };
  const range = result.date_from ? `${result.date_from} 至 ${result.date_to}` : '全部历史记录';
  const cards = [['挂号总量', sum(totals)], ['待接诊', totals[0]], ['已完成', totals[2]], ['已退号', totals[3]]];
  const filters = `<div class="actions">${Object.entries(periodNames).map(([key, label]) => button(label, async () => { state.statisticsPeriod = key; await render(); }, period === key ? '' : 'secondary')).join('')}</div>`;
  const campusRows = state.campuses.map((campus) => {
    const values = counts(items.filter((item) => item.campus_id === campus.campus_id));
    return [`<strong>${escape(campus.name)}</strong>`, `<strong>${sum(values)}</strong>`, ...values.map(escape)];
  });
  const totalRow = ['<strong>全院合计</strong>', `<strong>${sum(totals)}</strong>`, ...totals.map((value) => `<strong>${value}</strong>`)];
  return headline('院区挂号统计', `按挂号创建日期统计（北京时间） · ${range}，包含退号记录。`, filters) +
    `<div class="stat-grid">${cards.map(([label, count]) => `<div class="stat"><span class="muted">${escape(label)}</span><strong>${escape(count)}</strong></div>`).join('')}</div>` +
    panel(`${periodNames[period]}各院区挂号汇总`, table(['院区', '挂号总量', '待接诊', '接诊中', '已完成', '已退号'], [...campusRows, totalRow]), button('刷新', render, 'secondary'));
}

function accountsPage() {
  const openAccount = () => openDialog('开通后台账号', [field('username', '登录账号', 'text', '', [], 'maxlength="40"'), field('display_name', '姓名', 'text', '', [], 'maxlength="80"'), field('password', '密码（至少 8 位）', 'password', '', [], 'minlength="8" maxlength="128"'), field('role', '账号角色', 'select', 'doctor', [['doctor', '医生'], ['campus_admin', '院区管理员']]), field('campus_id', '所属院区', 'select', '', state.campuses.map((item) => [item.campus_id, item.name]))].join(''), async (data) => {
    data.campus_id = Number(data.campus_id);
    const result = await api('/admin/accounts', 'POST', data);
    closeDialog();
    await render();
    notify(`账号已开通，账号编号：${result.user_id}`);
  }, '开通账号');
  return headline('开通后台账号', '为医生与院区管理员分配账号和所属院区。', button('开通账号', openAccount)) + panel('角色权限', table(['角色', '权限范围'], [['医生', '本人排班、患者预约名单与接诊状态'], ['院区管理员', '所属院区的科室、医生、排班、号源及挂号记录']]));
}

const pages = { home: homePage, 'staff-login': staffLoginPage, booking: bookingPage, history: () => ordersPage(), doctor: doctorPage, 'admin-schedules': adminSchedulesPage, departments: departmentsPage, doctors: doctorsPage, 'admin-orders': () => ordersPage(true), statistics: statisticsPage, 'all-doctors': allDoctorsPage, accounts: accountsPage };

async function render() {
  const generation = ++state.generation;
  actions = new Map();
  renderNavigation();
  view.innerHTML = '<div class="panel loading">正在加载…</div>';
  try {
    const html = await pages[state.page]();
    if (generation === state.generation) view.innerHTML = html;
  } catch (error) {
    if (generation === state.generation) {
      view.innerHTML = `<div class="panel empty"><strong>加载失败</strong>${escape(error.message)}<div style="margin-top:16px">${button('重试', render, 'secondary')}</div></div>`;
    }
  }
}

document.addEventListener('click', async (event) => {
  const target = event.target.closest('button');
  if (!target || target.disabled) return;
  if (target.dataset.page) { clearNotice(); state.page = target.dataset.page; state.schedule = null; await render(); return; }
  if (target.dataset.campus) { clearNotice(); state.campus = Number(target.dataset.campus); state.department = ''; await render(); return; }
  const handler = actions.get(target.dataset.action);
  if (!handler) return;
  clearNotice();
  target.disabled = true;
  try { await handler(); } catch (error) { notify(error.message, true); }
  finally { target.disabled = false; }
});

view.addEventListener('submit', async (event) => {
  if (event.target.id !== 'booking-filter') return;
  event.preventDefault();
  const data = new FormData(event.target);
  state.department = data.get('department_id');
  state.date = data.get('date');
  await render();
});

async function initialize() {
  if (currentPortal && session && !currentPortal.roles.includes(userRole())) setSession(null);
  try {
    const { items } = await api('/campuses');
    state.campuses = items;
    $('#connection').textContent = `${items.length} 个院区已接入`;
    $('.connection-dot').classList.add('online');
  } catch (error) { $('#connection').textContent = '数据库连接异常'; notify(error.message, true); }
  await render();
}

initialize();
