// One family password in front of every file of the page, on Cloudflare Workers. It needs no card and no Zero Trust.
// PASSWORD is a secret of the Worker. With no password, or a short one, nobody gets in. A new password signs everyone out.
const SHORTEST = 12, DAYS = 180, COOKIE = '__Host-family';
const HEAD = {'Cache-Control': 'private, no-cache', 'X-Robots-Tag': 'noindex, nofollow', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff', 'Strict-Transport-Security': 'max-age=31536000'};
// a phone adds capitals and spaces by itself
const plain = s => String(s ?? '').normalize('NFC').trim().replace(/\s+/g, ' ').toLowerCase();

async function sign(key, text) {
  const bytes = s => new TextEncoder().encode(s);
  const k = await crypto.subtle.importKey('raw', bytes(key), {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  return [...new Uint8Array(await crypto.subtle.sign('HMAC', k, bytes(text)))].map(b => b.toString(16).padStart(2, '0')).join('');
}
// both sides are signatures of the same length, so the time says nothing
const same = (a, b) => { let d = a.length ^ b.length; for (let i = 0; i < b.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i); return d === 0; };

// what a stranger sees: no name of the family
const door = (status, he = '', en = '') => new Response(`<!DOCTYPE html><html lang="he" dir="rtl"><head><meta charset="utf-8"><title>דף משפחתי</title><meta name="viewport" content="width=device-width,initial-scale=1"><style>
:root{color-scheme:light dark}body{margin:0;min-height:100vh;display:grid;place-items:center;font:18px/1.6 system-ui,sans-serif;background:light-dark(#fff,#14181a);color:light-dark(#1b1f21,#eee)}
main{width:min(92vw,380px);padding:24px 0}h1{font-size:28px;margin:0 0 6px}p{margin:0 0 14px}.en{direction:ltr;text-align:left;font-size:15px;opacity:.8}label{display:block;font-weight:600}
input,button{box-sizing:border-box;width:100%;font:inherit;padding:12px;margin:6px 0 14px;border-radius:8px}input{border:1px solid #888}button{border:0;background:light-dark(#0f4c6b,#8fcbe8);color:light-dark(#fff,#0b2230);font-weight:600}
.bad{color:light-dark(#a4133c,#ff9db3);font-weight:600}</style></head><body><main><h1>דף משפחתי</h1>${he ? `<p class="bad" role="alert">${he}<br><span lang="en" dir="ltr">${en}</span></p>` : ''}
<form method="post"><label for="p">הסיסמה של המשפחה</label><input id="p" name="password" type="password" autocomplete="current-password" autocapitalize="none" required autofocus><button>כניסה</button></form>
<p>אין לכם סיסמה? בקשו ממי ששלח את הקישור.</p><p class="en" lang="en">Write the family password. If you do not have it, ask the person who sent you the link.</p></main></body></html>`,
  {status, headers: {...HEAD, 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'", 'X-Frame-Options': 'DENY'}});

export default {
  async fetch(request, env) {
    // never ask for the password on a line that others can read. localhost is for a test on your own computer
    const at = new URL(request.url);
    if (at.protocol === 'http:' && at.hostname !== 'localhost') return new Response(null, {status: 308, headers: {...HEAD, Location: 'https:' + at.href.slice(5)}});
    const password = plain(env.PASSWORD);
    if (password.length < SHORTEST) return door(401, 'הדף עוד לא פתוח.', 'This page is not open yet.');
    const pass = await sign(password, 'signed in');
    const had = (request.headers.get('Cookie') || '').split(/;\s*/).find(c => c.startsWith(COOKIE + '='))?.slice(COOKIE.length + 1) || '';
    if (request.method === 'POST') {
      const who = request.headers.get('CF-Connecting-IP') || 'unknown';
      if (env.TRIES && !(await env.TRIES.limit({key: who})).success) return door(429, 'יותר מדי ניסיונות. נסו שוב בעוד דקה.', 'Too many tries. Wait a minute.');
      if (Number(request.headers.get('Content-Length') || 1e9) > 2000) return door(413);
      let given = '';
      try { given = plain((await request.formData()).get('password')); } catch { return door(400); }
      if (!same(await sign(given || ' ', 'signed in'), pass)) return door(401, 'הסיסמה לא נכונה.', 'That is not the password.');
      return new Response(null, {status: 303, headers: {...HEAD, Location: at.origin + at.pathname + at.search, 'Set-Cookie': `${COOKIE}=${pass}; Path=/; Max-Age=${DAYS * 86400}; Secure; HttpOnly; SameSite=Lax`}});
    }
    if (!same(had, pass)) return door(401);
    if (request.method !== 'GET' && request.method !== 'HEAD') return new Response(null, {status: 405, headers: HEAD});
    const file = await env.ASSETS.fetch(request), answer = new Response(file.body, file);
    for (const [k, v] of Object.entries(HEAD)) answer.headers.set(k, v);
    return answer;
  },
};
