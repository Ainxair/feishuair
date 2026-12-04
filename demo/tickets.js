const TicketStore = (() => {
  const names = { employee: '林晓', 'ops-a': '陈宇', 'ops-b': '周宁' };
  const statuses = { pending: '待认领', active: '处理中', done: '已完成' };
  const now = () => new Date().toISOString();
  const isOperator = (actor) => actor === 'ops-a' || actor === 'ops-b';

  function submit(tickets, { eventId, actor, location, description }) {
    if (actor !== 'employee' || !eventId) throw new Error('无法提交报修。');
    const existing = tickets.find((ticket) => ticket.eventId === eventId);
    if (existing) return existing;
    if (!location.trim() || !description.trim()) throw new Error('请填写地点和故障描述。');
    const ticket = {
      id: 'BX-' + String(tickets.length + 1).padStart(4, '0'),
      eventId, reporter: actor, location: location.trim(), description: description.trim(),
      status: 'pending', createdAt: now()
    };
    tickets.unshift(ticket);
    return ticket;
  }

  function claim(ticket, actor) {
    if (!isOperator(actor)) throw new Error('只有运维人员可以认领。');
    if (ticket.status !== 'pending') throw new Error('该工单已被认领。');
    Object.assign(ticket, { status: 'active', assignee: actor, claimedAt: now() });
  }

  function complete(ticket, actor, result) {
    if (!isOperator(actor) || ticket.status !== 'active' || ticket.assignee !== actor) {
      throw new Error('只有当前处理人可以完成这张工单。');
    }
    if (!result.trim()) throw new Error('请填写处理结果。');
    Object.assign(ticket, { status: 'done', result: result.trim(), completedAt: now() });
  }

  function seed() {
    const tickets = [];
    const examples = [
      ['一楼前台', '访客登记机无法打印凭条', '2026-12-04T01:10:00Z'],
      ['二楼办公区', '办公区无线网络频繁断开', '2026-12-04T01:40:00Z'],
      ['三楼会议室', '投影仪连接电脑后显示无信号', '2026-12-04T02:15:00Z']
    ];
    examples.forEach(([location, description, createdAt], index) => {
      const ticket = submit(tickets, { eventId: 'sample-' + index, actor: 'employee', location, description });
      ticket.createdAt = createdAt;
      if (index < 2) {
        claim(ticket, 'ops-a');
        ticket.claimedAt = '2026-12-04T01:50:00Z';
      }
      if (index === 0) {
        complete(ticket, 'ops-a', '已重新安装打印驱动，测试打印正常。');
        ticket.completedAt = '2026-12-04T02:05:00Z';
      }
    });
    return tickets;
  }

  return { names, statuses, isOperator, submit, claim, complete, seed };
})();

if (typeof module !== 'undefined') module.exports = TicketStore;
