// Opens a profile, looks at a page with Puppeteer and closes the profile again.
//
//     npm install puppeteer-core
//     node examples/puppeteer_example.js "Name of a profile" [https://example.com]
//
// GhostCore has to run.  The token: the variable GHOSTCORE_TOKEN, or the file ghostcore.token in the GhostCore folder.
// Only automate websites you are allowed to use this way.
const fs = require('fs');
const path = require('path');
const puppeteer = require('puppeteer-core');

const ADDRESS = process.env.GHOSTCORE_URL || 'http://127.0.0.1:3000';
const TOKEN = process.env.GHOSTCORE_TOKEN || fs.readFileSync(path.join(__dirname, '..', 'ghostcore.token'), 'utf8').trim();

async function ghostcore(call, body) {
  const answer = await fetch(ADDRESS + call, { method: body ? 'POST' : 'GET', headers: { 'X-GhostCore-Token': TOKEN, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) });
  const said = await answer.json();
  if (!answer.ok) throw new Error(said.error);
  return said;
}

async function openProfile(who) {
  const profile = (await ghostcore('/api/profiles')).profiles.find(p => p.id === who || p.name === who);
  if (!profile) throw new Error(`There is no profile "${who}".`);
  const { wsEndpoint, hint } = await ghostcore('/api/profiles/launch', { id: profile.id, automation: true });
  if (hint) throw new Error(hint);
  for (;;) {                                                      // it starts in the background
    const now = await ghostcore('/api/profiles/active');
    if (now.errors[profile.id]) throw new Error(now.errors[profile.id].text);
    if (now.activePids[profile.id] && !now.launching.includes(profile.id)) return { id: profile.id, address: wsEndpoint };
    await new Promise(r => setTimeout(r, 300));
  }
}

async function main(who, url) {
  const profile = await openProfile(who);
  try {
    const browser = await puppeteer.connect({ browserURL: profile.address, defaultViewport: null });      // null: the page keeps the size of the window
    const page = await browser.newPage();                         // in the profile itself, with its cookies
    await page.goto(url);
    console.log(await page.title());
    await page.close();
    await browser.disconnect();
  } finally {
    await ghostcore('/api/profiles/stop', { id: profile.id });    // closed like with a click on the X: cookies and logins are kept
  }
}

if (process.argv.length < 3) {
  console.error('node examples/puppeteer_example.js "Name of a profile" [address]');
  process.exit(1);
}
main(process.argv[2], process.argv[3] || 'https://example.com').catch(e => { console.error(e.message); process.exit(1); });
