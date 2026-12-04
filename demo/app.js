const { names, statuses, isOperator, submit, claim, complete, seed } = TicketStore;
const storageKey = 'repair-workbench-demo-v1';
const byId = (id) => document.getElementById(id);
const actorPicker = byId('actor');
const filter = byId('filter');
const dialog = byId('dialog');
const report = byId('report');
let tickets = seed();
let selectedId = tickets[0].id;
let eventId;
let noticeTimer;

function readTickets() {
  try {
    const saved = localStorage.getItem(storageKey);
    if (saved) tickets = JSON.parse(saved);
  } catch {
    // The demo still works in memory when browser storage is restricted.
  }
}

function saveTickets() {
  try {
    localStorage.setItem(storageKey, JSON.stringify(tickets));
  } catch {
    // Keep the current session usable.
  }
}

function escape(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[char]);
}

const formatDate = new Intl.DateTimeFormat('zh-CN', {
  month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false
});
const time = (value) => formatDate.format(new Date(value));
const badge = (status) => '<span class="badge ' + status + '">' + statuses[status] + '</span>';

function notify(message) {
  const notice = byId('notice');
  clearTimeout(noticeTimer);
  notice.textContent = message;
  notice.hidden = false;
  noticeTimer = setTimeout(() => { notice.hidden = true; }, 4500);
}

function timeline(ticket) {
  const steps = [['提交报修', ticket.createdAt, ticket.reporter]];
  if (ticket.claimedAt) steps.push(['认领工单', ticket.claimedAt, ticket.assignee]);
  if (ticket.completedAt) steps.push(['完成工单', ticket.completedAt, ticket.assignee]);
  return steps.reverse().map(([label, date, person]) =>
    '<li><strong>' + label + '</strong><span>' + names[person] + ' · ' + time(date) + '</span></li>'
  ).join('');
}

function renderDetail(ticket, actor) {
  const detail = byId('detail');
  if (!ticket) {
    detail.innerHTML = '<header><h2>工单详情</h2></header><p class="empty">选择一张工单查看详情。</p>';
    return;
  }
  let action = '';
  if (ticket.status === 'pending' && isOperator(actor)) {
    action = '<div class="actions"><button class="primary" data-action="claim">认领工单</button></div>';
  }
  if (ticket.status === 'active' && ticket.assignee === actor) {
    action = '<form id="complete-form"><label>处理结果<textarea name="result" rows="3" maxlength="500" required placeholder="说明采取的措施和处理结果"></textarea></label><button class="primary">标记完成</button></form>';
  }
  const result = ticket.status === 'done'
    ? '<section class="result"><h3>' + (isOperator(actor) ? '处理结果' : '机器人通知 · 报修已完成') +
      '</h3><p>' + escape(ticket.result) + '</p></section>'
    : '';
  detail.innerHTML = `
    <header><h2>工单详情</h2>${badge(ticket.status)}</header>
    <div class="detail-body">
      <span class="ticket-id">${ticket.id}</span>
      <h3 class="location">${escape(ticket.location)}</h3>
      <p class="problem">${escape(ticket.description)}</p>
      <dl><div><dt>报修人</dt><dd>${names[ticket.reporter]}</dd></div>
      <div><dt>处理人</dt><dd>${names[ticket.assignee] || '待分配'}</dd></div></dl>
      ${action}${result}
      <section class="history"><h3>流转记录</h3><ol>${timeline(ticket)}</ol></section>
    </div>`;
}

function render() {
  const actor = actorPicker.value;
  const ops = isOperator(actor);
  const title = ops ? '运维工单' : '我的报修';
  byId('title').textContent = title;
  byId('breadcrumb').textContent = title;
  byId('description').textContent = ops ? '查看运维群收到的工单，认领并记录处理结果。' : '提交办公设备故障，查看处理进度和结果。';
  byId('new-ticket').hidden = ops;
  document.querySelectorAll('[data-view]').forEach((button) => {
    const current = button.dataset.view === (ops ? 'ops' : 'employee');
    button.classList.toggle('current', current);
    button.setAttribute('aria-pressed', String(current));
  });
  const visible = ops ? tickets : tickets.filter((ticket) => ticket.reporter === actor);
  byId('stats').innerHTML = Object.entries(statuses).map(([status, label]) =>
    '<div class="stat"><span class="stat-mark ' + status + '" aria-hidden="true">' +
      { pending: '◷', active: '↻', done: '✓' }[status] + '</span><div><span>' + label +
      '</span><strong>' + visible.filter((ticket) => ticket.status === status).length + '</strong></div></div>'
  ).join('');
  const filtered = visible.filter((ticket) => filter.value === 'all' || ticket.status === filter.value);
  const selected = filtered.find((ticket) => ticket.id === selectedId) || filtered[0];
  selectedId = selected?.id;
  byId('queue').innerHTML = filtered.map((ticket) => `
    <button class="ticket ${ticket === selected ? 'selected' : ''}" data-ticket="${ticket.id}" aria-pressed="${ticket === selected}">
      <span class="row"><span class="ticket-id">${ticket.id}</span>${badge(ticket.status)}</span>
      <strong>${escape(ticket.location)}</strong><span class="summary">${escape(ticket.description)}</span>
      <span class="meta">${time(ticket.createdAt)} · ${names[ticket.assignee] || '待分配'}</span>
    </button>`).join('') || '<p class="empty">此状态下暂无工单。</p>';
  renderDetail(selected, actor);
}

function operate(action, result) {
  readTickets();
  const ticket = tickets.find((item) => item.id === selectedId);
  try {
    if (!ticket) throw new Error('工单不存在。');
    action(ticket, actorPicker.value, result);
    saveTickets();
    filter.value = 'all';
    render();
    notify(action === claim ? '认领成功' : '工单已完成，报修人可查看结果。');
  } catch (error) {
    notify(error.message);
  }
}

document.querySelector('nav').addEventListener('click', (event) => {
  const view = event.target.closest('[data-view]')?.dataset.view;
  if (!view) return;
  actorPicker.value = view === 'employee' ? 'employee' : (isOperator(actorPicker.value) ? actorPicker.value : 'ops-a');
  actorPicker.dispatchEvent(new Event('change'));
});
actorPicker.addEventListener('change', () => {
  filter.value = 'all';
  render();
});
filter.addEventListener('change', render);
byId('queue').addEventListener('click', (event) => {
  const ticket = event.target.closest('[data-ticket]');
  if (!ticket) return;
  selectedId = ticket.dataset.ticket;
  render();
  byId('queue').querySelector('.selected').focus();
});
byId('new-ticket').addEventListener('click', () => {
  report.reset();
  byId('form-error').textContent = '';
  eventId = crypto.randomUUID();
  dialog.showModal();
});
dialog.querySelectorAll('.close').forEach((button) => button.addEventListener('click', () => dialog.close()));
report.addEventListener('submit', (event) => {
  event.preventDefault();
  readTickets();
  try {
    const fields = Object.fromEntries(new FormData(report));
    const ticket = submit(tickets, { ...fields, eventId, actor: actorPicker.value });
    saveTickets();
    selectedId = ticket.id;
    filter.value = 'all';
    dialog.close();
    render();
    notify('报修已提交 · ' + ticket.id);
  } catch (error) {
    byId('form-error').textContent = error.message;
  }
});
byId('detail').addEventListener('click', (event) => {
  if (event.target.closest('[data-action="claim"]')) operate(claim);
});
byId('detail').addEventListener('submit', (event) => {
  event.preventDefault();
  operate(complete, new FormData(event.target).get('result'));
});
window.addEventListener('storage', (event) => {
  if (event.key !== storageKey) return;
  readTickets();
  render();
});

readTickets();
render();
