// Only the ledger namespace is exposed. Backup records are independent so two
// pages never need to rewrite a shared array of other calls or withdrawals.
const prefix = 'v23-forward-v1/';
const reserve = prefix + '~reserve';
const backup = prefix + '~b/';
const logical = key => typeof key === 'string' && key.startsWith(prefix) &&
  key.length > prefix.length && key[prefix.length] !== '~';
const spareKey = key => backup + encodeURIComponent(key.slice(prefix.length));
const pageStores = new WeakMap();
const severity = {local:0, 'local-backup':1, session:2, memory:3};
const notes = {
  'local-backup':'已保存在本站备用位置。',
  session:'仅保留在当前标签页，关闭前请导出。',
  memory:'仅保留在当前页面，刷新前请导出。',
};

function readable(store) {
  return store && Number.isSafeInteger(store.length) && typeof store.key === 'function' &&
    typeof store.setItem === 'function' && store.getItem(reserve) !== undefined;
}

export function createStorage(localStorage, sessionStorage, onFault = () => {}) {
  // A failed read cannot be interpreted as absence of a previous issue.
  if (!readable(localStorage)) throw Error('无法读取本机原始账本');
  let session = null;
  try {
    if (sessionStorage !== localStorage && readable(sessionStorage)) session = sessionStorage;
  } catch { /* Session storage is optional. */ }
  if (!pageStores.has(localStorage)) pageStores.set(localStorage,new Map());
  const memory = pageStores.get(localStorage);
  const local = localStorage;
  const alerted = new Set();
  let cache, warning = 0;
  // Release only our own disposable padding, never an evidence record.
  if (typeof local.removeItem === 'function' && local.getItem(reserve) === null) {
    try { local.setItem(reserve,' '.repeat(4096)); } catch { /* No room for padding. */ }
  }

  function find(key) {
    const value = local.getItem(key);
    // Immutable primary records are the common read path.
    if (value !== null && !key.startsWith(prefix+'plan/')) return {value,location:'local'};
    // A plan may have a later state in a fallback layer. Keep updating that layer.
    if (memory.has(key)) return {value:memory.get(key),location:'memory'};
    const tab = session ? session.getItem(key) : null;
    if (tab !== null) return {value:tab,location:'session'};
    const spare = local.getItem(spareKey(key));
    if (spare !== null) return {value:spare,location:'local-backup'};
    return {value,location:'local'};
  }

  function notify(key,location) {
    if (location === 'local' || severity[location] < warning || alerted.has(location+key)) return;
    warning = severity[location];
    alerted.add(location+key);
    onFault('本机保存失败，'+notes[location]);
  }

  function write(store,key,value,previous) {
    if (!store) return false;
    const current = store.getItem(key);
    if (current === value) return true;
    if (current !== previous) throw Error('账本已有不同记录，拒绝覆盖');
    // Check the actual bytes even after an exception or a silent no-op.
    try { store.setItem(key,value); } catch { /* Verify below. */ }
    const saved = store.getItem(key);
    if (saved === value) return true;
    if (saved !== previous) throw Error('账本写入冲突，拒绝覆盖');
    return false;
  }

  function setItem(key,value) {
    if (!logical(key)) throw Error('账本键超出范围');
    value = String(value);
    const old = find(key);
    if (old.value === value) return;
    if (old.value !== null && !key.startsWith(prefix+'plan/')) {
      throw Error('已有原件，拒绝覆盖');
    }
    cache = null;
    if (old.location === 'local') {
      if (write(local,key,value,old.value)) return;
      if (local.getItem(reserve) !== null) {
        try { local.removeItem(reserve); } catch { /* Try again without deleting any evidence. */ }
      }
      if (write(local,key,value,old.value)) return;
    }
    if ((old.location === 'local' || old.location === 'local-backup') &&
        write(local,spareKey(key),value,old.location === 'local-backup' ? old.value : null)) {
      notify(key,'local-backup');
      return;
    }
    if (old.location !== 'memory' &&
        write(session,key,value,old.location === 'session' ? old.value : null)) {
      notify(key,'session');
      return;
    }
    memory.set(key,value);
    notify(key,'memory');
  }

  // The ledger enumerates length and key(i) in a loop. Cache just the key list,
  // not values. A released reserve can mask a cross-tab append in local.length.
  function keys() {
    const size = local.length, tabSize = session?.length ?? 0;
    const padded = local.getItem(reserve) !== null;
    if (cache && cache.size === size && cache.tabSize === tabSize &&
        cache.padded === padded && cache.pageSize === memory.size) return cache.keys;
    const merged = new Set();
    for (let i=0; i<size; i++) {
      const key = local.key(i);
      if (logical(key)) merged.add(key);
      else if (key?.startsWith(backup)) {
        let name;
        try { name = prefix + decodeURIComponent(key.slice(backup.length)); }
        catch { continue; }
        if (logical(name) && spareKey(name) === key) merged.add(name);
      }
    }
    for (let i=0; i<tabSize; i++) {
      const key = session.key(i);
      if (logical(key)) merged.add(key);
    }
    for (const key of memory.keys()) merged.add(key);
    cache = {size,tabSize,padded,pageSize:memory.size,keys:[...merged]};
    return cache.keys;
  }

  return {
    get length() { return keys().length; },
    key:i => (cache?.keys ?? keys())[i] ?? null,
    invalidate() { cache = null; },
    getItem:key => {
      if (!logical(key)) return null;
      const record = find(key);
      notify(key,record.location);
      return record.value;
    },
    setItem,
    status() {
      const degraded = [];
      for (const key of keys()) {
        const {location} = find(key);
        if (location !== 'local') degraded.push({key,location});
      }
      return {degraded, localAvailable:true, sessionAvailable:session !== null};
    },
  };
}
