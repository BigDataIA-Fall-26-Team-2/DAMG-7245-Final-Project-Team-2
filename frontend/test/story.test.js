import assert from 'node:assert/strict';
import test from 'node:test';
import { formatValue } from '../src/evidence.js';
import { chapters, direction, evidenceRun, example } from '../src/story-data.js';

test('the story has six distinct steps, each with copy and a play time', () => {
  assert.equal(chapters.length, 6);
  assert.equal(new Set(chapters.map((chapter) => chapter.id)).size, 6);
  for (const chapter of chapters) {
    assert.ok(chapter.kicker && chapter.title && chapter.caption, chapter.id);
    assert.ok(chapter.duration >= 3000, chapter.id);
  }
});

test('CarMax 2019-1, June to July 2022: count and share rise while the late balance falls', () => {
  const [count, balance, share] = example.measures;
  assert.equal(count.after - count.before, 4);
  assert.deepEqual(example.measures.map(direction), ['up', 'down', 'up']);
  const drop = formatValue(balance.before - balance.after, 'USD');
  assert.equal(drop, '$415,179.38');
  assert.equal(formatValue(share.before, 'percent'), '5.7598%');
  assert.equal(formatValue(share.after, 'percent'), '5.9794%');
  assert.ok(example.revised.includes(drop));
});

test('the late share in the story is the late balance over the pool balance, as the evidence panel shows', () => {
  const balance = example.measures.find((measure) => measure.id === 'balance');
  const share = example.measures.find((measure) => measure.id === 'share');
  assert.equal(formatValue(100 * balance.after / example.poolBalance.value, 'percent'), formatValue(share.after, 'percent'));
});

test('every story figure names its servicer report line, and both links go to SEC EDGAR', () => {
  for (const measure of example.measures) assert.match(measure.line, /^\d+[a-z]?$/, measure.id);
  for (const url of [example.reportUrl, example.loanUrl]) assert.equal(new URL(url).hostname, 'www.sec.gov');
});

test('the filing snippet prints the same July figures as the story, on the lines the story names', () => {
  const byId = Object.fromEntries(example.measures.map((measure) => [measure.id, measure]));
  const [line74e, line74f] = example.filingLines;
  assert.equal(line74e.line, byId.balance.line);
  assert.equal(line74f.line, byId.share.line);
  assert.equal(line74e.cells[line74e.marked].replace('$ ', '$'), formatValue(byId.balance.after, 'USD'));
  assert.equal(line74e.cells[0], formatValue(byId.count.after, 'count'));
  assert.equal(line74f.cells[0].replace(' %', '%'), formatValue(byId.share.after, 'percent'));
});

test('the evidence tally cannot pass more months than were checked', () => {
  assert.ok(evidenceRun.passed > 0 && evidenceRun.passed <= evidenceRun.months);
});
