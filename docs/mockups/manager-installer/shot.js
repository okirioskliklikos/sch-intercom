const { chromium } = require('playwright'); const fs = require('fs'); const path = require('path');
(async () => { const b = await chromium.launch(); const p = await b.newPage({viewport:{width:760,height:560}, deviceScaleFactor:2});
for (const f of fs.readdirSync(__dirname).filter(f => f.endsWith('.html'))) { await p.goto('file://' + path.join(__dirname, f)); await p.waitForTimeout(150); await p.screenshot({path: path.join(__dirname, f.replace('.html','.png'))}); }
await b.close(); })();
