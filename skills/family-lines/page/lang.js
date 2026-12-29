// The two languages. HEBREW is keyed by the English text. In a key, <1> stands for the first tag with attributes.
const HE=window.HEBREW||{},log=window.heLog={miss:new Set,used:new Set};let lang='en';
const T=s=>{if(lang==='en'||/^\d+$/.test(s))return s;log.used.add(s);if(s in HE)return HE[s];log.miss.add(s);return s};
const nam=p=>lang==='he'?p.h:p.n,unit='h1,h2,h3,p,li,figcaption,nav a,.btn,.key>span';
const U=[...document.querySelectorAll(unit+',.t')].filter(e=>!e.parentElement.closest(unit)).map(e=>{const a=[];return[e,e.innerHTML.replace(/<\w+ [^>]*>/g,x=>`<${a.push(x)}>`),a]});
const W=[...document.querySelectorAll('img,nav,.zoom button')].map(e=>{const a=e.alt?'alt':'aria-label';return[e,a,e.getAttribute(a)]});
const N={d:'Documented',f:'Told by family',g:'Guess'},tag=k=>`<span class="t ${k}">${T(N[k])}</span>`;
const setLang=l=>{lang=l;const h=document.documentElement,he=l==='he';h.lang=l;h.dir=he?'rtl':'ltr';
document.querySelectorAll('.lang button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.l===l));
U.forEach(([e,k,a])=>e.innerHTML=T(k).replace(/<(\d+)>/g,(_,i)=>a[i-1]));W.forEach(([e,a,s])=>e.setAttribute(a,T(s)));redraw()};
document.querySelector('.lang')?.addEventListener('click',e=>{const l=e.target.dataset.l;if(l&&l!==lang)setLang(l)});
const $=i=>document.getElementById(i);
