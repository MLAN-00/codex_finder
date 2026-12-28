const $ = id => document.getElementById(id);

// --- Language. The texts come from locales/, and the server has already filled any gaps with English ---
const start = JSON.parse($('start').textContent), choices = start.saved;
const plural = new Intl.PluralRules(start.code);
const num = (n, places) => n.toLocaleString(start.code, places === undefined ? {} : {minimumFractionDigits: places, maximumFractionDigits: places});
/** A text by name. {n} also picks between singular and plural forms. */
function t(key, values = {}) {
  let text = start.text[key];
  if (typeof text === 'object') text = text[plural.select(values.n)] ?? text.other;
  return text.replace(/\{(\w+)\}/g, (_, k) => typeof values[k] === 'number' ? num(values[k]) : values[k]);
}
const ly = n => num(n, 1);
const lightYears = n => `${ly(n)} ${t('ly')}`;
/** An item or type as shown. Everywhere else uses the English name, because lookups depend on it. */
function shown(name) {
  if (start.names[name]) return start.names[name];
  const [species, colour] = name.split(' - ');
  if (colour) return `${species} - ${start.names[colour] ?? colour}`;
  const gap = name.indexOf(' '), pattern = start.names['* ' + name.slice(gap + 1)];   // such as Roseum Brain Tree
  return pattern ? pattern.replace('*', name.slice(0, gap)) : name;
}
const byText = (a, b) => a.localeCompare(b, start.code);

let ship = null;      // where the game says you are
let manual = null;    // a system you typed, if any
let view = 'items';
let data = {rows: [], stops: []};
let sort = {items: ['distance', 1], stops: ['count', -1], route: [null, 1], carriers: ['distance', 1]};
let route = null;     // the plotted route; it stays put as you travel until you plot again
let scanned = new Set();
let open = null;      // id of the expanded item
let loadId = 0, timer = null, lastShip = '';

// --- Choices to remember. The program keeps them in its data folder ---
const saved = (key, fallback) => choices[key] ?? fallback;
let unsent = {}, sendTimer = null;
function save(key, value) {
  if (value === null) delete choices[key]; else choices[key] = String(value);
  unsent[key] = value === null ? null : String(value);
  clearTimeout(sendTimer);
  sendTimer = setTimeout(sendChoices, 250);
}
async function sendChoices() {
  const batch = unsent;
  unsent = {};
  try { await post('/api/choices', batch); } catch { unsent = {...batch, ...unsent}; }  // goes with the next change
}

function el(tag, props = {}, ...kids) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...kids);
  return node;
}

async function api(path, options) {
  let res;
  try { res = await fetch(path, {...options, headers: {...options?.headers, 'X-Codex-Token': start.token}}); }
  catch { throw new Error(t('stopped')); }
  const body = await res.json().catch(() => ({error: t('went_wrong', {status: String(res.status)})}));
  if (!res.ok) throw new Error(body.error || t('error', {status: String(res.status)}));
  return body;
}

// Loading runs on its own, so it may only clear errors it raised itself
let errorFrom = null;
function showError(e, from = 'user') {
  if (!e && from === 'load' && errorFrom === 'user') return;
  errorFrom = e ? from : null;
  $('error').textContent = e ? e.message : '';
  $('error').hidden = !e;
}

// Earlier versions kept these in the browser, so bring them across once
if (!Object.keys(choices).length) {
  try { for (const [k, v] of Object.entries(localStorage)) if (/^(route.*|dest|percent|max-stops|region|radius)$/.test(k)) save(k, v); } catch {}
}

const place = () => manual || ship;
const region = () => $('region').value === 'here' ? (place()?.region || 0) : +$('region').value;
const DEFAULT_RADIUS = 1000, MIN_RADIUS = 50, MAX_RADIUS = 100000;
const radius = () => Math.min(Math.max(+$('radius').value || DEFAULT_RADIUS, 1), MAX_RADIUS);
const radiusText = () => `${num(radius())} ${t('ly')}`;
// The slider is logarithmic, so short distances are as easy to pick as long ones
const fromSlider = t => +(MIN_RADIUS * (MAX_RADIUS / MIN_RADIUS) ** (t / 100)).toPrecision(2);
const toSlider = r => 100 * Math.log(Math.max(r, MIN_RADIUS) / MIN_RADIUS) / Math.log(MAX_RADIUS / MIN_RADIUS);

function params(extra = {}) {
  const [x, y, z] = place().pos;
  return new URLSearchParams({x, y, z, region: region(), radius: radius(), category: $('category').value, ...extra});
}

async function load() {
  clearTimeout(timer);
  if (!place()?.pos) return;
  const id = ++loadId;
  loadCarriers();
  try {
    if (view === 'carriers') { showError(null, 'load'); $('progress').hidden = true; render(); return; }
    const category = $('category').value;
    if (view === 'route') {
      const d = await api('/api/overview?' + params());
      if (id !== loadId) return;
      Object.assign(data, d, {category});
      fillGenus();
      if (route) scanned = new Set((await api('/api/scanned?' + params({region: route.region_scope, category: ''}))).found);
      if (id === loadId) { showError(null, 'load'); $('progress').hidden = true; render(); loadOffers(); }
      return;
    }
    const d = await api(view === 'items' ? '/api/missing?' + params() : '/api/stops?' + params({genus: $('genus').value}));
    if (id !== loadId) return;           // a newer request has replaced this one
    showError(null, 'load');
    Object.assign(data, d, {category});
    fillGenus();
    showProgress(d.progress);
    render();
    if (d.progress.pending) timer = setTimeout(load, 2000);
  } catch (e) { if (id === loadId) showError(e, 'load'); }
}

function showProgress(p) {
  $('progress').hidden = !p.pending && !p.failed;
  $('bar').style.width = 100 * p.ready / (p.total || 1) + '%';
  $('progress-text').textContent = p.pending
    ? t(p.ready < p.total ? 'fetching' : 'updating', {ready: p.ready, n: p.total})
    : t('fetch_failed', {n: p.failed, error: p.error});
}

/** Rounded down, so it only says 100% once everything is scanned. */
const percentDone = (found, total) => (Math.floor(1000 * found / total) / 1000).toLocaleString(start.code, {style: 'percent', maximumFractionDigits: 1});
const categoryName = c => t('category_' + (c || 'every').toLowerCase());

function fillGenus() {
  const chosen = $('genus').value;
  const names = [...data.genera];
  if (chosen && !names.includes(chosen)) names.push(chosen);
  $('genus').replaceChildren(new Option(t('all'), ''), ...names.sort((a, b) => byText(shown(a), shown(b))).map(n => new Option(shown(n), n)));
  $('genus').value = chosen;
}

function toast(text, ms = 1500) {
  $('toast').textContent = text; $('toast').classList.add('on'); setTimeout(() => $('toast').classList.remove('on'), ms);
}
function copy(system) {
  navigator.clipboard.writeText(system).then(() => toast(t('copied', {system})), () => showError(new Error(t('copy_blocked'))));
}

const siteLink = (system, text, picture, cls, href) => el('a', {className: 'pill ' + cls, href, target: '_blank', rel: 'noopener',
  title: t('open_on', {system, site: text})}, icon(picture), text);
function systemLinks(p) {
  const link = (...rest) => siteLink(p.system, ...rest);
  return [
    copyButton(p.system),
    link('Canonn', 'leaf', 'canonn', 'https://canonn-science.github.io/canonn-signals/?system=' + encodeURIComponent(p.system)),
    link('Spansh', 'planet', 'spansh', 'https://spansh.co.uk/system/' + p.id64),
  ];
}

const ICONS = {
  search: '<circle cx="7" cy="7" r="4.500"/><path d="M10.500 10.500 14 14"/>',
  copy: '<rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10.5 5.5v-2A1 1 0 0 0 9.500 2.500h-6a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2"/>',
  leaf: '<path d="M13.500 2.500C6 2.500 3 6 3 9.500c0 2 1.500 3.500 3.500 3.500 4 0 7-4 7-10.500z"/><path d="M2.500 14 8.500 7.500"/>',
  planet: '<circle cx="8" cy="8" r="3.700"/><path d="M4.700 9.900C2.300 11.400 1.100 12.700 1.500 13.300c.6 1 4.100-.5 7.900-3s6.300-5.300 5.700-6.200c-.4-.6-2-.3-4.400.8"/>',
  geology: '<path d="M1.500 14 5.800 7h4.400l4.300 7z"/><path d="M6.700 4.700c-.8-1.200.8-1.800 0-3.200M9.500 4.700c-.8-1.200.8-1.800 0-3.200"/>',
  cloud: '<path d="M4.500 12.500a3 3 0 0 1-.3-6 4 4 0 0 1 7.700.8 2.600 2.600 0 0 1-.4 5.200z"/>',
  anomaly: '<path d="M8 1.500 9.600 6.400 14.500 8 9.600 9.600 8 14.500 6.400 9.600 1.500 8 6.400 6.400z"/>',
  guardian: '<path d="M5.700 14 6.500 4.200 8 1.500l1.500 2.700.8 9.800M3 14h10M8 6.500v4"/>',
  thargoid: '<path d="M8 1.500 13.600 4.750v6.500L8 14.500l-5.600-3.250v-6.500z"/><circle cx="8" cy="8" r="2"/><path d="M8 1.500V6M8 10v4.500M2.400 4.750l3.900 2.250M9.700 9l3.900 2.250M13.600 4.750 9.700 7M6.300 9l-3.900 2.250"/>',
  carrier: '<path d="M1.500 9.500h13l-2 3.500h-9zM4 9.500v-3h6v3M6 6.500V3h2v3.500"/>',
  tourist: '<rect x="1.500" y="4.500" width="13" height="9" rx="1.500"/><path d="M5.500 4.500 6.500 2.500h3l1 2"/><circle cx="8" cy="9" r="2.500"/>',
};
function icon(name) {
  const span = el('span', {className: 'icon'});
  span.innerHTML = `<svg viewBox="0 0 16 16" aria-hidden="true">${ICONS[name]}</svg>`;
  return span;
}
/** Stands for a category. Its name shows on hover, and is read out by screen readers. */
function categoryIcon(category) {
  const name = categoryName(category);
  return Object.assign(icon(category === 'Biology' ? 'leaf' : category.toLowerCase()), {className: 'icon category', title: name, role: 'img', ariaLabel: name});
}
const copyButton = system => el('button', {type: 'button', className: 'pill', title: t('copy_system', {system}), ariaLabel: t('copy_system', {system}), onclick: () => copy(system)}, icon('copy'), t('copy'));

// --- Bodies: looked up for the first rows only; the rest have a button ---
const AUTO_ROWS = 20;
const bodies = new Map();   // "id64|item" -> [{body, ls, g}], or null if the lookup failed
const asked = new Set();    // keys whose button has been pressed
let lookingUp = false, lookupTimer = null;
const bodyKey = (id64, item) => `${id64}|${item}`;

/** Draw a cell now, and again once its bodies are known. auto: look them up without being asked. */
function bodyCell(node, id64, system, items, draw, auto) {
  node.wants = {id64, system, items, auto};
  node.redraw = () => node.replaceChildren(...draw());
  node.redraw();
  return node;
}

/** Items in this cell that should be looked up but haven't been. */
const waiting = w => w.items.filter(i => { const k = bodyKey(w.id64, i); return !bodies.has(k) && (w.auto || asked.has(k)); });

/** Wait for typing and sorting to settle before contacting Canonn. */
function scheduleLookup() { clearTimeout(lookupTimer); lookupTimer = setTimeout(lookUpBodies, 600); }

async function lookUpBodies() {
  if (lookingUp) return;
  const batch = new Map();
  for (const {wants: w} of document.querySelectorAll('.bodies')) {
    const items = waiting(w);
    if (!items.length) continue;
    const entry = batch.get(w.id64) || {id64: w.id64, system: w.system, items: []};
    entry.items = [...new Set([...entry.items, ...items])];
    batch.set(w.id64, entry);
    if (batch.size === 4) break;
  }
  if (!batch.size) return;
  lookingUp = true;
  let found = {};
  try {
    found = await api('/api/bodies', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify([...batch.values()])});
  } catch {}
  for (const {id64, items} of batch.values()) for (const i of items) bodies.set(bodyKey(id64, i), found[id64]?.[i] ?? null);
  document.querySelectorAll('.bodies').forEach(n => { if (batch.has(n.wants.id64)) n.redraw(); });
  lookingUp = false;
  lookUpBodies();
}

/** What to show while bodies aren't known: a button, or a note that it's in hand. */
function bodyStatus(id64, items) {
  const keys = items.map(i => bodyKey(id64, i)), failed = keys.some(k => bodies.get(k) === null);
  const button = el('button', {type: 'button', className: 'pill find', onclick: e => {
    const cell = e.target.closest('.bodies');
    keys.forEach(k => { if (bodies.get(k) === null) bodies.delete(k); asked.add(k); });
    cell.redraw();
    lookUpBodies();
  }}, icon('search'), t(failed ? 'try_again' : items.length > 1 ? 'find_bodies' : 'find_body'));
  return failed ? [el('span', {className: 'quiet', textContent: t('body_failed') + ' '}), button] : [button];
}

function bodyTag(b) {
  const facts = [b.ls != null && `${num(Math.round(b.ls))} ${t('ls')}`, b.g != null && `${num(b.g, 2)} g`].filter(Boolean);
  if (!b.body) return el('span', {className: 'body', title: t('in_space_title'), textContent: t('in_space')});
  return el('span', {className: 'body', title: t('body_title')}, el('b', {textContent: b.body}), facts.length ? ' ' + facts.join(', ') : '');
}

const isQueued = (id64, items, auto) => auto || items.every(i => bodies.has(bodyKey(id64, i)) || asked.has(bodyKey(id64, i)));
const byArrival = (a, b) => (a.ls ?? Infinity) - (b.ls ?? Infinity);

/** One item: every body it's on, nearest to the arrival star first. */
function drawBodies(id64, item, auto) {
  const found = bodies.get(bodyKey(id64, item));
  if (!found) return found === undefined && isQueued(id64, [item], auto) ? [el('span', {className: 'quiet', textContent: t('looking_up')})] : bodyStatus(id64, [item]);
  if (!found.length) return [el('span', {className: 'quiet', textContent: t('not_recorded')})];
  return [...found].sort(byArrival).map(bodyTag);
}

/** Several items: grouped by body, using as few bodies as possible. */
function drawGroups(id64, items, nameTag, auto) {
  const list = names => names.flatMap((n, k) => [k ? ', ' : '', nameTag(n)]);
  const known = items.map(i => bodies.get(bodyKey(id64, i)));
  if (known.some(b => !b)) return [el('div', {}, ...list(items)), el('div', {className: 'find-row'},
    ...(!known.includes(null) && isQueued(id64, items, auto) ? [el('span', {className: 'quiet', textContent: t('looking_up_bodies')})] : bodyStatus(id64, items)))];
  const places = new Map();
  for (const i of items) for (const b of bodies.get(bodyKey(id64, i))) {
    if (!places.has(b.body)) places.set(b.body, {...b, items: []});
    places.get(b.body).items.push(i);
  }
  const left = new Set(items), rows = [];
  while (true) {
    const options = [...places.values()].map(p => ({...p, items: p.items.filter(i => left.has(i))})).filter(p => p.items.length);
    if (!options.length) break;
    const pick = options.sort((a, b) => b.items.length - a.items.length || byArrival(a, b))[0];
    pick.items.forEach(i => left.delete(i));
    rows.push(pick);
  }
  const out = rows.sort(byArrival).map(p => el('div', {className: 'group'}, bodyTag(p), el('span', {}, ...p.items.flatMap((i, k) => {
    const others = bodies.get(bodyKey(id64, i)).map(b => b.body).filter(b => b !== p.body);
    return [k ? ', ' : '', nameTag(i), others.length ? el('span', {className: 'quiet', textContent: ' ' + t('also_on', {bodies: others.join(', ')})}) : ''];
  }))));
  if (left.size) out.push(el('div', {className: 'group'}, el('span', {className: 'body quiet', textContent: t('body_not_recorded')}), el('span', {}, ...list([...left]))));
  return out;
}

const distanceCell = d => el('td', {className: 'num' + (d < 0.01 ? ' here' : ''), textContent: d < 0.01 ? t('here') : ly(d)});

const COLUMNS = {
  items: [['name', t('col_item')], ['system', t('col_nearest')], ['distance', t('col_distance'), 'num'], [null, t('col_body')], ['reward', t('col_value'), 'num'], [null, '']],
  stops: [['system', t('col_system')], ['distance', t('col_distance'), 'num'], ['count', t('col_count'), 'num'], [null, t('col_there')], [null, '']],
  carriers: [['title', t('carrier')], ['system', t('col_system')], ['distance', t('col_distance'), 'num'], ['arrival', t('col_arrival'), 'num'], ['landing', t('landing')], [null, t('services')], ['seen', t('col_seen')], [null, '']],
  route: [[null, t('col_done')], [null, t('col_stop')], [null, t('col_leg'), 'num'], [null, t('col_jumps'), 'num'], [null, t('col_scan')], [null, '']],
};

const toTop = () => { $('scroller').scrollTop = 0; };

function visible() {
  const words = $('search').value.toLowerCase().split(/\s+/).filter(Boolean);
  const genus = $('genus').value, category = $('category').value, max = radius();
  const hit = (text, w) => w.every(x => text.toLowerCase().includes(x));
  let rows = view === 'carriers' ? [...carriers.rows] : view === 'items'
    ? data.rows.filter(r => (!category || r.category === category) && (!genus || r.genus === genus) && r.distance <= max && hit(`${r.name} ${shown(r.name)} ${r.system}`, words))
    : data.stops.map(s => ({...s, count: s.items.length}))
        .filter(s => s.distance <= max && s.items.some(i => hit(`${i} ${shown(i)} ${s.system}`, words)));
  const [key, dir] = sort[view];
  const text = key === 'name' ? r => shown(r.name) : r => r[key];
  return rows.sort((a, b) => dir * (typeof a[key] === 'string' ? byText(text(a), text(b)) : a[key] - b[key]) || a.distance - b.distance);
}

function render() {
  const [key, dir] = sort[view];
  $('table').tHead.replaceChildren(el('tr', {}, ...COLUMNS[view].map(([k, label, cls = '']) => {
    const th = el('th', {className: cls});
    if (k) {
      if (k === key) th.ariaSort = dir > 0 ? 'ascending' : 'descending';
      th.append(el('button', {textContent: label + (k === key ? (dir > 0 ? ' ▲' : ' ▼') : ''),
        onclick: () => { sort[view] = [k, k === key ? -dir : (k === 'count' || k === 'reward' || k === 'seen' ? -1 : 1)]; render(); toTop(); }}));
    } else th.append(el('button', {textContent: label, disabled: true}));
    return th;
  })));

  scheduleLookup();
  $('route-form').hidden = view !== 'route';
  $('carrier-form').hidden = view !== 'carriers';
  document.querySelectorAll('.lists').forEach(l => l.hidden = view === 'route' || view === 'carriers');
  document.querySelectorAll('.codex').forEach(l => l.hidden = view === 'carriers');
  renderNearestCarrier();
  if (data.total) $('tally').textContent = t(region() ? 'tally_region' : 'tally', {name: ship.commander, category: categoryName(data.category), found: data.found, total: data.total, percent: percentDone(data.found, data.total), region: regionName()});
  if (view === 'route') return renderRoute();
  $('table').hidden = false;
  if (view === 'carriers') return renderCarriers();

  const rows = visible(), body = [];
  for (const [n, r] of rows.entries()) {
    const auto = n < AUTO_ROWS;
    if (view === 'items') {
      body.push(el('tr', {},
        el('td', {}, ...($('category').value ? [] : [categoryIcon(r.category)]),
          el('button', {className: 'link', textContent: shown(r.name), title: t('other_places'), ariaExpanded: String(open === r.id), onclick: () => toggle(r.id)})),
        el('td', {textContent: r.system}), distanceCell(r.distance),
        bodyCell(el('td', {className: 'bodies'}), r.id64, r.system, [r.name], () => drawBodies(r.id64, r.name, auto), auto),
        el('td', {className: 'num', textContent: r.reward ? num(r.reward) : '–'}),
        el('td', {className: 'links'}, ...systemLinks(r))));
      if (open === r.id) body.push(el('tr', {className: 'more'}, el('td', {colSpan: 6, id: 'more', textContent: t('loading')})));
    } else {
      body.push(el('tr', {}, el('td', {textContent: r.system}), distanceCell(r.distance),
        el('td', {className: 'num', textContent: num(r.count)}), bodyCell(el('td', {className: 'names bodies'}), r.id64, r.system, r.items, () => drawGroups(r.id64, r.items, n => el('span', {textContent: shown(n)}), auto), auto),
        el('td', {className: 'links'}, ...systemLinks(r))));
    }
  }
  $('table').tBodies[0].replaceChildren(...body);
  if ($('more')) showMore();

  if (view === 'items') {
    $('summary').textContent = data.rows.length
      ? t('items_shown', {shown: rows.length, n: data.rows.length, radius: radiusText()})
      : !data.progress || data.progress.pending ? t('items_looking')
      : t('items_none', {radius: radiusText()});
  } else {
    $('summary').textContent = rows.length
      ? t('stops_shown', {n: rows.length, count: num(rows.length) + (data.stops.length === 200 ? '+' : ''), radius: radiusText()})
      : t('stops_none', {radius: radiusText()});
  }
  const mine = view === 'items' ? data.marked || [] : [];
  $('marked').hidden = !mine.length;
  $('marked').firstChild.textContent = t('marked', {n: mine.length});
  $('marked').lastChild.replaceChildren(...mine.flatMap(m => [shown(m.name) + ' ', el('button', {type: 'button', className: 'pill', textContent: t('unmark'), onclick: () => mark(m, false)}), ' ']));
  const none = view === 'items' ? data.elsewhere || [] : [];
  $('elsewhere').hidden = !none.length;
  $('elsewhere').firstChild.textContent = t(region() ? 'elsewhere_region' : 'elsewhere', {n: none.length});
  $('elsewhere').lastChild.textContent = none.map(shown).sort(byText).join(', ');
}

const regionName = () => $('region').querySelector(`optgroup option[value="${region()}"]`)?.textContent || '';

// --- Fleet Carriers: where commanders last reported them. They move, so everything shows when that was ---
const carriers = {rows: [], key: '', when: 0, error: null, loading: false};
let carrierId = 0;
const chosenServices = () => [...document.querySelectorAll('#services input:checked')].map(i => i.value);
const carrierFilters = () => ({landing: $('landing').value, seen: $('seen').value, services: chosenServices().join(',')});
const serviceName = s => t('service_' + s.toLowerCase().replaceAll(' ', '_'));
const carrierName = c => c.title === c.callsign ? c.title : `${c.title} (${c.callsign})`;
function lastSeen(c) {
  const days = Math.max(Math.floor((Date.now() - new Date(c.seen)) / 864e5), 0);
  return days ? t('seen_days', {n: days}) : t('seen_today');
}

/** Called often, but only asks when you've moved, changed a filter, or 10 minutes have passed. */
async function loadCarriers() {
  const [x, y, z] = place().pos, query = String(new URLSearchParams({x, y, z, ...carrierFilters()}));
  if (query === carriers.key && Date.now() - carriers.when < 600000) return;
  const id = ++carrierId;
  Object.assign(carriers, {key: query, when: Date.now(), loading: true});
  try {
    const d = await api('/api/carriers?' + query);
    if (id !== carrierId) return;
    Object.assign(carriers, {rows: d.carriers, error: null});
  } catch (e) {
    if (id !== carrierId) return;
    Object.assign(carriers, {rows: [], error: e.message, when: Date.now() - 540000});   // try again in a minute
  }
  carriers.loading = false;
  if (view === 'carriers') render(); else renderNearestCarrier();
}

function renderNearestCarrier() {
  const c = carriers.rows[0], line = $('nearest-carrier');
  line.hidden = !carriers.key || view === 'carriers';
  if (!c) { line.textContent = carriers.loading ? t('carriers_looking') : carriers.error || t('carriers_no_match'); return; }
  line.replaceChildren(t('nearest_carrier') + ' ', el('b', {textContent: carrierName(c)}),
    ` · ${c.system} · ${c.distance < 0.01 ? t('here') : lightYears(c.distance)} · ${t('landing_' + c.landing)} · ${lastSeen(c)} `, copyButton(c.system));
}

const serviceTags = c => c.services.length ? c.services.map(s => el('span', {className: 'body', textContent: serviceName(s)})) : ['–'];
const carrierLinks = c => [copyButton(c.system), siteLink(carrierName(c), 'Spansh', 'planet', 'spansh', 'https://spansh.co.uk/station/' + c.id)];

function renderCarriers() {
  const rows = visible();
  $('table').tBodies[0].replaceChildren(...rows.map(c => el('tr', {},
    el('td', {textContent: carrierName(c)}), el('td', {textContent: c.system}), distanceCell(c.distance),
    el('td', {className: 'num', textContent: c.arrival == null ? '–' : num(Math.round(c.arrival))}),
    el('td', {className: 'whole', textContent: t('landing_' + c.landing)}), el('td', {}, ...serviceTags(c)),
    el('td', {className: 'whole', textContent: lastSeen(c), title: new Date(c.seen).toLocaleString(start.code)}), el('td', {className: 'links'}, ...carrierLinks(c)))));
  $('summary').textContent = rows.length ? t('carriers_shown', {n: rows.length}) : carriers.loading ? t('carriers_looking') : carriers.error || t('carriers_none');
  $('marked').hidden = $('elsewhere').hidden = true;
}

$('seen').replaceChildren(...[7, 30, 90, 365].map(n => new Option(t('last_days', {n}), n)), new Option(t('any_time'), 0));
$('landing').value = saved('carrier-landing', 'open');
$('seen').value = saved('carrier-seen', '30');
for (const box of document.querySelectorAll('#services input')) box.checked = saved('carrier-services', '').split(',').includes(box.value);
let carrierTimer = null;
$('carrier-form').onsubmit = e => e.preventDefault();
$('carrier-form').onchange = () => {
  const f = carrierFilters();
  for (const k in f) save('carrier-' + k, f[k]);
  clearTimeout(carrierTimer);
  carrierTimer = setTimeout(() => { toTop(); if (place()?.pos) load(); }, 500);   // you may be ticking several
};

// --- Route ---
const itemsLeft = s => s.items.filter(i => !scanned.has(i.id)).length;
// A tick you set yourself wins; otherwise a stop is done once it's all scanned, or you've been and gone
const isDone = s => s.ticked ?? ((!s.carrier && itemsLeft(s) === 0) || !!(s.arrived && ship?.system !== s.system));
const keepRoute = () => save(keepFor(cmdr), JSON.stringify(route));
const apart = (a, b) => Math.hypot(...a.map((v, k) => v - b[k]));
const jumps = d => !ship?.jump_range ? '–' : d < 0.01 ? '0' : '≥ ' + num(Math.ceil(d / ship.jump_range));

let cmdr = null;   // whose route is loaded
const keepFor = id => `route:${id}`;
/** Each commander has their own route. */
function switchCommander(id) {
  if (id === cmdr) return;
  const old = saved('route', null);  // from before routes were kept separately
  if (old && !saved(keepFor(id), null)) save(keepFor(id), old);
  if (old) save('route', null);
  if (cmdr) manual = null;
  cmdr = id; open = null; scanned = new Set();
  try { route = JSON.parse(saved(keepFor(id), 'null')); } catch { route = null; }
}

function noteArrival() {
  const here = route?.stops.filter(s => s.system === ship?.system && !s.arrived) || [];   // maybe a carrier too
  if (here.length) { here.forEach(s => { s.arrived = true; }); keepRoute(); }
}

/** Every point on the route in order, including both ends. Routes from earlier versions have no start. */
const routePoints = () => [route.start, ...route.stops.map(s => s.pos), route.dest.pos];
/** Work out the distances again after adding or removing a stop. */
function measureRoute() {
  const p = routePoints(), legs = p.slice(1).map((b, k) => apart(p[k], b));
  route.stops.forEach((s, k) => { s.leg = legs[k]; });
  route.last_leg = legs.at(-1);
  route.length = legs.reduce((a, b) => a + b, 0);
}

// Carriers suggested for each leg, or null: route.offers[k] is for the leg that ends at stop k
let offerId = 0, offering = false;
async function loadOffers() {
  const r = route;
  if (!$('suggest').checked || !r?.start) return;
  const filters = carrierFilters(), key = JSON.stringify(filters) + new Date().toDateString();
  if (r.offersFor === key) return;
  const id = ++offerId;
  r.offersFor = key; r.offers = null; offering = true;
  render();
  try {
    const d = await post('/api/carriers/route', {points: routePoints(), skip: r.stops.filter(s => s.carrier).map(s => s.carrier.id), ...filters});
    if (id !== offerId) return;
    r.offers = d.offers;
  } catch (e) {
    if (id !== offerId) return;
    r.offersFor = null;
    showError(e);
  }
  offering = false;
  if (r === route) keepRoute();
  if (view === 'route') render();
}

function changeStops(change) {
  offerId++; offering = false;   // an answer still on its way would be for the old legs
  change();
  measureRoute(); noteArrival(); keepRoute(); render(); loadOffers();
}
const addCarrier = (k, c) => changeStops(() => {
  route.stops.splice(k, 0, {system: c.system, id64: c.id64, pos: c.pos, items: [], carrier: c});
  route.offers.splice(k, 1, null, null);
});
const removeCarrier = k => changeStops(() => {
  const [s] = route.stops.splice(k, 1);
  if (route.offers) route.offers.splice(k, 2, s.now || s.carrier); else route.offersFor = null;
});

async function checkCarriers(button) {
  const r = route, stops = r.stops.filter(s => s.carrier);
  button.disabled = true;
  try {
    const now = (await post('/api/carriers/check', {ids: stops.map(s => s.carrier.id)})).carriers;
    for (const s of stops) s.now = now[s.carrier.id] ?? null;   // null: no longer listed
    if (r === route) keepRoute();
    if (!stops.some(s => carrierWarnings(s).length)) toast(t('carriers_same'), 3000);
    showError();
  } catch (e) { showError(e); }
  render();
}
/** What has changed since a carrier was added. */
function carrierWarnings(s) {
  if (s.now === undefined) return [];
  if (!s.now) return [t('carrier_gone')];
  return [s.now.system !== s.system && t('carrier_moved', {system: s.now.system}),
    s.now.landing !== s.carrier.landing && t('carrier_landing', {landing: t('landing_' + s.now.landing)})].filter(Boolean);
}
const carrierFacts = c => [Object.assign(icon('carrier'), {className: 'icon category'}), el('b', {textContent: carrierName(c)}), ` · ${t('landing_' + c.landing)} · ${lastSeen(c)} `, ...(c.services.length ? serviceTags(c) : [])];
const carrierCell = (s, k) => el('td', {className: 'names'}, ...carrierFacts(s.now || s.carrier),
  ...carrierWarnings(s).map(w => el('div', {className: 'warn', textContent: w})),
  el('button', {type: 'button', className: 'pill find', textContent: t('remove'), onclick: () => removeCarrier(k)}));

/** A suggestion for the leg ending at stop k, unless that leg is behind you. */
function offerRow(k) {
  const c = $('suggest').checked && route.offers?.[k], next = route.stops[k];
  if (!c || (next && isDone(next))) return [];
  const p = routePoints(), extra = Math.max(apart(p[k], c.pos) + apart(c.pos, p[k + 1]) - apart(p[k], p[k + 1]), 0);
  return [el('tr', {className: 'offer'}, el('td'), el('td', {textContent: c.system}),
    el('td', {className: 'num', colSpan: 2, textContent: t('offer_adds', {distance: lightYears(extra)})}), el('td', {}, ...carrierFacts(c)),
    el('td', {className: 'links'}, el('button', {type: 'button', className: 'pill find', textContent: t('add_stop'), onclick: () => addCarrier(k, c)}), ...carrierLinks(c)))];
}

function routeItems(s, auto) {
  const got = new Set(s.items.filter(i => scanned.has(i.id)).map(i => i.name)), names = s.items.map(i => i.name);
  return bodyCell(el('td', {className: 'names bodies'}), s.id64, s.system, names,
    () => drawGroups(s.id64, names, n => el('span', {textContent: shown(n), className: got.has(n) ? 'got' : ''}), auto), auto);
}

function renderRoute() {
  $('elsewhere').hidden = $('marked').hidden = true;
  $('table').hidden = !route;
  if (!route) { $('summary').textContent = t('route_start'); return; }

  const next = route.stops.find(s => !isDone(s));
  const soon = new Set(route.stops.filter(s => !isDone(s)).slice(0, AUTO_ROWS));
  const body = route.stops.flatMap((s, n) => [...offerRow(n), el('tr', {className: isDone(s) ? 'done' : s === next ? 'next' : ''},
    el('td', {}, el('input', {type: 'checkbox', checked: isDone(s), ariaLabel: t('stop_done', {system: s.system}), onchange: e => { s.ticked = e.target.checked; keepRoute(); render(); }})),
    el('td', {textContent: `${n + 1}. ${s.system}`, className: ship?.system === s.system ? 'here' : ''}),
    el('td', {className: 'num', textContent: ly(s.leg)}), el('td', {className: 'num', textContent: jumps(s.leg)}),
    s.carrier ? carrierCell(s, n) : routeItems(s, soon.has(s)),
    el('td', {className: 'links'}, ...(s.carrier ? carrierLinks({...s.carrier, system: s.system}) : systemLinks(s))))]);
  body.push(...offerRow(route.stops.length), el('tr', {className: next ? '' : 'next'}, el('td'), el('td', {textContent: t('stop_destination', {system: route.dest.system})}),
    el('td', {className: 'num', textContent: ly(route.last_leg)}), el('td', {className: 'num', textContent: jumps(route.last_leg)}), el('td'),
    el('td', {className: 'links'}, ...systemLinks(route.dest))));
  $('table').tBodies[0].replaceChildren(...body);

  const items = route.stops.reduce((n, s) => n + s.items.length, 0), left = route.stops.reduce((n, s) => n + itemsLeft(s), 0);
  const extra = (route.length / route.direct - 1).toLocaleString(start.code, {style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1});
  const target = next || route.dest, added = route.stops.filter(s => s.carrier).length;
  $('summary').replaceChildren(
    t(route.genus || route.category ? 'route_length_type' : 'route_length', {from: route.from, to: route.dest.system, type: route.genus ? shown(route.genus) : categoryName(route.category), length: lightYears(route.length), extra, direct: lightYears(route.direct)}) + ' ' +
    t(left < items ? 'route_counts_scanned' : 'route_counts', {stops: t('route_stops', {n: route.stops.length - added}), items: t('route_items', {n: items}), done: items - left}) + (added ? ' ' + t('route_carriers', {n: added}) : ''),
    el('br'),
    (!route.stops.length ? t('route_nothing') : ship?.pos ? t('route_next_distance', {system: target.system, distance: lightYears(apart(ship.pos, target.pos))}) : t('route_next', {system: target.system})) + '  ',
    ...(route.stops.length ? [copyButton(target.system)] : []),
    ...(added ? [el('button', {type: 'button', className: 'pill', title: t('check_carriers_title'), textContent: t('check_carriers'), onclick: e => checkCarriers(e.target)})] : []),
    ...(offering ? ['  ' + t('carriers_looking')] : $('suggest').checked && !added && route.offers?.every(c => !c) ? ['  ' + t('route_no_carriers')] : []));
}

async function plot() {
  if (!place()?.pos) return showError(new Error(t('position_unknown')));
  const from = place().system, begin = place().pos, genus = $('genus').value, category = $('category').value;
  $('plot').disabled = true; $('plot').textContent = t('plotting');
  try {
    const query = params({dest: $('dest').value, percent: $('percent').value, max_stops: $('max-stops').value, genus, category});
    let r;
    while (!(r = await api('/api/route?' + query)).stops) {  // only the files this route needs are downloaded first
      showProgress(r.progress);
      await new Promise(done => setTimeout(done, 1500));
    }
    const {progress, ...plan} = r;
    route = {...plan, from, start: begin, genus, category};
    showError(); noteArrival(); keepRoute(); await load();
    if (progress.failed && view === 'route') showProgress(progress);
  } catch (e) { showError(e); }
  $('plot').disabled = false; $('plot').textContent = t('plot');
}

$('route-form').onsubmit = e => { e.preventDefault(); for (const k of ['dest', 'percent', 'max-stops']) save(k, $(k).value); plot(); };
$('percent-slider').oninput = () => { $('percent').value = $('percent-slider').value; };
$('percent').oninput = () => { $('percent-slider').value = $('percent').value; };
$('suggest').checked = saved('suggest', '') === 'on';
$('suggest').onchange = () => {
  save('suggest', $('suggest').checked ? 'on' : 'off');
  render(); loadOffers();
  if ($('suggest').checked && route && !route.start) toast(t('replot'), 4000);
};
$('dest').value = saved('dest', '');
$('percent').value = $('percent-slider').value = saved('percent', '5');
$('max-stops').value = saved('max-stops', '');

function toggle(id) { open = open === id ? null : id; render(); }

async function showMore() {
  const id = open, cell = $('more'), name = data.rows.find(r => r.id === id).name;
  try {
    const {places} = await api(`/api/item/${id}?` + params());
    if (!cell.isConnected) return;
    cell.replaceChildren(el('ol', {}, ...places.map(p => el('li', {}, `${p.system}, ${lightYears(p.distance)}  `, bodyCell(el('span', {className: 'bodies'}), p.id64, p.system, [name], () => drawBodies(p.id64, name, false), false), ' ', ...systemLinks(p)))),
      el('button', {type: 'button', textContent: t('mark'), title: t('mark_title'), onclick: () => mark({id, name}, true)}));
  } catch (e) { cell.textContent = e.message; }
}

function showPlace() {
  if (document.activeElement !== $('system')) $('system').value = place()?.system || '';
  $('follow').hidden = !manual;
}

// --- The map of where items have been reported ---
function mapAge(made) {
  if (!made) return t('map_none');
  const midnight = t => new Date(t).setHours(0, 0, 0, 0);
  const days = Math.max(Math.round((midnight(Date.now()) - midnight(made * 1000)) / 864e5), 0);
  return days ? t('map_days', {n: days}) : t('map_today');
}
function showMap(m) {
  $('map-refresh').disabled = m.running;
  $('map-age').textContent = m.running ? t('map_running', {done: m.done, total: m.total || '…'}) : (m.error ? t('map_failed') + ' ' : '') + mapAge(m.made);
  $('map-age').title = m.error || (m.made ? new Date(m.made * 1000).toLocaleString(start.code) : '');
}
$('map-refresh').onclick = async () => {
  try { showMap(await api('/api/map/refresh', {method: 'POST'})); poll(); } catch (e) { showError(e); }
};

// --- Commanders and settings ---
let askedForFolder = false;
function showCommanders(s) {
  $('commander-label').hidden = s.commanders.length < 2;
  if (document.activeElement === $('commander')) return;  // don't change the list while it's in use
  $('commander').replaceChildren(new Option(t('follow'), ''), ...s.commanders.map(c => new Option(c.name, c.id)));
  $('commander').value = s.following ? '' : s.id;
}
const post = (path, body) => api(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
$('commander').onchange = async () => {
  try { await post('/api/settings', {commander: $('commander').value}); $('commander').blur(); showError(); poll(); } catch (e) { showError(e); }
};

function showSettings(s) {
  $('journal-list').replaceChildren(...s.journals.map(j => el('li', {}, el('span', {}, j.path + ' ', el('span', {className: 'quiet',
    textContent: `(${t('journals_' + j.source, {n: j.files})})`})),
    j.source === 'added' ? el('button', {type: 'button', textContent: t('remove'), onclick: () => changeSettings({remove_journals: j.path})}) : '')));
  if (!s.journals.length) $('journal-list').append(el('li', {textContent: t('no_journals')}));
  $('srvsurvey-found').textContent = s.srvsurvey ? t('srvsurvey_using', {folder: s.srvsurvey}) : t('srvsurvey_none');
  $('set-srvsurvey').querySelector('input').value = s.srvsurvey_chosen;
  $('language').value = s.language;
  showTheme(s);
  $('check-updates').checked = s.check_updates === 'on';
  $('data-folder').textContent = s.data;
}
function settingsError(e) { $('settings-error').textContent = e ? e.message : ''; $('settings-error').hidden = !e; }
async function changeSettings(change) {
  try { showSettings(await post('/api/settings', change)); settingsError(); lastShip = ''; poll(); return true; } catch (e) { settingsError(e); }
}
async function openSettings() {
  settingsError();
  if (!$('settings').open) $('settings').showModal();
  try { showSettings(await api('/api/settings')); } catch (e) { settingsError(e); }
}
$('open-settings').onclick = openSettings;
document.querySelectorAll('.open-logs').forEach(b => b.onclick = () => post('/api/logs', {}).catch(showError));
$('check-updates').onchange = e => changeSettings({check_updates: e.target.checked ? 'on' : 'off'});
function showTheme(s) {
  const page = document.documentElement, own = !['game', 'standard'].includes(s.hud);
  page.dataset.theme = $('theme').value = s.theme;
  page.removeAttribute('style');
  for (const [name, colour] of Object.entries(s.colours)) page.style.setProperty('--' + name, colour);
  $('hud-options').hidden = s.theme !== 'elite';
  $('hud').value = own ? 'own' : s.hud;
  $('hud-own').hidden = !own;
  $('hud-none').hidden = s.hud !== 'game' || s.hud_in_game;
  $('set-hud').querySelector('input').value = own ? s.hud : '';
}
$('theme').onchange = e => changeSettings({theme: e.target.value});
$('hud').onchange = e => {
  if (e.target.value !== 'own') return changeSettings({hud: e.target.value});
  $('hud-own').hidden = false; $('hud-none').hidden = true;   // nothing changes until a theme is pasted
  $('set-hud').querySelector('input').focus();
};
$('set-hud').onsubmit = e => { e.preventDefault(); changeSettings({hud: e.target.querySelector('input').value}); };
// The page follows Windows by itself. This puts the title bar right afterwards.
matchMedia('(prefers-color-scheme: dark)').onchange = () => setTimeout(async () => {
  try { await post('/api/settings', {theme: document.documentElement.dataset.theme}); } catch {}
}, 500);
$('language').onchange = async e => {
  if (!await changeSettings({language: e.target.value})) return;
  clearTimeout(sendTimer);
  await sendChoices();
  location.reload();
};
$('open-about').onclick = () => $('about').showModal();
$('close-about').onclick = () => $('about').close();
$('close-settings').onclick = () => $('settings').close();
$('add-journals').onsubmit = async e => {
  e.preventDefault();
  const box = e.target.querySelector('input');
  if (await changeSettings({add_journals: box.value})) box.value = '';
};
$('set-srvsurvey').onsubmit = e => { e.preventDefault(); changeSettings({srvsurvey_dir: e.target.querySelector('input').value}); };
document.querySelectorAll('.browse').forEach(b => b.onclick = async () => {
  const box = b.form.querySelector('input');
  b.disabled = true;
  try { box.value = (await post('/api/browse', {title: box.ariaLabel})).path || box.value; settingsError(); } catch (e) { settingsError(e); }
  b.disabled = false;
});

async function mark(item, on) {
  try { await post('/api/mark', {id: item.id, region: region(), on}); if (on) { open = null; toast(t('mark_done', {item: shown(item.name)})); } poll(); load(); }
  catch (e) { showError(e); }
}

/** A new version gets a banner. "Not now" leaves only the link at the bottom, until there's a newer one still. */
let lastUpdate = '';
function showUpdate(u) {
  const now = JSON.stringify(u ?? null);
  if (now === lastUpdate) return;       // so screen readers announce it once
  lastUpdate = now;
  if (u) {
    $('update').textContent = $('update-version').textContent = t('new_version', {version: u.version});
    $('update').href = $('update-notes').href = u.url;
    const link = $('update-download'), portable = u.kind === 'portable';
    link.hidden = !u.download;          // when run from source, there's nothing to download
    if (u.download) {
      link.href = u.download;
      link.textContent = portable ? t('update_portable') : t('update_setup');
      link.title = portable ? t('update_portable_title') : t('update_setup_title');
    }
  }
  const skipped = !u || saved('update-skipped', '') === u.version;
  $('update-banner').hidden = skipped;
  $('update').hidden = !u || !skipped;
  $('update-later').onclick = () => { save('update-skipped', u.version); $('update-banner').hidden = true; $('update').hidden = false; };
}

let pollTimer = null;
async function poll() {
  let wait = 5000;
  try {
    const s = await api('/api/state');
    showMap(s.map);
    showUpdate(s.update);
    if (!s.commander) {
      ship = null; lastShip = '';
      if (!askedForFolder) { askedForFolder = true; openSettings(); }
      throw new Error(s.problem);
    }
    switchCommander(s.id);
    ship = s;
    showCommanders(s);
    if (s.map.running) wait = 1000;
    noteArrival();
    const now = JSON.stringify([s.id, manual ? 0 : s.system, s.found, s.map.made]);
    if (now !== lastShip) { lastShip = now; showPlace(); if (place()?.pos) load(); else showError(new Error(t('error_system')), 'load'); }
  } catch (e) { showError(e, 'load'); lastShip = ''; }
  clearTimeout(pollTimer);
  pollTimer = setTimeout(poll, wait);
}

$('where').onsubmit = async e => {
  e.preventDefault();
  try { manual = await api('/api/system?q=' + encodeURIComponent($('system').value)); document.activeElement.blur(); showError(); showPlace(); load(); }
  catch (err) { showError(err); }
};
$('follow').onclick = () => { manual = null; showError(); showPlace(); load(); };
document.querySelectorAll('[data-view]').forEach(b => b.onclick = () => {
  view = b.dataset.view;
  document.querySelectorAll('[data-view]').forEach(o => o.ariaPressed = String(o === b));
  render(); toTop(); load();
});
$('region').onchange = () => { save('region', $('region').value); open = null; toTop(); load(); };
$('category').onchange = () => {
  save('category', $('category').value);
  $('genus').replaceChildren(new Option(t('all'), ''));   // the types come with the new list
  open = null; render(); toTop(); load();
};
$('genus').onchange = () => { render(); toTop(); if (view === 'stops') load(); };
$('search').oninput = () => { render(); toTop(); };
let wait;
function radiusChanged(delay) { save('radius', $('radius').value); render(); clearTimeout(wait); wait = setTimeout(load, delay); }
$('radius').oninput = () => { $('radius-slider').value = toSlider(radius()); radiusChanged(700); };
// Dragging only filters what's already here; anything more is fetched once you let go
$('radius-slider').oninput = () => { $('radius').value = fromSlider(+$('radius-slider').value); render(); };
$('radius-slider').onchange = () => radiusChanged(0);
$('refresh').onclick = async () => { try { await api('/api/refresh?' + params(), {method: 'POST'}); bodies.clear(); asked.clear(); carriers.when = 0; if (route) route.offersFor = null; load(); if (view === 'route') toast(t('replot'), 4000); } catch (e) { showError(e); } };

$('region').value = saved('region', '0');
$('category').value = saved('category', '');
$('radius').value = saved('radius', '') || DEFAULT_RADIUS;
$('radius-slider').value = toSlider(radius());
poll();
