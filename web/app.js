'use strict';
const $ = id => document.getElementById(id);
const examples = {
  division: 'result = total / 0',
  empty: 'items = []\nprint(items[0])',
  bounds: 'items = [1, 2, 3]\nfor i in range(len(items) + 1):\n    print(items[i])',
  safe: 'result = total / 2'
};
let sessionToken = null, state = null, serverOnline = false, localAction = null;
let pendingCode = null, chatSignature = '', eventSignature = '', toastTimer = null;
let displayDirty = false;
let deviceSignature = '';
let expandedDevices = new Set();
const themeStorageKey = 'thermoreply-theme';

function setTheme(theme, persist = true) {
  const dark = theme === 'dark';
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  const toggle = $('theme-toggle'), icon = $('theme-toggle-icon');
  if (toggle && icon) {
    icon.classList.toggle('icon-dark-mode', !dark);
    icon.classList.toggle('icon-light-mode', dark);
    toggle.setAttribute('aria-label', `Switch to ${dark ? 'light' : 'dark'} theme`);
    toggle.title = `Switch to ${dark ? 'light' : 'dark'} theme`;
  }
  const themeColor = $('theme-color-meta');
  if (themeColor) themeColor.content = dark ? '#171717' : '#f4f6f9';
  if (persist) {
    try { localStorage.setItem(themeStorageKey, dark ? 'dark' : 'light'); } catch { /* Theme still applies for this page view. */ }
  }
  if (state) renderTelemetry();
}

const segmentPaths = {
  a: 'M10 0H54L63 7 54 14H10L1 7Z',
  b: 'M56 4 64 10V48L56 54 49 48V10Z',
  c: 'M56 64 64 70V108L56 114 49 108V70Z',
  d: 'M10 104H54L63 111 54 118H10L1 111Z',
  e: 'M8 64 15 70V108L8 114 0 108V70Z',
  f: 'M8 4 15 10V48L8 54 0 48V10Z',
  g: 'M10 52H54L62 59 54 66H10L2 59Z'
};
const digitSegments = {
  '0': 'abcdef', '1': 'bc', '2': 'abdeg', '3': 'abcdg', '4': 'bcfg',
  '5': 'acdfg', '6': 'acdefg', '7': 'abc', '8': 'abcdefg', '9': 'abcdfg',
  C: 'adef', F: 'aefg'
};
function renderDigit(id, char) {
  const group = $(id);
  if (!group) return;
  if (!group.childElementCount) {
    for (const [name, pathData] of Object.entries(segmentPaths)) {
      const segment = document.createElementNS('http://www.w3.org/2000/svg','path');
      segment.setAttribute('d',pathData); segment.classList.add('lcd-segment'); segment.dataset.segment=name; group.append(segment);
    }
  }
  const active = new Set(digitSegments[char] || '');
  group.querySelectorAll('[data-segment]').forEach(segment => segment.classList.toggle('lit', active.has(segment.dataset.segment)));
}
function uiIcon(name, extraClass = '') {
  const node=document.createElement('span');node.className=`ui-icon icon-${name}${extraClass?` ${extraClass}`:''}`;node.setAttribute('aria-hidden','true');return node;
}
function displayDigitsFromX10(value) {
  const abs = Math.abs(Math.trunc(value)), hasDecimal = abs <= 1995;
  if (hasDecimal) {
    let digits = String(abs).padStart(3, '0').slice(-3);
    if (abs <= 99) digits = ` ${digits.slice(1)}`;
    return {digits, hasDecimal: true};
  }
  const displayed = Math.floor((abs + 5) / 10);
  return {digits: String(displayed).padStart(3, '0').slice(-3), hasDecimal: false};
}
function roundCentiToTenth(value) {
  if (!Number.isFinite(value)) return 0;
  const centi = Math.round(Math.abs(value) * 100);
  const tenths = Math.floor((centi + 5) / 10);
  return Math.sign(value) * tenths;
}
function estimatedComfortState(temperature, humidity) {
  if (!Number.isFinite(temperature) || !Number.isFinite(humidity)) return null;
  return temperature >= 19 && temperature <= 27 && humidity >= 20 && humidity <= 85
    ? 'comfortable' : 'uncomfortable';
}
function renderLCD(state) {
  const d = state?.details || {}, screen = state?.display || {}, connected = !!state?.connected;
  const stage = state?.progress?.stage;
  // Firmware switches the LCD after it accepts opcode 0x82; the UI's
  // "accepting" stage is still waiting for that acknowledgement.
  const active = screen.auto_enabled && ['input_transfer','prefill','generating','reply_transfer','confirming'].includes(stage);
  const nines = active || (!!screen.nines_buffer_verified && !screen.auto_enabled);
  const fresh = state?.freshness || {}, stale = !!fresh.stale;
  const device = $('thermometer-preview');
  device.classList.toggle('stale', stale && connected);
  const tempGroups = ['lcd-temp-digit-0','lcd-temp-digit-1','lcd-temp-digit-2'];
  const humidityGroups = ['lcd-humidity-digit-0','lcd-humidity-digit-1'];
  let tempDigits = '   ', humidityDigits = '  ', decimal = false, unit = null, percent = false;
  let caption = 'DISPLAY PREVIEW · NOT CONNECTED';
  if (connected) {
    if (nines) {
      tempDigits = '999'; humidityDigits = '99';
      caption = active ? 'AI INFERENCE · DEVICE LCD' : '999 / 99 · DEVICE BUFFER VERIFIED';
    } else if (screen.validity_seconds === 0 || screen.auto_enabled || (screen.validity_seconds === undefined && Number.isFinite(d.temperature_c))) {
      const screenWasRead = Number.isFinite(screen.validity_seconds) || screen.auto_enabled;
      const rawUnit = screen.temperature_unit || (Number.isFinite(d.temperature_c) ? 'C' : null);
      if (Number.isFinite(d.temperature_c)) {
        let x10;
        if (rawUnit === 'F') {
          const centiC = Math.round(d.temperature_c * 100);
          const fahrenheitTenths = centiC * 9 / 50;
          x10 = (fahrenheitTenths < 0 ? -1 : 1) * Math.floor(Math.abs(fahrenheitTenths) + .5) + 320;
        } else {
          x10 = roundCentiToTenth(d.temperature_c);
        }
        const formatted = displayDigitsFromX10(x10);
        tempDigits = formatted.digits; decimal = formatted.hasDecimal;
      }
      if (Number.isFinite(d.humidity_percent)) humidityDigits = String(Math.round(d.humidity_percent)).padStart(2, ' ').slice(-2);
      unit = rawUnit ? `°${rawUnit}` : null;
      percent = !!screen.humidity_percent_symbol || (!screenWasRead && Number.isFinite(d.humidity_percent));
      const age = Number.isFinite(fresh.age_seconds) ? fresh.age_seconds : null;
      caption = !screenWasRead ? (stale ? `LAST SENSOR READ · ${age === null ? 'STALE' : `${Math.floor(age / 60)} MIN AGO`}` : 'SENSOR VALUES · SCREEN NOT READ') : stale ? `LAST DEVICE READ · ${age === null ? 'STALE' : `${Math.floor(age / 60)} MIN AGO`}` : 'THERMOMETER · DEVICE SCREEN PREVIEW';
    } else {
      const big = Number.isFinite(screen.big_number_x10) ? screen.big_number_x10 : 9990;
      tempDigits = displayDigitsFromX10(big).digits;
      humidityDigits = String(Number.isFinite(screen.small_number) ? screen.small_number : 99).padStart(2, ' ').slice(-2);
      percent = !!screen.humidity_percent_symbol;
      unit = screen.temperature_unit ? `°${screen.temperature_unit}` : null;
      caption = 'EXTERNAL DISPLAY · DEVICE BUFFER';
    }
  }
  tempGroups.forEach((id, i) => renderDigit(id, tempDigits[i]));
  humidityGroups.forEach((id, i) => renderDigit(id, humidityDigits[i]));
  $('lcd-decimal').classList.toggle('visible', decimal && !nines);
  $('lcd-unit').classList.toggle('hidden', !unit || nines);
  $('lcd-unit-c').classList.toggle('hidden', unit !== '°C' || nines);
  $('lcd-unit-f').classList.toggle('hidden', unit !== '°F' || nines);
  renderDigit('lcd-unit-c','C'); renderDigit('lcd-unit-f','F');
  $('lcd-percent').classList.toggle('hidden', !percent || active);
  // The preview represents link state, not the device's transfer blink flag.
  $('lcd-bluetooth').classList.toggle('hidden', !connected);
  const reportedSmiley = Number(screen.smiley_state);
  const estimatedComfort = estimatedComfortState(d.temperature_c, d.humidity_percent);
  const faceState = active || nines ? null : [5,6].includes(reportedSmiley)
    ? (reportedSmiley === 5 ? 'comfortable' : 'uncomfortable') : estimatedComfort;
  const estimatedFace = ![5,6].includes(reportedSmiley) && estimatedComfort !== null && !active && !nines;
  $('lcd-face').classList.toggle('hidden', !connected || !faceState);
  $('lcd-face-comfortable').classList.toggle('hidden', faceState !== 'comfortable');
  $('lcd-face-uncomfortable').classList.toggle('hidden', faceState !== 'uncomfortable');
  $('lcd-battery').classList.toggle('hidden', !connected || active || !screen.low_battery_symbol);
  const tempSpoken = decimal && !nines
    ? `${tempDigits.slice(0,2).trim()} point ${tempDigits[2]}` : tempDigits.trim().split('').join('');
  const humiditySpoken = humidityDigits.trim().split('').join('');
  const comfortDescription = faceState ? `${estimatedFace ? 'estimated' : 'device reports'} ${faceState}` : 'comfort icon unavailable';
  const description = connected ? `${tempSpoken || '—'} ${unit || 'temperature unit unavailable'}, ${humiditySpoken || '—'}${percent ? ' percent humidity' : ' humidity'}, ${active ? 'AI inference active' : comfortDescription}` : 'Device not connected';
  if (connected && !active && !nines && estimatedFace) caption += ' · COMFORT ICON ESTIMATED';
  device.setAttribute('aria-label', description);
  text('lcd-caption', caption);
}

function text(id, value) { $(id).textContent = value; }
function clock(iso) { return iso ? new Date(iso).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'}) : '—'; }
function displayHelp() {
  const descriptions = {
    auto: 'Temperature and humidity at rest. Nines from accepted input through confirmed delivery.',
    thermometer: 'Always show temperature and humidity, including during AI requests.',
    nines: 'Always show 999 / 99 instead of environmental values.'
  };
  text('display-help', descriptions[$('display-mode').value]);
}
function toast(message, error = false) {
  clearTimeout(toastTimer); const node = $('toast'); node.textContent = message;
  node.className = `toast${error ? ' error' : ''}`; node.hidden = false;
  toastTimer = setTimeout(() => { node.hidden = true; }, error ? 8500 : 4000);
}
async function api(path, body = undefined, retriedSession = false) {
  const controller = new AbortController(); const timeout = setTimeout(() => controller.abort(), 75000);
  try {
    const options = {cache: 'no-store', signal: controller.signal};
    if (body !== undefined) {
      if (!sessionToken) { const fresh = await api('/api/session'); sessionToken = fresh.token; }
      options.method = 'POST'; options.headers = {'Content-Type': 'application/json', 'X-ThermoReply-Token': sessionToken};
      options.body = JSON.stringify(body);
    }
    const response = await fetch(path, options);
    const result = await response.json();
    if (!response.ok) {
      if (body !== undefined && result.code === 'invalid_session' && !retriedSession) {
        const fresh = await api('/api/session'); sessionToken = fresh.token;
        return api(path, body, true);
      }
      const error = new Error(result.error || `Request failed (${response.status}).`); error.code = result.code; throw error;
    }
    return result;
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('The local server did not respond in time. Refresh the device status.');
    throw error;
  } finally { clearTimeout(timeout); }
}
function inputValidity() {
  const source = $('code').value, lines = source.replace(/^\n+|\n+$/g, '').split('\n').length;
  const invalid = !source.trim() || source.length > 1024 || lines > 3;
  text('input-count', `${lines} / 3 lines · ${source.length} / 1024 chars`);
  $('input-count').classList.toggle('invalid', source.length > 1024 || lines > 3);
  return {invalid, source, lines};
}
function controls() {
  const connected = !!state?.connected, operation = state?.operation || localAction;
  const running = operation === 'running inference' || pendingCode !== null;
  const idle = !operation;
  $('address').disabled = connected || !idle;
  $('known-address').disabled = connected || !idle;
  $('connect').hidden = connected;
  $('connect').disabled = !serverOnline || !idle;
  $('connect-label').textContent = operation === 'connecting' ? 'Connecting…' : 'Connect device';
  $('disconnect').hidden = !connected;
  $('disconnect').disabled = !serverOnline || (!idle && !running);
  $('scan').disabled = !serverOnline || connected || !idle;
  $('refresh').disabled = !serverOnline || !connected || !idle;
  const aiReady = connected && state?.ai_status === 'ready' && state?.model?.device_match !== false;
  $('apply-display').disabled = !serverOnline || !connected || !aiReady || !idle;
  $('display-mode').disabled = !!operation || !aiReady;
  $('send').disabled = !serverOnline || !connected || !aiReady || !idle || inputValidity().invalid;
  $('save-device').disabled = !serverOnline || !connected || !idle;
  $('send-label').textContent = running ? 'Running on device…' : 'Send to device';
  $('cancel').hidden = !running;
  $('cancel').disabled = !state?.can_cancel;
  $('clear').disabled = !state?.history?.length || !!operation;
  $('export').disabled = !state?.history?.length;
  const badge = $('connection-badge');
  badge.textContent = !serverOnline ? 'Server offline' : operation ? operation[0].toUpperCase() + operation.slice(1) : connected ? 'Connected' : state?.connection === 'connection_lost' ? 'Connection lost' : state?.last_error ? 'Connection failed' : 'Disconnected';
  badge.className = `badge ${!serverOnline || state?.connection === 'connection_lost' || (!connected && state?.last_error) ? 'error' : operation ? 'working' : connected ? 'connected' : 'neutral'}`;
  const aiBadge = $('ai-badge'), aiStatus = state?.ai_status || 'unknown';
  const aiLabels = {ready:'AI ready',not_installed:'AI not installed',model_mismatch:'AI model mismatch',unknown:'AI unknown'};
  aiBadge.textContent = connected ? (aiLabels[aiStatus] || 'AI unknown') : state?.details?.model ? `Last: ${aiLabels[aiStatus] || 'AI unknown'}` : 'AI unknown';
  aiBadge.title = connected ? 'Read from the active device' : state?.details?.model ? 'Last observed on the previous connection' : 'No device AI status available';
  aiBadge.className = `badge ${!connected ? 'neutral' : aiStatus === 'ready' ? 'ai-ready' : aiStatus === 'not_installed' ? 'ai-absent' : aiStatus === 'model_mismatch' ? 'ai-warning' : 'neutral'}`;
  $('display-control').hidden = !aiReady;
  $('inference-form').classList.toggle('inference-disabled', !aiReady);
  const aiWorkspace = $('ai-workspace'), aiLock = $('ai-lock'), content = $('ai-workspace-content');
  aiWorkspace.classList.toggle('locked', !aiReady);
  aiLock.hidden = aiReady;
  content.inert = !aiReady;
  content.setAttribute('aria-hidden', String(!aiReady));
  $('ai-lock-title').textContent = connected && state?.ai_status === 'not_installed' ? 'AI firmware is not available on this device'
    : connected && state?.ai_status === 'model_mismatch' ? 'The device model does not match this build'
    : state?.connection === 'connecting' ? 'Connecting to thermometer'
    : 'Connect a compatible ThermoReply device';
  $('ai-lock-copy').textContent = connected && state?.ai_status === 'not_installed' ? 'Sensor reading works, but chat, evaluation and AI controls stay locked until you connect a device with matching ThermoReply firmware.'
    : connected && state?.ai_status === 'model_mismatch' ? 'This device has ThermoReply firmware, but its model identifier differs from the local build. AI controls are locked to prevent misleading results.'
    : 'Chat and evaluation unlock when a connected thermometer runs matching ThermoReply firmware. Use the device controls to connect or switch devices.';
  $('device-panel-title').textContent = connected ? 'Connected device' : state?.details?.model ? 'Last connected device' : 'Your thermometer';
  $('session-status').classList.toggle('busy', running);
  const statusText = !serverOnline ? 'Local server unavailable' : running ? 'Computing on the thermometer…' : connected && aiReady ? 'AI inference runs on this thermometer’s MCU' : connected && aiStatus === 'not_installed' ? 'Sensor connected · ThermoReply AI firmware not installed' : connected && aiStatus === 'model_mismatch' ? 'Sensor connected · local model does not match device' : connected ? 'Sensor connected · AI status unknown' : 'Connect your device to begin';
  $('session-status').textContent = statusText;
  text('server-status', serverOnline ? 'Local server online' : 'Local server offline');
  $('server-status').className=`server-state ${serverOnline?'online':'offline'}`;
}
function renderSavedDevices() {
  const devices=state?.devices||[], signature=JSON.stringify([state?.operation,localAction,devices.map(d=>[d.id,d.alias,d.address,d.model,d.hardware,d.firmware,d.ai_status,d.is_connected,d.temperature_c,d.humidity_percent,d.battery_percent,d.battery_mv,d.last_read,d.connection_count,d.recent_connections])]);
  text('saved-count',String(devices.length));
  if(signature===deviceSignature)return; deviceSignature=signature;
  const root=$('saved-devices');
  if(!devices.length){const p=document.createElement('p');p.className='field-help';p.textContent='No saved devices yet. Connect one and save it here.';root.replaceChildren(p);return;}
  root.replaceChildren(...devices.map(device=>{
    const article=document.createElement('article');article.className='saved-device';
    const top=document.createElement('div');top.className='saved-device-top';
    const nameWrap=document.createElement('div');nameWrap.className='saved-device-name';
    const name=document.createElement('strong');name.textContent=device.alias;nameWrap.append(name);
    const badge=document.createElement('span');badge.className=`badge ${device.ai_status==='ready'?'ai-ready':device.ai_status==='not_installed'?'ai-absent':device.ai_status==='model_mismatch'?'ai-warning':'neutral'}`;
    badge.textContent=device.is_connected?(device.ai_status==='ready'?'AI installed':device.ai_status==='not_installed'?'AI not installed':device.ai_status==='model_mismatch'?'Model mismatch':'AI unknown'):(device.ai_status==='ready'?'Last: AI installed':device.ai_status==='not_installed'?'Last: AI not installed':device.ai_status==='model_mismatch'?'Last: model mismatch':'AI unknown');
    badge.title=device.ai_checked_at?`Last checked ${formatTime(device.ai_checked_at)}`:'AI status has not been confirmed';top.append(nameWrap,badge);
    const meta=document.createElement('div');meta.className='saved-device-meta';meta.textContent=`${device.model||device.name||'BLE device'}${device.hardware?` · ${device.hardware}`:''} · ${device.address}`;
    const count=document.createElement('div');count.className='saved-device-meta';count.textContent=`${device.connection_count||0} connection${device.connection_count===1?'':'s'} · last connected ${formatTime(device.last_connected)}`;
    const readings=document.createElement('div');readings.className='saved-device-readings';
    const values=[device.temperature_c!==null&&device.temperature_c!==undefined?`${Number(device.temperature_c).toFixed(1)} °C`:null,device.humidity_percent!==null&&device.humidity_percent!==undefined?`${Number(device.humidity_percent).toFixed(0)}% RH`:null,device.battery_percent!==null&&device.battery_percent!==undefined?`${device.battery_percent}% reported`:null,device.battery_mv!==null&&device.battery_mv!==undefined?`${device.battery_mv} mV`:null].filter(Boolean);
    readings.textContent=values.length?`Last known · ${values.join(' · ')} · read ${formatTime(device.last_read)}`:'No saved sensor reading';
    const actions=document.createElement('div');actions.className='saved-device-actions';
    const switchButton=document.createElement('button');switchButton.type='button';switchButton.className=`button compact ${device.is_connected?'disconnect-button':'primary'}`;switchButton.append(uiIcon(device.is_connected?'bluetooth-disabled':'bluetooth-searching'),document.createTextNode(device.is_connected?'Disconnect':'Connect'));
    switchButton.disabled=!!state?.operation&&state.operation!=='running inference'||!!localAction&&localAction!=='running inference';
    switchButton.addEventListener('click',()=>device.is_connected?disconnectSavedDevice():action('switching device','/api/devices/switch',{id:device.id}));
    const expander=document.createElement('button');expander.type='button';expander.className='text-button device-expand';const isExpanded=expandedDevices.has(device.id);expander.append(uiIcon(isExpanded?'expand-less':'expand-more'),document.createTextNode(isExpanded?'Hide details':'Details'));expander.setAttribute('aria-expanded',String(isExpanded));
    expander.addEventListener('click',()=>{if(expandedDevices.has(device.id))expandedDevices.delete(device.id);else expandedDevices.add(device.id);deviceSignature='';renderSavedDevices();});
    const forgetButton=document.createElement('button');forgetButton.type='button';forgetButton.className='text-button';forgetButton.append(uiIcon('delete'),document.createTextNode('Remove'));forgetButton.disabled=!!device.is_connected||!!state?.operation||!!localAction;forgetButton.title='Hide from saved list; keep local history';forgetButton.addEventListener('click',()=>action('removing device','/api/devices/forget',{id:device.id}));
    const history=document.createElement('details');history.className='saved-history';const summary=document.createElement('summary');summary.append(uiIcon('history'),document.createTextNode('Connection history'));const list=document.createElement('ul');
    for(const row of (device.recent_connections||[]).slice(0,5)){const li=document.createElement('li');const outcome=String(row.outcome||'unknown').replaceAll('_',' ');li.textContent=`${clock(row.started_at)} · ${outcome}${row.error?` · ${row.error}`:''}`;list.append(li);}
    if(!list.childElementCount){const li=document.createElement('li');li.textContent='No previous connections';list.append(li);}history.append(summary,list);
    const extra=document.createElement('div');extra.className='saved-device-extra';extra.hidden=!expandedDevices.has(device.id);
    const identity=document.createElement('div');identity.className='saved-device-meta';identity.textContent=`Firmware ${device.firmware||'unknown'} · last seen ${formatTime(device.last_seen)} · ${device.address}`;
    const moreActions=document.createElement('div');moreActions.className='saved-device-actions';moreActions.append(forgetButton);
    extra.append(count,readings,identity,moreActions,history);
    actions.append(switchButton,expander);article.append(top,meta,actions,extra);return article;
  }));
}

async function disconnectSavedDevice() {
  if (localAction) return;
  try { localAction='disconnecting'; controls(); await api('/api/disconnect',{}); toast('Device disconnected.'); }
  catch(error) { toast(error.message,true); }
  finally { localAction=null; await refreshState(); controls(); }
}
function renderDetails() {
  const d = state?.details || {}, info = d.model_info || {};
  for (const key of ['model', 'hardware', 'name']) text(`detail-${key}`, d[key] || '—');
  text('detail-firmware', d.firmware ? d.firmware.split('/')[0] : '—');
  text('detail-clock', info.clock_mhz ? `${info.clock_mhz} MHz` : '—');
  text('detail-battery', d.battery_percent !== undefined ? `${d.battery_percent}% reported` : '—');
  text('detail-tag', info.model_tag || '—');
  text('detail-workspace', info.workspace_bytes ? `${info.workspace_bytes} B (GRU only)` : '—');
  text('detail-ota', d.ota_available === undefined ? '—' : d.ota_available ? 'Present' : 'Unavailable');
  text('detail-temp', d.temperature_c !== undefined ? `${d.temperature_c.toFixed(2)} °C` : '—');
  text('detail-humidity', d.humidity_percent !== undefined ? `${d.humidity_percent.toFixed(2)}%` : '—');
  text('detail-voltage', d.battery_mv !== undefined ? `${d.battery_mv} mV` : '—');
  text('detail-sensor-source', d.sensor_protocol || (d.temperature_c !== undefined ? 'Standard BLE GATT' : 'Not exposed by this firmware'));
  const fresh = state?.freshness || {}, age = fresh.age_seconds;
  const readingAge=age===null||age===undefined?'—':age<3?'Just now':age<60?`${age}s ago`:`${Math.floor(age/60)}m ${age%60}s ago`;
  text('detail-updated', readingAge);
  $('detail-updated').title = d.updated_at ? new Date(d.updated_at).toLocaleString() : '';
  const freshnessLabel=state?.connected?(fresh.stale?'Stale':'Live'):state?.connection==='connecting'?'Connecting':state?.connection==='connection_lost'?'Connection lost':state?.last_error?'Connection failed':'Offline';
  text('freshness-badge',freshnessLabel);
  $('freshness-badge').className=`badge ${state?.connected?(fresh.stale?'error':'connected'):state?.connection==='connection_lost'||state?.last_error?'error':state?.connection==='connecting'?'working':'neutral'}`;
  text('read-countdown', !state?.connected ? 'Reads resume on connection' : state.operation === 'updating readings' ? 'Reading thermometer…' : `Next read in ${fresh.next_read_seconds ?? 60}s`);
  const hasLastKnown=!!d.model;
  $('stale-note').hidden=state?.connected?!fresh.stale||!hasLastKnown:!hasLastKnown&&!state?.last_error;
  const previousName=state?.last_device_alias||state?.address||'previous connection';
  $('stale-note').textContent=state?.connected?'Readings are over 5 minutes old. Refresh the device to update them.':state?.connection==='connecting'?`Connecting to ${state.connecting_address||'device'}. Displayed values are last known from ${previousName} (${readingAge}).`:state?.connection==='connection_lost'?`Connection lost. ${hasLastKnown?`Last known data from ${previousName} · read ${readingAge}.`:''}`:state?.last_error?`Connection to ${state.failed_address||'the selected device'} failed: ${state.last_error}${hasLastKnown?` · showing last known data from ${previousName} (${readingAge})`:''}`:`Last known data from ${previousName} · read ${readingAge} · device disconnected.`;
  renderLCD(state);
}
function messageNode(record, pending = false) {
  const article = document.createElement('article'); article.className = `message${pending ? ' pending' : ''}`;
  const label = document.createElement('div'); label.className = 'message-label';
  const title = document.createElement('span'); title.textContent = 'YOU · PYTHON';
  const time = document.createElement('time'); time.textContent = clock(record.at); label.append(title, time);
  const pre = document.createElement('pre'); pre.textContent = record.code;
  const reply = document.createElement('div'); reply.className = 'reply';
  const mark = uiIcon('thermostat',`reply-mark${pending ? ' pulse' : ''}`);
  const body = document.createElement('div'); body.className = 'reply-main'; const answer = document.createElement('strong');
  answer.textContent = pending ? 'The thermometer is thinking…' : record.answer;
  body.append(answer);
  if (!pending) {
    const meta = document.createElement('div'); meta.className = 'reply-meta';
    const rate = record.decode_tokens_per_second;
    meta.append(uiIcon('speed'), document.createTextNode(`DEVICE INFERENCE · ${formatMs(record.timings_ms?.total ?? record.ble_total_ms)} total · ${record.answer_tokens?.length ?? 0} output tokens${Number.isFinite(rate) ? ` · ${rate.toFixed(1)} decode tokens/s` : ''}${record.capped ? ' · output limit reached' : ''}`));
    body.append(meta, requestDetails(record));
  }
  reply.append(mark, body); article.append(label, pre, reply); return article;
}
function renderChat() {
  const records = state?.history || [];
  const signature = JSON.stringify([records.map(r => [r.id, r.at, r.code, r.answer]), pendingCode]);
  if (signature !== chatSignature) {
    chatSignature = signature; const container = $('conversation');
    if (records.length || pendingCode !== null) {
      container.replaceChildren(...records.map(r => messageNode(r)));
      if (pendingCode !== null) container.append(messageNode({code: pendingCode, at: new Date().toISOString()}, true));
      container.scrollTop = container.scrollHeight;
    } else {
      const empty = document.createElement('div'); empty.className = 'empty-state';
      const mark = document.createElement('div'); mark.className = 'empty-mark'; mark.append(uiIcon('thermostat'));
      const title = document.createElement('h3'); title.textContent = 'Start with a small change.';
      const desc = document.createElement('p'); desc.textContent = 'Change / 0 to / 2 and compare the device’s replies.';
      const note = document.createElement('span'); note.textContent = state?.connected && state?.ai_status === 'ready' ? 'The neural model runs on the thermometer. Responses are in English.' : 'Connect a thermometer with matching ThermoReply firmware to use on-device AI chat.';
      empty.append(mark, title, desc, note); container.replaceChildren(empty);
    }
  }
  const latest = records.at(-1);
  if (latest) {
    $('metric-compute').replaceChildren(document.createTextNode((latest.device_compute_us / 1000).toFixed(1)), Object.assign(document.createElement('small'), {textContent: 'ms'}));
    $('metric-ble').replaceChildren(document.createTextNode(latest.ble_total_ms.toFixed(1)), Object.assign(document.createElement('small'), {textContent: 'ms'}));
    text('metric-tokens', String(latest.answer_tokens.length));
  } else {
    for (const id of ['metric-compute', 'metric-ble', 'metric-tokens']) text(id, '—');
  }
}
function renderEvents() {
  const events = state?.events || [], signature = `${events.length}:${events.at(-1)?.id}:${events.at(-1)?.at}`;
  if (signature === eventSignature) return; eventSignature = signature;
  $('events').replaceChildren(...events.slice(-8).reverse().map(event => {
    const item = document.createElement('li');
    const glyph = event.level==='success'?'done':event.level==='error'?'error':event.level==='warning'?'warning':'info';
    const dot = uiIcon(glyph,`event-icon ${event.level}`);
    const time = document.createElement('time'); time.textContent = clock(event.at);
    const message = document.createElement('span'); message.className = 'event-message'; message.textContent = event.message.replace(/\bThermoReply\/\d+(?:\.\d+)+/g, 'ThermoReply');
    item.append(dot, time, message); return item;
  }));
}

const present = value => value !== null && value !== undefined && value !== '';
function formatMs(value) { return Number.isFinite(value) ? `${value.toFixed(1)} ms` : 'Unavailable'; }
function formatBytes(value) { return Number.isFinite(value) ? `${value.toLocaleString()} B` : 'Unavailable'; }
function formatTime(value) { return value ? new Date(value).toLocaleString() : 'Unavailable'; }
function facts(node, rows) {
  const fragment = document.createDocumentFragment();
  for (const [label, value] of rows) {
    const row = document.createElement('div'), dt = document.createElement('dt'), dd = document.createElement('dd');
    dt.textContent = label; dd.textContent = present(value) ? String(value) : 'Unavailable'; row.append(dt,dd); fragment.append(row);
  }
  node.replaceChildren(fragment);
}
function requestDetails(r) {
  const details = document.createElement('details'); details.className = 'reply-details';
  const summary = document.createElement('summary'); summary.textContent = 'Request details & timing';
  const timeline = document.createElement('div'); timeline.className = 'timeline';
  const timing = r.timings_ms || {};
  for (const [label,value] of [['Input transfer',timing.input_transfer],['Prefill',present(r.device_prefill_us) ? r.device_prefill_us/1000 : null],['Generation',present(r.device_decode_us) ? r.device_decode_us/1000 : null],['Reply transfer',timing.reply_transfer],['Confirmation',timing.confirmation]]) {
    const item = document.createElement('span'), duration = document.createElement('strong');
    item.append(document.createTextNode(label));duration.textContent = formatMs(value);item.append(duration); timeline.append(item);
  }
  const dl = document.createElement('dl'); dl.className = 'device-facts'; const transport=r.transport || {};
  facts(dl,[['Request',r.id],['Source lines',r.source_lines ?? r.code?.split('\n').length],['Source characters',r.source_characters ?? r.code?.length],['Input tokens',`${r.input_tokens?.length ?? '—'} / ${state?.model?.max_source_tokens ?? 112}`],['Output tokens',`${r.answer_tokens?.length ?? '—'} / ${state?.model?.max_answer_tokens ?? 40}`],['MCU compute',formatMs(r.device_compute_us/1000)],['MCU wall',formatMs(r.device_wall_us/1000)],['BLE end-to-end',formatMs(r.ble_total_ms)],['First reply (host)',formatMs(timing.first_reply)],['First token (MCU)',formatMs(present(r.device_first_token_us) ? r.device_first_token_us/1000 : null)],['Decode tokens/s',Number.isFinite(r.decode_tokens_per_second) ? r.decode_tokens_per_second.toFixed(2) : null],['Recurrent steps',r.recurrent_steps],['Recurrent steps/s',r.device_compute_us>0 ? (r.recurrent_steps*1e6/r.device_compute_us).toFixed(1) : null],['End-to-end output/s',r.ble_total_ms>0 ? ((r.answer_tokens?.length ?? 0)*1000/r.ble_total_ms).toFixed(1) : null],['Stop reason',r.stop_reason ?? (r.capped ? 'Output limit' : 'END token')],['Delivery',r.delivery_confirmed === true ? 'Confirmed by host' : 'Not confirmed'],['Execution',r.execution==='device_raw' ? 'Original MCU · raw neural' : r.execution],['Model match',r.model_match===true ? 'Verified' : r.model_match===false ? 'Mismatch' : 'Unavailable'],['Model ID',r.model_tag],['TX / RX packets',present(transport.tx_packets) ? `${transport.tx_packets} / ${transport.rx_packets}` : null],['TX / RX bytes',present(transport.tx_bytes) ? `${transport.tx_bytes} / ${transport.rx_bytes}` : null],['ATT MTU',transport.mtu],['Stack canary untouched',formatBytes(r.stack_canary_untouched_bytes)],['Main stack observed bound',formatBytes(r.main_stack_peak_conservative_upper_bound_bytes)]]);
  const evidence = document.createElement('pre'); evidence.className = 'token-evidence';evidence.textContent = `Input IDs: ${(r.input_tokens || []).join(', ')}\nOutput IDs: ${(r.answer_tokens || []).join(', ')}`;
  const note = document.createElement('p');note.className='field-help';note.textContent='MCU timings and host timings use different clocks; these durations are not an additive breakdown. Output tokens are character IDs, not LLM subwords. Stack is an observed conservative bound.';
  details.append(summary,timeline,dl,evidence,note);return details;
}
function drawChart(id, data, field, unit) {
  const node=$(id), rows=data.map((d,i)=>({value:Number(d[field]),at:d.updated_at || d.at || '',i})).filter(d=>Number.isFinite(d.value) && present(data[d.i][field]));
  if(!rows.length) { node.replaceChildren(Object.assign(document.createElement('p'),{className:'empty-data',textContent:'No measured samples yet.'}));return; }
  const canvas=document.createElement('canvas');canvas.width=800;canvas.height=260;canvas.className='chart-canvas';canvas.setAttribute('role','img');canvas.setAttribute('aria-label',`${rows.length} samples, ${Math.min(...rows.map(d=>d.value)).toFixed(1)} to ${Math.max(...rows.map(d=>d.value)).toFixed(1)} ${unit}`);
  const values=rows.map(d=>d.value),lo=Math.min(...values),hi=Math.max(...values),spread=hi-lo||1,context=canvas.getContext('2d');
  const palette=getComputedStyle(document.documentElement);
  const gridColor=palette.getPropertyValue('--chart-grid').trim()||'#e6ebf2';
  const lineColor=palette.getPropertyValue('--chart-line').trim()||'#3769cf';
  context.strokeStyle=gridColor;context.lineWidth=1;for(const y of [35,100,165,230]){context.beginPath();context.moveTo(30,y);context.lineTo(770,y);context.stroke();}
  context.beginPath();context.strokeStyle=lineColor;context.lineWidth=4;context.lineJoin='round';context.lineCap='round';
  rows.forEach((row,index)=>{const x=rows.length===1?400:30+index/(rows.length-1)*740,y=230-(row.value-lo)/spread*190;index===0?context.moveTo(x,y):context.lineTo(x,y);});context.stroke();
  if(rows.length===1){context.beginPath();context.fillStyle=lineColor;context.arc(400,230-(rows[0].value-lo)/spread*190,6,0,Math.PI*2);context.fill();}
  const caption=document.createElement('div');caption.className='chart-caption';caption.append(Object.assign(document.createElement('span'),{textContent:`Min ${lo.toFixed(1)} · Max ${hi.toFixed(1)} ${unit}`}),Object.assign(document.createElement('span'),{textContent:`${rows.length} samples · sample order`}));node.replaceChildren(canvas,caption);
}
function renderTelemetry() {
  const m=state.model||{},info=state.details?.model_info||{},memory=state.memory||{},session=state.session||{},diag=state.diagnostics||{};
  facts($('model-summary'),[['Parameters',Number.isFinite(m.parameters) ? m.parameters.toLocaleString() : null],['Fixed model data',formatBytes(m.fixed_data_bytes)],['Task',m.task],['Answers',m.response_language]]);
  facts($('model-facts'),[['Architecture',m.architecture || 'Single-layer GRU'],['Hidden units',info.hidden ?? m.hidden ?? m.hidden_units],['Embedding size',info.embedding ?? m.embedding],['Vocabulary',m.vocabulary],['Weights',m.weight_precision || 'INT8'],['Activations',m.activation_precision],['Input limit',`${info.max_question ?? m.max_source_tokens ?? 112} tokens`],['Output limit',`${info.max_answer ?? m.max_answer_tokens ?? 40} tokens`],['GRU workspace',formatBytes(info.workspace_bytes ?? m.workspace_bytes)],['Model ID',info.model_tag],['Layers',m.layers]]);
  facts($('memory-facts'),[['Source',memory.source || (Object.keys(memory).length ? 'Matching build manifest' : 'Unavailable')],['Model data',formatBytes(m.fixed_data_bytes)],['Complete OTA image',formatBytes(memory.bytes ?? memory.firmware_bytes)],['Static SRAM allocation',formatBytes(memory.static_sram_bytes)],['Retention/cache (included)',formatBytes(memory.retention_and_cache_bytes)],['Input buffer',formatBytes(memory.input_buffer_bytes)],['Output buffer',formatBytes(memory.output_buffer_bytes)],['GRU state only',formatBytes(info.workspace_bytes)],['Capacity evidence',memory.sram_note || 'Manufacturer / board documentation differs']]);
  facts($('connection-facts'),[['MAC',state.address],['BLE name',state.details?.name],['Manufacturer',state.details?.manufacturer],['Connected since',state.connected_at ? formatTime(state.connected_at) : null],['ATT MTU',session.mtu ?? state.transport?.mtu],['Metadata read',formatTime(state.details?.identity_updated_at)],['OTA service',state.details?.ota_available ? 'Available' : 'Unavailable']]);
  facts($('diagnostic-facts'),[['Last successful read',formatTime(diag.last_successful_read ?? state.details?.updated_at)],['Last failed read',formatTime(diag.last_failed_read)],['Last error',diag.last_read_error || diag.last_error || state.last_error || 'None recorded'],['Last connected',formatTime(diag.last_connected_at ?? state.connected_at)],['Disconnects',session.disconnects ?? diag.disconnects],['RSSI', 'Unavailable · no live read']]);
  const localHistory=state.history||[],latencies=localHistory.map(r=>r.ble_total_ms).filter(Number.isFinite).sort((a,b)=>a-b),percentile=q=>latencies.length ? latencies[Math.min(latencies.length-1,Math.ceil(q*latencies.length)-1)] : null;
  facts($('session-facts'),[['Uptime',Number.isFinite(state.uptime_seconds) ? `${state.uptime_seconds} s` : null],['Requests',session.submitted ?? session.total_requests ?? session.requests],['Completed',session.completed ?? localHistory.length],['Cancelled',session.cancelled],['Failed',session.failed],['Connections',session.connections],['Mean latency',formatMs(session.latency_mean_ms)],['Request p50',formatMs(session.latency_p50_ms ?? session.p50_ms ?? percentile(.5))],['Request p95',formatMs(session.latency_p95_ms ?? session.p95_ms ?? percentile(.95))]]);
  const progress=state.progress||{},names={accepting:'Sending request · awaiting device acceptance',input_transfer:'Receiving input',prefill:'Processing input',generating:'Generating answer',reply_transfer:'Sending answer',confirming:'Confirming delivery',confirmed:'Delivered',idle:'Ready'};
  const active=state.operation==='running inference';$('request-progress').hidden=!active; $('request-progress').textContent=names[progress.stage] || (active ? 'Preparing request…' : 'Ready');
  drawChart('latency-chart',localHistory,'ble_total_ms','ms');const samples=state.telemetry_history||[];drawChart('temperature-chart',samples,'temperature_c','°C');drawChart('humidity-chart',samples,'humidity_percent','% RH');drawChart('battery-chart',samples,'battery_percent','%');
  renderEvaluation(state.evaluation);
}
function renderEvaluation(e) {
  const node=$('evaluation-results');
  if(!e || !Object.keys(e).length) {node.replaceChildren(Object.assign(document.createElement('p'),{className:'empty-data',textContent:'No evaluation report loaded.'}));return;}
  const current=state.details?.model_info?.model_tag, reportTag=e.selected?.model_tag || e.model_tag;
  const matches=!!current && !!reportTag && current===reportTag;
  const note=document.createElement('p');note.className='field-help';note.textContent=matches ? 'Report model ID matches the connected device. These results apply to the recorded test sets.' : 'Historical / unverified report: a match to the connected device has not been established.';
  const summary=document.createElement('dl');summary.className='device-facts';facts(summary,[['Model match',matches ? 'Verified' : 'Not established'],['Selected parameters',e.selected?.parameters],['Frozen test cases',e.candidate?.total],['Training examples',e.training?.examples],['Validation examples',e.training?.validation_examples],['Training seeds',Array.isArray(e.training?.seeds) ? e.training.seeds.join(', ') : e.training?.seeds]]);
  const table=document.createElement('table');table.className='evaluation-table';const head=document.createElement('thead'),header=document.createElement('tr');for(const label of ['Recorded test','Correct / cases','False clear']){const th=document.createElement('th');th.scope='col';th.textContent=label;header.append(th);}head.append(header);const body=document.createElement('tbody');
  const add=(name,result)=>{if(!result)return;const row=document.createElement('tr');for(const value of [name,present(result.correct)&&present(result.total) ? `${result.correct} / ${result.total}` : 'Unavailable',present(result.false_clear) ? `${result.false_clear}${present(result.issue_total) ? ` / ${result.issue_total} issues` : ''}` : 'Unavailable']){const td=document.createElement('td');td.textContent=value;row.append(td);}body.append(row);};
  add('Previous model · same frozen set',e.baseline);add('Selected model · frozen set',e.candidate);for(const[name,suite]of Object.entries(e.suites||{}))add(name.replaceAll('_',' '),suite);table.append(head,body);
  const limits=document.createElement('ul');limits.className='evaluation-limits';for(const limit of Array.isArray(e.limits) ? e.limits : []){const li=document.createElement('li');li.textContent=limit;limits.append(li);}node.replaceChildren(note,summary,table,limits);
}
$('open-evaluation').addEventListener('click',()=>{$('evaluation-view').hidden=false;document.querySelector('.conversation-card').hidden=true;$('back-chat').focus();});
$('back-chat').addEventListener('click',()=>{$('evaluation-view').hidden=true;document.querySelector('.conversation-card').hidden=false;$('code').focus();});
$('reset-open').addEventListener('click',()=>{
  $('reset-devices').checked=false;
  $('reset-session').checked=true;
  $('reset-preferences').checked=true;
  $('reset-diagnostics').checked=true;
  $('reset-dialog').showModal();
});
$('reset-form').addEventListener('submit',async event=>{
  if(event.submitter?.value!=='reset')return;
  event.preventDefault();
  const dialog=$('reset-dialog');
  const result=await action('resetting local data','/api/reset',{
    clear_session:$('reset-session').checked,
    clear_devices:$('reset-devices').checked,
    clear_preferences:$('reset-preferences').checked,
    clear_diagnostics:$('reset-diagnostics').checked
  });
  if(result){deviceSignature='';expandedDevices.clear();if($('reset-preferences').checked){$('address').value='';$('display-mode').value='auto';displayDirty=false;}dialog.close('reset');const summary=result.reset_summary||{},skipped=summary.diagnostics_skipped||[];const message=summary.auto_connect==='connected'?`Local data cleared. Reconnected to ${summary.auto_connect_alias||'the saved device'}.`:summary.auto_connect==='failed'?`Local data cleared, but ${summary.auto_connect_alias||'the saved device'} could not reconnect. ${result.last_error||''}`:summary.auto_connect==='saved_devices_cleared'?'Local data cleared. Saved devices were also removed.':'Local data cleared. No saved device was available to connect.';toast(skipped.length?`${message} ${skipped.length} diagnostic file(s) could not be removed because they are in use.`:message,summary.auto_connect==='failed');}
});

function render(next) {
  state = next;
  if (!$('address').value && state.suggested_address) $('address').value = state.suggested_address;
  if (!localAction && !displayDirty && document.activeElement !== $('display-mode')) $('display-mode').value = ['auto','nines','thermometer'].includes(state.preferred_display) ? state.preferred_display : 'auto';
  displayHelp();
  const ready = !!state?.connected && state?.ai_status === 'ready' && state?.model?.device_match !== false;
  $('resources-title').textContent = ready ? 'Connected device model & resources' : 'Local model profile';
  $('scope-copy').textContent = ready ? 'Python snippets only: zero division, empty lists and list bounds. Answers can be wrong; “looks fine” is not a correctness guarantee.' : state?.connected ? 'Sensor data is available from this device. Matching ThermoReply firmware is required for AI chat.' : 'Connect a thermometer to read its sensors. Matching ThermoReply firmware is required for AI chat.';
  renderDetails(); renderSavedDevices(); renderChat(); renderEvents(); renderTelemetry(); controls();
}
async function refreshState() {
  try { const next = await api('/api/state'); serverOnline = true; render(next); }
  catch { serverOnline = false; controls(); }
}
async function action(name, path, body, success) {
  if (localAction) return;
  localAction = name; controls();
  try { const result = await api(path, body); if (result.connection) render(result); if (success) toast(success); return result; }
  catch (error) { toast(error.message, true); }
  finally { localAction = null; await refreshState(); controls(); }
}
$('connection-form').addEventListener('submit', async event => { event.preventDefault(); const result = await action('connecting', '/api/connect', {address: $('address').value.trim(), display: $('display-mode').value, known_address: $('known-address').checked}); if (result) displayDirty = false; });
$('save-device-form').addEventListener('submit',async event=>{event.preventDefault();const alias=$('device-alias').value.trim();if(!alias){toast('Enter a name such as A or B.',true);return;}const result=await action('saving device','/api/devices/save',{alias},'Device saved locally.');if(result)$('device-alias').value='';});
$('disconnect').addEventListener('click', async () => {
  // Disconnect remains available while inference is in flight.
  try { localAction='disconnecting'; controls(); await api('/api/disconnect', {}); toast('Device disconnected.'); }
  catch (error) { toast(error.message, true); } finally { localAction=null; await refreshState(); controls(); }
});
$('refresh').addEventListener('click', () => action('refreshing', '/api/refresh', {}));
$('display-mode').addEventListener('change', () => { displayDirty = true; displayHelp(); });
$('apply-display').addEventListener('click', async () => { const result = await action('updating display', '/api/display', {mode: $('display-mode').value}, 'Screen settings verified on the device.'); if (result) displayDirty = false; });
$('scan').addEventListener('click', async () => {
  const result = await action('scanning', '/api/scan', {}); if (!result) return;
  const container = $('scan-results'); container.hidden = false; container.replaceChildren();
  if (!result.devices.length) { const note = document.createElement('p'); note.className = 'scan-empty'; note.textContent = 'No advertisements found. Enter a known MAC and use the Windows connection option.'; container.append(note); }
  for (const device of result.devices) {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'scan-result'; button.textContent = `${device.name} · ${device.rssi} dBm`;
    const address = document.createElement('span'); address.textContent = device.address; button.append(address);
    button.addEventListener('click', () => { $('address').value = device.address; container.hidden = true; $('connect').focus(); }); container.append(button);
  }
});
document.querySelectorAll('[data-example]').forEach(button => button.addEventListener('click', () => {
  $('code').value = examples[button.dataset.example]; $('input-error').hidden = true; controls(); $('code').focus();
  document.querySelectorAll('[data-example]').forEach(other => other.classList.toggle('active', other === button));
}));
$('code').addEventListener('input', () => { $('input-error').hidden = true; controls(); });
$('code').addEventListener('keydown', event => {
  if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); if (!$('send').disabled) $('inference-form').requestSubmit(); }
  if (event.key === 'Tab' && !event.shiftKey) { event.preventDefault(); const editor = $('code'); editor.setRangeText('    ', editor.selectionStart, editor.selectionEnd, 'end'); controls(); }
});
$('inference-form').addEventListener('submit', async event => {
  event.preventDefault(); if ($('send').disabled || localAction) return;
  const input = inputValidity(); if (input.invalid) return;
  pendingCode = input.source; localAction = 'running inference'; $('input-error').hidden = true; renderChat(); controls();
  try {
    const request = api('/api/infer', {code: input.source});
    setTimeout(() => { if (pendingCode !== null) refreshState(); }, 80);
    await request;
  }
  catch (error) { if (error.code !== 'cancelled') { $('input-error').textContent = error.message; $('input-error').hidden = false; } else toast('Request cancelled.'); }
  finally { pendingCode = null; localAction = null; await refreshState(); controls(); }
});
$('cancel').addEventListener('click', async () => {
  try { const result = await api('/api/cancel', {}); if (result.cancelled) toast('Request cancelled.'); }
  catch (error) { toast(error.message, true); } finally { await refreshState(); }
});
$('clear').addEventListener('click', () => action('clearing history', '/api/history/clear', {}));
$('export').addEventListener('click', () => {
  const payload = {exported_at: new Date().toISOString(), device: state.details, address: state.address, display: state.display, responses: state.history, events: state.events, model: state.model, memory: state.memory, evaluation: state.evaluation, session: state.session, telemetry_history: state.telemetry_history, diagnostics: state.diagnostics};
  const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], {type: 'application/json'}));
  const link = document.createElement('a'); link.href = url; link.download = `thermoreply-session-${new Date().toISOString().replaceAll(':', '-')}.json`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
});
async function poll() { await refreshState(); setTimeout(poll, document.hidden ? 5000 : 1000); }
let initialTheme = 'light';
try { if (localStorage.getItem(themeStorageKey) === 'dark') initialTheme = 'dark'; } catch { /* Use the light default when browser storage is unavailable. */ }
setTheme(initialTheme, false);
$('theme-toggle').addEventListener('click', () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'));
(async () => {
  controls();
  try { const session = await api('/api/session'); sessionToken = session.token; serverOnline = true; render(session.state); }
  catch (error) { toast(`Cannot reach the local ThermoReply server. ${error.message}`, true); controls(); }
  poll();
})();
