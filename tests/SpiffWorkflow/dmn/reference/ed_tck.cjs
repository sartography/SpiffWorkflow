// Copyright (C) 2026 Sartography
// SPDX-License-Identifier: LGPL-3.0-or-later

// Run the installed Ed decision-test worker in Chromium, one original TCK case at a time.
const { chromium } = require('playwright');
const { createHash } = require('node:crypto');
const { createServer } = require('node:http');
const fs = require('node:fs');
const path = require('node:path');

async function measure() {
  const [input, output, dist] = process.argv.slice(2);
  if (!dist) throw new Error('Usage: node ed_tck.cjs ed-inputs.jsonl results.jsonl ed-dist');
  const root = path.resolve(dist);
  const workers = fs.readdirSync(path.join(root, 'assets')).filter(n => /^spiff-[\w-]+\.js$/.test(n));
  if (workers.length !== 1) throw new Error('Expected one built Ed workflow worker');
  const worker = '/assets/' + workers[0];
  const digest = createHash('sha256').update(fs.readFileSync(path.join(root, worker))).digest('hex');
  console.log('Ed worker SHA-256', digest);
  const suites = fs.readFileSync(input, 'utf8').trim().split('\n').map(line => JSON.parse(line));
  const settings = {}, index = {};
  for (const [i, suite] of suites.entries()) {
    if (!suite.imports) continue;
    suite.project = 'tck-' + i;
    const url = '/tck-settings-' + i + '.json';
    index[suite.project] = url;
    settings[url] = suite.decisions.map((id, n) => ({
      process: 'TCK', task: 'Decision' + n, decision: suite.namespace + '#' + id,
      output_path: ['result'], xml: suite.files[suite.name],
      sha256: suite.catalog[suite.namespace].approvedSha256, catalog: suite.catalog,
    }));
  }
  const server = createServer((req, res) => {
    const request = new URL(req.url, 'http://localhost').pathname;
    if (request === '/tck-harness') {
      res.writeHead(200, {'Content-Type': 'text/html'}).end('<!DOCTYPE html><title>DMN TCK</title>');
    } else if (request === '/dmn-approvals.json' || Object.hasOwn(settings, request)) {
      res.writeHead(200, {'Content-Type': 'application/json'}).end(JSON.stringify(settings[request] ?? index));
    } else {
      const f = path.resolve(root, '.' + request);
      if (!f.startsWith(root + path.sep) || !fs.existsSync(f) || !fs.statSync(f).isFile()) {
        res.writeHead(404).end();
        return;
      }
      const types = {'.js': 'text/javascript', '.mjs': 'text/javascript', '.json': 'application/json', '.wasm': 'application/wasm'};
      res.writeHead(200, {'Content-Type': types[path.extname(f)] ?? 'application/octet-stream'});
      fs.createReadStream(f).pipe(res);
    }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  let browser;
  const fd = fs.openSync(output, 'w');
  try {
    browser = await chromium.launch({executablePath: process.env.CHROME_BIN || undefined});
    const page = await browser.newPage();
    await page.goto('http://127.0.0.1:' + server.address().port + '/tck-harness');
    await page.evaluate(async url => {
      const worker = new Worker(url, {type: 'module'});
      let serial = 0;
      const pending = new Map();
      await new Promise((resolve, reject) => {
        const start = setTimeout(() => reject(new Error('Ed worker did not start')), 120000);
        worker.onerror = e => { clearTimeout(start); reject(new Error(e.message)); };
        worker.onmessage = ({data}) => {
          if (data.type === 'didLoad') { clearTimeout(start); resolve(); }
          if (data.type === 'didRunDecisionTest') pending.get(data.id)?.(data);
        };
      });
      window.decision = (suite, action, payload) => new Promise((resolve, reject) => {
        const id = String(++serial);
        const timer = setTimeout(() => { pending.delete(id); reject(new Error('Ed worker timed out')); }, 30000);
        pending.set(id, data => { clearTimeout(timer); pending.delete(id); resolve(data); });
        worker.postMessage({type: 'decisionTest', id, xml: suite.files[suite.name],
          fileName: suite.name, pId: suite.project ?? null, action, payload});
      });
    }, worker);
    for (const suite of suites) {
      const rows = await page.evaluate(async group => {
        const rows = [], errors = /unsupported|not supported|outside the supported|not implemented|must not request an external resource|Ed imports TCK decision cases|outside Ed's decision-case format/i;
        const rejected = message => [errors.test(message) ? 'unsupported' : 'failed', String(message)];
        const states = ['failed', 'unsupported', 'unrun', 'passed'];
        const opened = await window.decision(group, 'decisions', {});
        for (const item of group.cases) {
          const row = {path: group.path, id: item.id,
            read: opened.err ? rejected(opened.err) : ['passed', '']};
          const imported = await window.decision(group, 'import', {tck: item.tck});
          if (imported.err) {
            row.caseImport = rejected(imported.err);
            row.execution = ['unrun', 'Case import: ' + imported.err];
          } else {
            const cases = imported.response.cases;
            const expectedCount = new DOMParser().parseFromString(item.tck, 'text/xml')
              .getElementsByTagNameNS('http://www.omg.org/spec/DMN/20160719/testcase', 'resultNode').length;
            if (cases.length !== expectedCount || !cases.length || cases.some(c => c.id !== item.id))
              throw new Error('Imported cases do not match the source XML');
            row.caseImport = ['passed', ''];
            const scores = [];
            for (const c of cases) {
              const reply = await window.decision(group, 'run', {case: c, files: group.files});
              const evidence = reply.response;
              if (reply.err) scores.push(rejected(reply.err));
              else if (evidence.error && errors.test(evidence.error)) scores.push(rejected(evidence.error));
              else if (evidence.error && c.expectError && !/missing (?:input|parameter)|outside its allowed values|expected (?:a |an )?(?:number|string|boolean|list|date)|type mismatch|division by zero|multiple rules|same output/i.test(evidence.error))
                scores.push(['unrun', 'Expected error; worker did not establish its cause: ' + evidence.error]);
              else if (evidence.passed === true) scores.push(['passed', '']);
              else scores.push(['failed', evidence.error ?? ('Expected ' + JSON.stringify(c.expected) + ', received ' + JSON.stringify(evidence.actual))]);
            }
            row.execution = scores.sort((a, b) => states.indexOf(a[0]) - states.indexOf(b[0]))[0];
          }
          rows.push(row);
        }
        return rows;
      }, suite);
      for (const row of rows) fs.writeSync(fd, JSON.stringify(row) + '\n');
    }
    console.log('Completed', suites.length, 'TCK suites');
  } finally {
    fs.closeSync(fd);
    if (browser) await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
}

measure().catch(error => { console.error(error); process.exitCode = 1; });
