// Capture the same public responses as the browser via the system curl client.
import {execFile} from 'node:child_process';
import {writeFile} from 'node:fs/promises';
import {promisify} from 'node:util';
import {fetchFeed} from './public/feed.mjs';

const run = promisify(execFile);
async function curl(url, {signal}) {
  const {stdout} = await run('curl', ['-q', '-fsS', '--max-time', '12', url], {signal});
  return new Response(stdout);
}

const feed = await fetchFeed(curl);
await writeFile(new URL('./public/snapshot.json', import.meta.url), JSON.stringify(feed) + '\n');
console.log('BTCUSDT snapshot UTC', new Date(feed.asOf).toISOString());
for (const key of ['bn','by']) {
  const {bars,recent,rates,price,dayChange} = feed[key];
  console.log(key, {price,dayChange,bars:bars.length,recent:recent.length,rates:rates.length});
}
