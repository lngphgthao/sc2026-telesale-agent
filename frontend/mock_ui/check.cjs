const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

// DOM tối thiểu để kiểm tra hành vi trạng thái, không thay thế kiểm thử trình duyệt.
const elements = new Map();
const listeners = {};
function element(selector) {
  if (!elements.has(selector)) elements.set(selector, {
    value: '', innerHTML: '', textContent: '', disabled: false, open: false,
    scrollTop: 0, scrollHeight: 100, dataset: {},
    classList: {toggle() {}}, querySelectorAll: () => [],
    addEventListener(type, handler) { (listeners[`${selector}:${type}`] ||= []).push(handler); },
    showModal() { this.open = true; }, close() { this.open = false; },
    setAttribute() {}, removeAttribute() {}, focus() {},
  });
  return elements.get(selector);
}
const sandbox = vm.createContext({
  document: {querySelector: element, querySelectorAll: () => [], addEventListener(type, handler) { (listeners[type] ||= []).push(handler); }},
  window: {addEventListener() {}}, setTimeout: () => 1, clearTimeout() {},
  FormData: class { constructor(form) { this.values = form.values; } get(key) { return this.values[key]; } },
});
vm.runInContext(fs.readFileSync(`${__dirname}/app.js`, 'utf8'), sandbox);
const run = (source) => vm.runInContext(source, sandbox);
function submit(id, values) {
  listeners.submit.forEach((handler) => handler({target: {id, values}, preventDefault() {}}));
}
function click(id, dataset = {}) {
  const button = {id, dataset, hasAttribute() { return false; }};
  listeners.click.forEach((handler) => handler({target: {closest(selector) { return selector === 'button' ? button : null; }}}));
}

assert.match(element('#conversation-name').innerHTML, /Minh Anh/);
assert.match(element('#brief-content').innerHTML, /25 m²/);
assert.equal(run("escapeHtml('<img onerror=alert(1)>')"), '&lt;img onerror=alert(1)&gt;');
assert.equal(run("mask('SĐT 0912345678; CCCD 012345678901; STK 1234 5678 9012')"), 'SĐT •••• 5678; CCCD •••• 8901; STK •••• 9012');

run("switchSession('NT-026'); showQuote()");
assert.match(element('#brief-content').innerHTML, /Chưa tải hồ sơ/);
assert.equal(element('#memory-list').innerHTML.includes('25 m²'), false);
assert.equal(run('current().memories.length'), 0);
assert.equal(element('#action-dialog').open, true);
submit('identity-form', {name:'Không khớp'});
assert.equal(run('current().verified'), false);
submit('identity-form', {name:'Lan'});
assert.equal(run('current().verified'), true);
assert.equal(element('#action-dialog').open, false);
assert.match(element('#conversation-name').innerHTML, /Lan/);

run("switchSession('NT-028'); showQuote(); showOrder()");
assert.match(element('#dialog-content').innerHTML, /2.490.000 ₫/);
assert.equal(run('current().orderCreated'), undefined);
click('confirm-order');
assert.equal(run('current().outcome'), 'chot_don');
assert.equal(run('current().messages.at(-1).source'), 'order.create');
submit('end-form', {outcome:'chot_don'});
assert.equal(element('#message-input').disabled, true);
assert.equal(run('current().memories[0].kind'), 'episodic');
const endedCount = run('current().messages.length');
run("sendCustomer('Không được gửi vào phiên đóng')");
assert.equal(run('current().messages.length'), endedCount);
click('new-return', {reconnect:'true'});
assert.equal(run('current().visits'), 3);
assert.equal(run('current().channel'), 'hotline');
assert.equal(element('#message-input').disabled, false);
assert.equal(run('current().memories[0].kind'), 'episodic');
run("memoryFilter = 'working'; renderMemory()");
assert.match(element('#memory-list').innerHTML, /Chưa có dấu nhớ/);
run("memoryFilter = 'all'");
run('deleteMemory()');
assert.equal(run("sessions.filter(s => s.customerId === 'demo-ma').every(s => s.deleted && s.memories.length === 0 && s.facts.length === 0)"), true);
run('renderCustomers()');
assert.equal((element('#view-customers').innerHTML.match(/<h3>Minh Anh<\/h3>/g) || []).length, 1);

run("switchSession('NT-027')");
submit('callback-form', {slot:'2026-10-16T14:00:00+07:00'});
assert.match(run('current().messages.at(-1).text'), /16\/10\/2026 · 14:00/);
assert.equal(run('current().outcome'), 'hen_goi_lai');
submit('handoff-form', {reason:'Lỗi hệ thống',brief:'SĐT 0912345678'});
assert.equal(run('current().status'), 'handoff');
assert.match(run('current().messages.at(-1).text'), /•••• 5678/);
assert.equal(element('#message-input').disabled, true);
assert.equal(element('#end-button').disabled, false);
run('renderEvaluation()');
assert.match(element('#view-evaluation').innerHTML, /Chưa đo/);
assert.equal(element('#view-evaluation').innerHTML.includes('99%'), false);
console.log('PASS: render, escaping, PII masking, shared identity, order confirmation, closed sessions, returning memory, deletion, callback, handoff and honest evaluation states.');
