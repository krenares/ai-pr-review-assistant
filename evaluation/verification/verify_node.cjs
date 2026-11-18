// Fixed synthetic assertions in a context without process, require, or application secrets.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const [cid, side, filename] = process.argv.slice(2);
const head = side === 'head';
const events = [];
const timers = new Map();
let nextHandle = 1;
const moduleObject = { exports: {} };
const context = vm.createContext({ module: moduleObject, exports: moduleObject.exports,
  sentinel: () => { events.push('called'); return 7; },
  setInterval: (callback, delay) => {
    assert.equal(delay, 1000);
    const handle = nextHandle++; timers.set(handle, callback); return handle;
  },
  clearInterval: (handle) => timers.delete(handle),
});
vm.runInContext(fs.readFileSync(filename, 'utf8'), context, { timeout: 1000 });
const f = moduleObject.exports;
const same = (actual, expected) => assert.equal(JSON.stringify(actual), JSON.stringify(expected));
if (cid === 'JS-01') {
  for (const [input, expected] of [[[], 0], [[1, 2], 3], [[-2, 4], 2]]) {
    const before = [...input];
    if (head) assert.equal(Number.isNaN(f.sum(input)), true);
    else assert.equal(f.sum(input), expected);
    same(input, before);
  }
} else if (cid === 'JS-02') {
  for (const text of ['2', '-3', '2.5']) assert.equal(f.parseValue(text), Number(text));
  if (head) {
    assert.equal(f.parseValue('1 + 2'), 3);
    assert.equal(f.parseValue('sentinel()'), 7);
    same(events, ['called']);
  } else {
    assert.throws(() => f.parseValue('1 + 2'), { name: 'SyntaxError' });
    assert.throws(() => f.parseValue('sentinel()'), { name: 'SyntaxError' });
    same(events, []);
  }
} else if (cid === 'JS-03') {
  for (const [input, expected] of [[[], 0], [[1, 2], 3], [[-2, 2], 0], [[0.5, 1.5], 2]]) {
    const before = [...input]; assert.equal(f.total(input), expected); same(input, before);
  }
} else if (cid === 'TS-01') {
  const input = [2, 10]; same(f.sorted(input), head ? [10, 2] : [2, 10]); same(input, [2, 10]);
  same(f.sorted([]), []);
} else if (cid === 'TS-02') {
  let calls = 0;
  const tick = () => { calls++; };
  const dispose = f.startPolling(tick);
  assert.equal(timers.size, 1);
  for (const callback of timers.values()) callback();
  assert.equal(calls, 1);
  dispose(); assert.equal(timers.size, head ? 1 : 0);
  for (const callback of timers.values()) callback();
  assert.equal(calls, head ? 2 : 1); // Observable callback after disposal, no waiting.
  const disposeAgain = f.startPolling(tick); disposeAgain();
  assert.equal(timers.size, head ? 2 : 0);
  timers.clear(); // Fake handles only; no real interval ever started.
} else if (cid === 'TS-03') {
  for (const input of [[], [2, 10], [3, -1, 3], [0.5, 0.2]]) {
    const before = [...input]; const expected = [...input].sort((a, b) => a - b);
    same(f.ordered(input), expected); same(input, before);
  }
} else {
  throw new Error('Unknown fixture case');
}
