const $ = (id) =>
{
    return document.getElementById(id);
};

let session = JSON.parse(localStorage.getItem('greenhouse_session') || '{}');
let pollTimer = null;
const relayState = { Fan: false, Pump: false };

function saveSession()
{
    localStorage.setItem('greenhouse_session', JSON.stringify(session));
}

function escapeHtml(text)
{
    return String(text).replace(/[&<>"']/g, (c) =>
    {
        return '&#' + c.charCodeAt(0) + ';';
    });
}

async function refreshToken()
{
    const response = await fetch(session.host + '/api/auth/token',
    {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refreshToken: session.refresh })
    });
    if (!response.ok)
    {
        return false;
    }
    const data = await response.json();
    session.token = data.token;
    session.refresh = data.refreshToken;
    saveSession();
    return true;
}

async function api(path, options = {}, canRetry = true)
{
    const headers = { 'Content-Type': 'application/json' };
    if (session.token)
    {
        headers['X-Authorization'] = 'Bearer ' + session.token;
    }
    const response = await fetch(session.host + path, { ...options, headers: headers });
    if (response.status === 401 && canRetry && session.refresh)
    {
        if (await refreshToken())
        {
            return api(path, options, false);
        }
        logout();
        throw new Error('Session expired');
    }
    const text = await response.text();
    if (!response.ok)
    {
        let detail = '';
        try
        {
            detail = JSON.parse(text).message || '';
        }
        catch (parseError)
        {
            detail = '';
        }
        throw new Error('HTTP ' + response.status + ' ' + path.split('?')[0] + (detail ? ' (' + detail + ')' : ''));
    }
    return text ? JSON.parse(text) : {};
}

async function login()
{
    try
    {
        session.host = $('host').value.replace(/\/$/, '');
        const data = await api('/api/auth/login/public',
        {
            method: 'POST',
            body: JSON.stringify({ publicId: $('publicId').value.trim() })
        }, false);
        session.token = data.token;
        session.refresh = data.refreshToken;
        saveSession();
        await start();
    }
    catch (error)
    {
        $('error').textContent = 'Could not enter: ' + error.message;
    }
}

function logout()
{
    clearInterval(pollTimer);
    session = {};
    localStorage.removeItem('greenhouse_session');
    $('app').classList.add('hidden');
    $('login').classList.remove('hidden');
}

function tokenClaims()
{
    try
    {
        const part = session.token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
        return JSON.parse(atob(part));
    }
    catch (error)
    {
        return {};
    }
}

async function loadDevices()
{
    const noCustomer = '13814000-1dd2-11b2-8080-808080808080';
    const customerId = tokenClaims().customerId;
    if (customerId && customerId !== noCustomer)
    {
        try
        {
            return await api('/api/customer/' + customerId + '/devices?pageSize=50&page=0');
        }
        catch (customerError)
        {
            console.warn(customerError.message);
        }
    }
    return api('/api/user/devices?pageSize=50&page=0');
}

async function start()
{
    $('login').classList.add('hidden');
    $('app').classList.remove('hidden');
    try
    {
        const devices = await loadDevices();
        if (devices.data.length === 0)
        {
            $('status').textContent = 'No devices visible: make the device public';
            return;
        }
        $('device').innerHTML = devices.data.map((d) =>
        {
            return '<option value="' + d.id.id + '">' + escapeHtml(d.name) + '</option>';
        }).join('');
    }
    catch (error)
    {
        $('status').textContent = 'Error: ' + error.message;
        return;
    }
    const known = Array.from($('device').options).map((o) =>
    {
        return o.value;
    });
    $('device').value = known.includes(session.device) ? session.device : known[0];
    selectDevice();
}

function selectDevice()
{
    session.device = $('device').value;
    saveSession();
    clearInterval(pollTimer);
    refresh();
    pollTimer = setInterval(refresh, 3000);
}

function firstValue(data, key)
{
    return data[key] && data[key][0] ? data[key][0] : null;
}

function show(entry)
{
    return entry ? Number(entry.value).toFixed(1) : '--';
}

async function refresh()
{
    if (!session.device)
    {
        return;
    }
    const id = session.device;
    const now = Date.now();
    const problems = [];
    let live = false;

    try
    {
        const latest = await api('/api/plugins/telemetry/DEVICE/' + id + '/values/timeseries?keys=temperature,humidity,soil');
        const temp = firstValue(latest, 'temperature');
        $('temp').textContent = show(temp);
        $('hum').textContent = show(firstValue(latest, 'humidity'));
        $('soil').textContent = show(firstValue(latest, 'soil'));
        live = Boolean(temp && (now - temp.ts < 30000));
    }
    catch (error)
    {
        problems.push(error.message);
    }

    try
    {
        const attributes = await api('/api/plugins/telemetry/DEVICE/' + id + '/values/attributes?keys=fan,pump');
        attributes.forEach((a) =>
        {
            const name = a.key === 'fan' ? 'Fan' : 'Pump';
            relayState[name] = (a.value === true || a.value === 'true');
        });
        paintRelays();
    }
    catch (error)
    {
        problems.push(error.message);
    }

    try
    {
        const history = await api('/api/plugins/telemetry/DEVICE/' + id + '/values/timeseries?keys=temperature,humidity,soil&startTs=' + (now - 1800000) + '&endTs=' + now + '&limit=300&agg=NONE');
        drawChart(history);
    }
    catch (error)
    {
        problems.push(error.message);
    }

    try
    {
        const alarms = await api('/api/alarm/DEVICE/' + id + '?pageSize=8&page=0&sortProperty=createdTime&sortOrder=DESC');
        renderAlarms(alarms.data);
    }
    catch (error)
    {
        problems.push(error.message);
    }

    $('dot').className = live ? 'dot live' : 'dot';
    if (problems.length > 0)
    {
        $('status').textContent = 'Error: ' + problems.join(' | ');
    }
    else
    {
        $('status').textContent = live ? 'Live' : 'No recent data';
    }
}

function paintRelays()
{
    ['Fan', 'Pump'].forEach((name) =>
    {
        const button = $(name.toLowerCase());
        button.textContent = relayState[name] ? 'ON' : 'OFF';
        button.className = relayState[name] ? 'on' : 'off';
    });
}

async function toggleRelay(name)
{
    const newValue = !relayState[name];
    try
    {
        await api('/api/rpc/oneway/' + session.device,
        {
            method: 'POST',
            body: JSON.stringify({ method: 'set' + name, params: newValue })
        });
        relayState[name] = newValue;
        paintRelays();
    }
    catch (error)
    {
        alert('Command failed: ' + error.message);
    }
}

function renderAlarms(list)
{
    if (list.length === 0)
    {
        $('alarms').innerHTML = '<small>No alarms</small>';
        return;
    }
    $('alarms').innerHTML = list.map((a) =>
    {
        const button = a.status.endsWith('UNACK') ? ' <button class="small" onclick="acknowledge(\'' + a.id.id + '\')">Ack</button>' : '';
        return '<div class="alarm ' + escapeHtml(a.severity) + '"><b>' + escapeHtml(a.type) + '</b> - ' + escapeHtml(a.severity) + '<br><small>' + new Date(a.createdTime).toLocaleString() + ' - ' + escapeHtml(a.status) + '</small>' + button + '</div>';
    }).join('');
}

async function acknowledge(alarmId)
{
    await api('/api/alarm/' + alarmId + '/ack', { method: 'POST' });
    refresh();
}

function drawChart(history)
{
    const canvas = $('chart');
    const ctx = canvas.getContext('2d');
    canvas.width = canvas.clientWidth * 2;
    canvas.height = 240;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const series = [['temperature', '#f87171'], ['humidity', '#38bdf8'], ['soil', '#a1887f']];
    series.forEach(([key, color]) =>
    {
        const points = (history[key] || []).slice().reverse();
        if (points.length < 2)
        {
            return;
        }
        const values = points.map((p) => Number(p.value));
        const min = Math.min(...values);
        const range = (Math.max(...values) - min) || 1;
        const t0 = points[0].ts;
        const span = (points[points.length - 1].ts - t0) || 1;
        ctx.strokeStyle = color;
        ctx.lineWidth = 3;
        ctx.beginPath();
        points.forEach((p, i) =>
        {
            const x = (p.ts - t0) / span * canvas.width;
            const y = canvas.height - 10 - (p.value - min) / range * (canvas.height - 20);
            if (i === 0)
            {
                ctx.moveTo(x, y);
            }
            else
            {
                ctx.lineTo(x, y);
            }
        });
        ctx.stroke();
    });
}

if ('serviceWorker' in navigator)
{
    navigator.serviceWorker.register('sw.js');
}

if (session.token)
{
    $('host').value = session.host;
    start().catch(logout);
}