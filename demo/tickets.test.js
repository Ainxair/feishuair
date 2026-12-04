const assert = require('node:assert/strict');
const { test } = require('node:test');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { runInNewContext } = require('node:vm');
const html = readFileSync(join(__dirname, 'index.html'), 'utf8');
const [, storeCode] = html.match(/<script id="ticket-store">([\s\S]*?)<\/script>/);
const { submit, claim, complete, seed } = runInNewContext(storeCode + '\nTicketStore');

const form = {
  eventId: 'event-a', actor: 'employee', location: ' 三楼会议室 ',
  description: '投影仪无信号'
};

test('报修、认领和完成后保留工单记录', () => {
  const tickets = [];
  const ticket = submit(tickets, form);
  assert.equal(ticket.id, 'BX-0001');
  assert.equal(ticket.location, '三楼会议室');
  assert.equal(ticket.status, 'pending');
  claim(ticket, 'ops-a');
  assert.equal(ticket.status, 'active');
  assert.equal(ticket.assignee, 'ops-a');
  complete(ticket, 'ops-a', ' 已更换连接线 ');
  assert.equal(ticket.status, 'done');
  assert.equal(ticket.result, '已更换连接线');
  assert.equal(ticket.reporter, 'employee');
  for (const key of ['createdAt', 'claimedAt', 'completedAt']) {
    assert.ok(Number.isFinite(Date.parse(ticket[key])));
  }
});

test('同一事件重复投递只创建一张工单', () => {
  const tickets = seed();
  const first = submit(tickets, form);
  assert.equal(submit(tickets, form), first);
  assert.equal(tickets.length, 4);
});

test('同一工单只允许一次认领，且只有处理人可以完成', () => {
  const ticket = submit([], form);
  assert.throws(() => claim(ticket, 'employee'), /只有运维/);
  assert.throws(() => complete(ticket, 'ops-a', '已修复'), /只有当前处理人/);
  claim(ticket, 'ops-a');
  assert.throws(() => claim(ticket, 'ops-b'), /已被认领/);
  assert.throws(() => complete(ticket, 'ops-b', '已修复'), /只有当前处理人/);
  assert.throws(() => complete(ticket, 'ops-a', '   '), /请填写处理结果/);
  assert.equal(ticket.status, 'active');
  assert.equal(ticket.assignee, 'ops-a');
});

test('拒绝缺少必填字段的报修', () => {
  const tickets = [];
  assert.throws(() => submit(tickets, { ...form, location: '   ' }), /请填写/);
  assert.throws(() => submit(tickets, { ...form, description: '' }), /请填写/);
  assert.equal(tickets.length, 0);
});
