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

// the page itself runs only its own files, and no other site can frame it. Styles inside the page are allowed, because the charts set them
const PAGE = {...HEAD, 'X-Frame-Options': 'DENY', 'Permissions-Policy': 'camera=(), microphone=(), geolocation=()', 'Content-Security-Policy': "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"};

// what a stranger sees: a view of hills and water, and no name of the family
const VIEW = `<svg class="view" viewBox="0 0 1600 380" preserveAspectRatio="xMidYMax slice" aria-hidden="true"><circle cx="800" cy="92" r="150" fill="#fff3cf" opacity=".28"/><circle cx="800" cy="92" r="94" fill="#fff3cf"/>
<path class="a" d="M0 120Q190 40 420 90T840 104T1240 62T1600 100V380H0z"/><path class="b" d="M0 172Q240 96 520 146T1010 134T1600 158V380H0z"/><path class="c" d="M0 184Q180 124 400 200T760 250H0z"/><path class="d" d="M1600 176Q1370 126 1190 200T840 250H1600z"/>
<path class="sea" d="M0 222Q400 204 800 224T1600 216V380H0z"/><path class="wave" d="M90 290q45 -9 90 0t90 0M420 330q45 -9 90 0t90 0M1020 300q45 -9 90 0t90 0M1330 340q45 -9 90 0t90 0M640 356q45 -9 90 0t90 0"/>
<g transform="translate(800 262)"><path fill="#4c1a12" d="M-4 -20V-170H4V-20z"/><path fill="#fff6e0" d="M10 -164C70 -130 86 -76 84 -34H10z"/><path fill="#ffd9a0" d="M-12 -146C-44 -110 -58 -70 -60 -34h48z"/><path fill="#8d3a22" d="M-104 -26C-66 -14 70 -14 112 -34C104 6 84 26 62 30H-62C-86 24 -100 0 -104 -26z"/></g></svg>`;
const screen = (status, title, body, nonce = '') => new Response(`<!DOCTYPE html><html lang="he" dir="rtl"><head><meta charset="utf-8"><title>${title}</title><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#ff9d6e" media="(prefers-color-scheme:light)"><meta name="theme-color" content="#150f2e" media="(prefers-color-scheme:dark)"><link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Ccircle cx='16' cy='16' r='16' fill='%23ffc486'/%3E%3Cpath d='M15 5v17H6zM17 8l8 14h-8zM4 24h24l-4 5H8z' fill='%238d3a22'/%3E%3C/svg%3E"><style>
:root{color-scheme:light dark;--ink:light-dark(#2b1037,#fff4dc)}*{box-sizing:border-box}body{margin:0;min-height:100vh;min-height:100dvh;display:flex;flex-direction:column;font:18px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;color:var(--ink);background:#ffc486 linear-gradient(light-dark(#ff9d6e,#150f2e),light-dark(#ffc486,#3a1c4d) 48%,light-dark(#ffe9bd,#a34a5a) 82%)}
main{width:min(90vw,430px);margin:0 auto;padding:clamp(24px,8vh,84px) 0 28px;text-align:center;flex:none}h1{font:700 clamp(44px,11vw,68px)/1.05 Charter,"Bitstream Charter","Sitka Text",Cambria,"Frank Ruehl CLM",FrankRuehl,David,Georgia,serif;margin:0 0 20px}p{margin:0 0 6px}.en{direction:ltr;font-size:16px}label{font-weight:600}
input[name]{display:block;width:100%;min-height:60px;margin:8px 0 6px;padding:0 20px;border:2px solid transparent;border-radius:30px;font:500 20px system-ui,sans-serif;text-align:center;color:light-dark(#2b1037,#fff4dc);background:light-dark(#fffaf0,#24143a)}input:focus-visible,button:focus-visible,a:focus-visible{outline:3px solid var(--ink);outline-offset:3px}
.show{display:inline-flex;align-items:center;gap:10px;min-height:44px;font-weight:500;cursor:pointer}.show[hidden]{display:none}.show input{width:22px;height:22px;margin:0;accent-color:light-dark(#2b1037,#ffc486)}
button,.go{display:flex;align-items:center;justify-content:center;width:100%;min-height:58px;margin:6px 0 18px;border:0;border-radius:29px;font:600 20px system-ui,sans-serif;text-decoration:none;cursor:pointer;background:light-dark(#2b1037,#fff4dc);color:light-dark(#fff,#2b1037)}
.bad{margin-bottom:14px;padding:12px 18px;border-radius:18px;font-weight:600;background:light-dark(#7a0f35,#ffd3dc);color:light-dark(#fff,#4d0820)}.view{flex:0 0 auto;display:block;width:100%;height:max(260px,23.75vw);margin-top:auto;overflow:visible}main{position:relative;z-index:1}
.a{fill:light-dark(#4656cc,#2f3b98)}.b{fill:light-dark(#00917a,#0a6455)}.c{fill:light-dark(#b3194f,#7a1a48)}.d{fill:light-dark(#e8a020,#97620d)}.sea{fill:light-dark(#0e4a5c,#0a2c3b)}.wave{fill:none;stroke:#ffffff59;stroke-width:3;stroke-linecap:round}</style></head><body><main>${body}</main>${VIEW}</body></html>`,
  {status, headers: {...HEAD, 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': `default-src 'none'; style-src 'unsafe-inline'; img-src data:; ${nonce && `script-src 'nonce-${nonce}'; `}base-uri 'none'; form-action 'self'; frame-ancestors 'none'`, 'X-Frame-Options': 'DENY'}});
// the box that shows the password needs a script, so it stays hidden without one
const door = (status, he = '', en = '') => { const nonce = crypto.randomUUID(); return screen(status, 'דף משפחתי', `<h1>דף משפחתי</h1>${he ? `<p class="bad" id="bad" role="alert">${he}<br><span lang="en" dir="ltr">${en}</span></p>` : ''}
<form method="post"><label for="p">הסיסמה של המשפחה</label><input id="p" name="password" type="password" autocomplete="current-password" autocapitalize="none" autocorrect="off" spellcheck="false" dir="auto" required autofocus${he ? ' aria-describedby="bad"' : ''}><label class="show" hidden><input type="checkbox">להציג את הסיסמה <span lang="en">/ Show</span></label><button>כניסה <span lang="en">&nbsp;/ Enter</span></button></form>
<p>אין לכם סיסמה? בקשו ממי ששלח את הקישור.</p><p class="en" lang="en">No password? Ask the person who sent you the link.</p><script nonce="${nonce}">{const s=document.querySelector('.show');s.hidden=false;s.firstChild.onchange=e=>{p.type=e.target.checked?'text':'password'}}</script>`, nonce); };
const lost = () => screen(404, 'הדף לא נמצא', '<h1>הדף לא נמצא</h1><p>אין כאן דף בכתובת הזאת.</p><p class="en" lang="en">There is no page at this address.</p><a class="go" href="/">אל הדף הראשי <span lang="en">&nbsp;/ Home</span></a>');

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
    const file = await env.ASSETS.fetch(request);
    if (file.status === 404) return lost();
    const answer = new Response(file.body, file);
    for (const [k, v] of Object.entries(PAGE)) answer.headers.set(k, v);
    return answer;
  },
};
