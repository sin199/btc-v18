// Capture the same public responses as the browser via the system curl client.
import {execFile} from 'node:child_process';
import {writeFile} from 'node:fs/promises';
import {promisify} from 'node:util';
import {fetchFeed} from './public/feed.mjs';

import {readLegacy} from './public/legacy.mjs';
import {validateLegacy} from './public/four.mjs';

const run = promisify(execFile);
async function curl(url, {signal}) {
  const {stdout} = await run('curl', ['-q', '-fsS', '--max-time', '12', url], {signal});
  return new Response(stdout);
}

const [feed, legacy] = await Promise.all([fetchFeed(curl), readLegacy(curl)]);
validateLegacy(legacy);
if (legacy.models.some(m => m.side == null)) throw Error('Missing decision');
await writeFile(new URL('./public/legacy-snapshot.json', import.meta.url), JSON.stringify(legacy) + '\n');
console.log('BTCUSDT legacy UTC', new Date(legacy.asOf).toISOString(), legacy.models.map(m=>m.side));
await writeFile(new URL('./public/snapshot.json', import.meta.url), JSON.stringify(feed) + '\n');
console.log('BTCUSDT snapshot UTC', new Date(feed.asOf).toISOString());
for (const key of ['bn','by']) {
  const {bars,recent,rates,price,dayChange} = feed[key];
  console.log(key, {price,dayChange,bars:bars.length,recent:recent.length,rates:rates.length});
}
