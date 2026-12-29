let cur=null,tab='story',zoom=1,from=null;
// Everything about one family comes from window.FAMILY. What it can hold: references/page.md
const F=window.FAMILY,P=F.people,FAM=F.families,EV=F.events||[],TV=F.clips||[],START=F.start,ID=new Map(P.map(p=>[p.id,p])),$p=i=>ID.get(i),uniq=a=>[...new Set(a)].filter(i=>i&&$p(i));
// father, mother; null = not known. c is the person or the two people that the page starts from
const UP=Object.fromEntries(FAM.flatMap(([f,m,k])=>k.map(c=>[c,[f,m]])));UP.c=UP[START[0]]||[];
// One pass over the families, so that a tree of thousands opens fast: the families of a child, and those of a parent
const once=f=>{const m=new Map;return k=>{if(!m.has(k))m.set(k,f(k));return m.get(k)}};
const BORN=new Map,OWN=new Map,NONE=[],put=(m,k,f)=>{const a=m.get(k);if(!a)m.set(k,[f]);else if(a[a.length-1]!==f)a.push(f)};
FAM.forEach(f=>{f[2].forEach(k=>put(BORN,k,f));[f[0],f[1]].forEach(i=>i&&put(OWN,i,f))});
const bornIn=i=>BORN.get(i)||NONE,ownOf=i=>OWN.get(i)||NONE;
// Everyone reached from a person, each once
const reach=next=>once(id=>{const m=new Set,go=i=>next(i).forEach(x=>{if(!m.has(x)){m.add(x);go(x)}});go(id);return[...m]});
const names=START.map(i=>$p(i).n.split(' ')[0]).join(' and '),WORDS={both:names,of:`of ${names}`,way:`The way to ${names}`,fan:`Fan chart of the ancestors of ${names}`,copied:'Copied. Paste it in a message to the family',failed:'The copy did not work. Write to the family',...F.words};
// photo, face centre x and y, half size, in pixels of the photo file
const pic=k=>[...document.querySelectorAll('figure img')].find(i=>i.src.endsWith('/'+k)),FACE=Object.fromEntries(Object.entries(F.faces||{}).filter(([,f])=>pic(f[0])));
const tree=$('tree');
const R=[62,166,268,366,464,566,652];
const HUE=F.hues||['#3f4fc4','#00a187','#b3194f','#e8a020','#d05fc0','#2b7fb8','#66757f'];
// the family lines: the ones that the family names, or the parents and grandparents of the start
// A hidden person has no name to show, so their line goes by the first ancestors that have one, and their button by their place
const veiled=i=>/^(Living|Private)$/.test($p(i).n),lineName=i=>{let L=[i];while(L.length&&L.every(veiled))L=L.flatMap(x=>(UP[x]||[]).filter(x=>x&&$p(x)));return L.filter(x=>!veiled(x)).slice(0,2).map(x=>$p(x).n).join(' + ')||$p(i).n};
const place=i=>{const u=UP[START[0]]||[],k=u.indexOf(i);if(k>=0)return['Father','Mother'][k];for(const s of[0,1]){const j=(UP[u[s]]||[]).indexOf(i);if(j>=0)return[["Father's father","Father's mother"],["Mother's father","Mother's mother"]][s][j]}return''};
const LINES=F.lines||UP.c.filter(Boolean).flatMap(i=>[...(UP[i]||[]),i]).filter(i=>i&&$p(i)).map((i,n)=>[i,lineName(i),HUE[n%7]]),Q=Object.fromEntries(LINES.map(([i,,q])=>[i,q]));
const drawTree=()=>{{{FAN}}
tree.classList.remove('new');let out='',edge=1;const add=(c,g,a,b,q)=>{if(b>102.9)edge=Math.max(edge,g);out+=cell(c,g,a,b,`${q};--g:${g}`)},name1=id=>nam($p(id)).split(' ')[0];
const walk=(id,g,a,b)=>{const u=UP[id]||[],one=g===1&&u.filter(Boolean).length===1;u.forEach((c,i)=>{const m=(a+b)/2,x=i&&!one?m:a,y=i||one?b:m;if(c&&g<7){walk(c,g+1,x,y);add(c,g,x,y,colOf(c))}})};
const leaf=once(id=>Math.max(1,kids(id).reduce((n,k)=>n+leaf(k),0))),fall=(id,g,a,b,q)=>{const k=kids(id),n=leaf(id);let x=a;if(g<7)k.forEach((c,i)=>{const y=x+(b-a)*leaf(c)/n,h=q||(k.length>1?HUE[i%7]:'');fall(c,g+1,x,y,h);add(c,g,x,y,h||colOf(id));x=y})};
(dir==='down'?fall:walk)(eye,1,-103,103);
// no room in the middle, so the flags of that person go under the disc
const under=(id,x)=>$p(id).mv?`<g transform="translate(${x} 78)">${$p(id).mv()}</g>`:'';
const half=(id,s,q)=>btn(id,'',`--q:${q};--m:100%`,`<path d="M0 -54A54 54 0 0 ${s>0?1:0} 0 54Z"/><text x="${s*26}" y="6" font-size="${name1(id).length>6?13:18}">${name1(id)}</text>${under(id,s*48)}`);
const one=eye==='c'?START[0]:eye,two=eye==='c'&&START[1]?START:dir==='down'&&wed(eye).length===1?[eye,wed(eye)[0]]:0,mid=two?half(two[0],-flip,colOf(two[0]))+half(two[1],flip,colOf(two[1])).replace('--m:100%',colOf(two[0])===colOf(two[1])?'--m:74%':'--m:100%'):btn(one,'',`--q:${colOf(one)};--m:100%`,`<path d="M0 -54A54 54 0 1 1 0 54A54 54 0 1 1 0 -54Z"/><text x="0" y="7" font-size="${name1(one).length>6?17:23}">${name1(one)}</text>${under(one,0)}`);
const gens=RING[dir].slice(0,edge).map((t,i)=>{const[x,y]=pt((R[i]+R[i+1])/2,105.5*flip).split(' ');return`<text class="gen" transform="translate(${x} ${+y+9+(i>1)*16}) rotate(${13*flip})">${T(t)}</text>`}).join('');
tree.innerHTML=`<svg viewBox="-545 -580 1090 706"><g>${out}${mid}${gens}</g></svg>`;
// the drawing area fits the cells that this fan has
const b=tree.querySelector('g').getBBox(),at=Math.max(400,-b.x,b.x+b.width),up=Math.min(b.y,-300)+6,view=`${-at-14} ${up-30} ${2*at+28} ${b.y+b.height-up+44}`;
const sides=dir==='up'&&UP[eye].length>1&&UP[eye].every(Boolean)?[T("Dad's side"),T("Mom's side")].map((t,i)=>`<text class="side" x="${(i?1:-1)*at*flip}" y="${up}" text-anchor="${(i?1:-1)*flip<0?'start':'end'}" style="--q:${colOf(UP[eye][i])}">${t}</text>`).join(''):'';
tree.innerHTML=`<svg viewBox="${view}" role="group" aria-label="${eye==='c'?T(WORDS.fan):attr(nam($p(eye)))}">${out}${mid}${gens}${sides}</svg>`};
const kinOf=id=>{const up=bornIn(id),me=ownOf(id);
return[['Parents',uniq(up.flatMap(f=>[f[0],f[1]]))],['Husband or wife',uniq(me.flatMap(f=>[f[0],f[1]])).filter(i=>i!==id)],['Children',uniq(me.flatMap(f=>f[2]))],['Brothers and sisters',uniq(up.flatMap(u=>[...ownOf(u[0]),...ownOf(u[1])]).flatMap(f=>f[2])).filter(i=>i!==id)]]};
// The way up from a person to each ancestor: [id, 0 for a father or 1 for a mother] for each step
const pathsOf=once(at=>{const m=new Map,go=(i,way)=>(UP[i]||[]).forEach((c,n)=>{if(!c||m.has(c))return;const w=[...way,[c,n]];m.set(c,w);go(c,w)});go(at,[]);return m});
const pathOf=(id,at='c')=>pathsOf(at).get(id)||null;
const REL=[['Father','Mother'],['Grandfather','Grandmother'],['Great-grandfather','Great-grandmother']];
const relOf=way=>{const n=way.length,w=way[n-1][1];return REL[n-1]?.[w]||(w?'Ancestor (woman), generation ':'Ancestor, generation ')+n};
const LIFE=new Set(['Birth','Birthplace','Birthday','Place','Origin','Childhood','Immigration','Ship','Route','Landing','Marriage','Second marriage','Kibbutz','Work','Army','War','Home','Homes','First home','Move','Death','Date of death','Burial']);
const PIC=F.photos||{};
const chip=i=>`<button data-go="${i}">${nam($p(i))}</button>`;
const fact=([a,b,k,s])=>`<div class="fact"><b>${T(a)}</b><div>${T(b)} ${k?tag(k):''}${s?`<small>${T('Source')}: ${T(s)}</small>`:''}</div></div>`;
const show=id=>{cur=id;const p=$p(id),way=pathOf(id),who=$('who'),fc=FACE[id];
document.querySelectorAll('.p,.w').forEach(b=>b.setAttribute('aria-pressed',b.dataset.id===id));
const by=x=>p.f.filter(x),st=by(x=>x[0]==='Story'),life=by(x=>LIFE.has(x[0])),rest=by(x=>x[0]!=='Story'&&x[0]!=='Missing'&&!LIFE.has(x[0])),open=by(x=>x[0]==='Missing'||x[2]==='g'),src=new Map;
p.f.forEach(([a,,k,s])=>{if(s){const e=src.get(s)||[new Set,new Set];e[0].add(a);e[1].add(k);src.set(s,e)}});
const H=(t,x)=>x?`<h4>${T(t)}</h4>${x}`:'',pics=(PIC[id]||[]).map(pic).filter(Boolean),fam=kinOf(id).map(([t,l])=>l.length?H(t,`<div class="chips">${l.map(chip).join('')}</div>`):'').join('');
const S={story:(way&&way.length>1?H(WORDS.way,`<div class="chips">${[...way].reverse().slice(1).map(x=>chip(x[0])).join('')}${START.map(chip).join('')}</div>`):'')+H('Stories',st.map(([,b,k,s])=>`<div class="story"><p>${T(b)} ${tag(k)}</p><small>${T('Source')}: ${T(s)}</small></div>`).join(''))+H('In his own words',TV.some(v=>v.who.includes(id))?`<div class="chips">${TV.filter(v=>v.who.includes(id)).map(v=>`<a href="#t-${v.id}">${v[lang][0]}</a>`).join('')}</div>`:'')+(stepOf(id)?H('On the map',`<div class="chips"><button data-step="${stepOf(id)}">${T('Follow the journey')}</button></div>`):'')+H('Photos',pics.length?`<div class="pics">${pics.map((i,n)=>`<button data-pic="${n}"><img src="${i.src}" alt="${i.alt.replace(/"/g,'&quot;')}"></button>`).join('')}</div>`:'')+H('Life events',(MOVES[id]?moveFact(MOVES[id]):'')+life.map(fact).join('')+(presumed(p)?fact(['Death',GONE,'g','']):''))+H('More facts',rest.map(fact).join('')),
family:fam||`<p>${T('No family links yet.')}</p>`,
sources:[...src].map(([s,[a,k]])=>`<div class="fact"><div>${T(s)} ${[...k].map(x=>x?tag(x):'').join(' ')}<small>${[...a].map(T).join(', ')}</small></div></div>`).join('')||`<p>${T('No sources yet.')}</p>`,
notes:open.map(fact).join('')||`<p>${T('Nothing is open here.')}</p>`};
who.setAttribute('aria-label',nam(p));
who.innerHTML=`<button class="x" aria-label="${T('Close')}">&times;</button><header${fc?'':' class="bare"'}>${fc?`<div class="av" aria-hidden="true"><svg viewBox="${fc[3]-fc[5]} ${fc[4]-fc[5]} ${2*fc[5]} ${2*fc[5]}"><image href="${pic(fc[0]).src}" width="${fc[1]}" height="${fc[2]}"/></svg></div>`:''}<div><h3>${nam(p)}</h3><p>${way?T(relOf(way))+' '+T(WORDS.of)+', ':''}${p.l||T(p.y)}</p><p ${lang==='en'?'lang="he" dir="rtl" style="text-align:left"':'lang="en" dir="ltr" style="text-align:right"'}>${lang==='en'?p.h:p.n}</p></div></header><button class="go">${T('Show in tree')}</button><div class="chips look">${UP[id]?.some(Boolean)?`<button data-eye="${id}" data-dir="up">${T('Ancestors')}</button>`:''}${kids(id).length?`<button data-eye="${id}" data-dir="down">${T('Descendants')}</button>`:''}<button data-me="${id}">${T('Uncles, aunts and cousins')}</button></div><div class="seg" role="group" aria-label="${T('Parts of the card')}">${[['story','Story'],['family','Family'],['sources','Sources'],['notes','Notes']].map(([k,t])=>`<button data-tab="${k}">${T(t)}</button>`).join('')}</div>${Object.entries(S).map(([k,x])=>`<div data-part="${k}">${x}</div>`).join('')}`;
light(lineOf(id));say(null);who.hidden=false;document.body.classList.add('open');who.scrollTop=0;pick(tab)};
const pick=t=>{tab=t;$('who').querySelectorAll('[data-tab]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.tab===t));$('who').querySelectorAll('[data-part]').forEach(d=>d.hidden=d.dataset.part!==t)};
const close=()=>{$('who').hidden=true;document.body.classList.remove('open');document.querySelectorAll('.p,.w').forEach(b=>b.setAttribute('aria-pressed',false));const e=from&&mark(from);if(e)e.focus({preventScroll:true});cur=null;light(null)};
// the fan first, then the open branch, then any branch. Not the cards of #chain
const mark=id=>[`#tree .w`,`#kin [data-tree]:not([hidden]) .p`,`#kin .p`].reduce((e,s)=>e||document.querySelector(`${s}[data-id="${id}"]`),null);
const centre=id=>{const e=mark(id),w=$('wrap');if(!e||!w.contains(e))return;const a=e.getBoundingClientRect(),b=w.getBoundingClientRect();w.scrollBy({left:a.x+a.width/2-b.x-b.width/2,top:a.y+a.height/2-b.y-b.height/2})};
const zoomTo=z=>{const w=$('wrap'),x=(w.scrollLeft+(lang==='he'?-1:1)*w.clientWidth/2)/w.scrollWidth,y=(w.scrollTop+w.clientHeight/2)/w.scrollHeight;zoom=Math.min(3.4,Math.max(Math.min(1,w.clientWidth/940),z));tree.style.cssText=Math.abs(zoom-1)>.01?`width:${Math.max(1,zoom)*100}%;min-width:${940*zoom}px`:'';w.scrollLeft=x*w.scrollWidth-(lang==='he'?-1:1)*w.clientWidth/2;w.scrollTop=y*w.scrollHeight-w.clientHeight/2};
const pickPerson=(id,focus=1)=>{if($('who').hidden)from=id;tab='story';show(id);reveal(id);centre(id);if(focus)$('who').querySelector('.x').focus({preventScroll:true})};
tree.addEventListener('click',e=>{const b=e.target.closest('.w');if(b)pickPerson(b.dataset.id)});
tree.addEventListener('keydown',e=>{const b=e.target.closest('.w');if(b&&(e.key==='Enter'||e.key===' ')){e.preventDefault();pickPerson(b.dataset.id)}});
$('branches').addEventListener('click',e=>{const b=e.target.closest('.p');if(b)pickPerson(b.dataset.id)});
$('who').addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;if(b.matches('.x'))close();else if(b.dataset.step||b.dataset.dir||b.dataset.me)return;else if(b.dataset.tab)pick(b.dataset.tab);else if(b.dataset.go)pickPerson(b.dataset.go);
else if(b.dataset.pic){const f=pic(PIC[cur][b.dataset.pic]).closest('figure');close();f.scrollIntoView({block:'center'})}
else{const id=cur,m=mark(id);if(innerWidth<=760){from=id;close();m?.setAttribute('aria-pressed',true);light(lineOf(id))}if(!m)return;if(m.matches('.w')){$('wrap').scrollIntoView({block:'nearest'});if(zoom<1.5)zoomTo(1.8);centre(id)}else m.scrollIntoView({block:'center'})}});
addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('who').hidden)close()});
document.querySelector('.zoom').addEventListener('click',e=>{const z=e.target.dataset.z;if(z){zoomTo(zoom*z);if(cur)centre(cur)}});
{const n=document.querySelector('.pill');if(tree.compareDocumentPosition(n)&4)document.body.prepend(n)} // an older page.html has it last
document.querySelector('.pill').addEventListener('click',()=>{if(!$('who').hidden){from=null;close()}});
{const L=[...document.querySelectorAll('.pill a')],o=new IntersectionObserver(v=>v.forEach(x=>{if(x.isIntersecting)L.forEach(a=>a.toggleAttribute('aria-current',a.hash==='#'+x.target.id))}),{rootMargin:'-45% 0px -50%'});L.forEach(a=>o.observe(document.querySelector(a.hash)))}
// The list of events is long, so it is drawn when it is opened
const drawTime=()=>{const box=$('tl'),d=box.closest('details'),fill=()=>{box.innerHTML=EV.map(([a,b,s,k])=>`<li><b>${T(a)}</b><div>${T(b)}<small>${T(s)}</small></div><span>${tag(k)}</span></li>`).join('');markTime()};
if(d&&!d.open){box.innerHTML='';if(lang==='he')EV.forEach(e=>e.slice(0,3).forEach(T));d.ontoggle=()=>{if(d.open&&!box.firstChild)fill()}}else fill()};
const markTime=()=>document.querySelectorAll('#tl li').forEach((l,i)=>{const r=yrs(EV[i][0]);l.classList.toggle('now',year!==null&&year>=r[0]&&year<=r[r.length-1])});
// A move from one country to another: the two flags of that time, in the reading direction
const MOVES=F.moves||{},FLAGS=F.flags||{},flag=(c,x='')=>`<svg class="flag" ${x} viewBox="0 0 24 16" aria-hidden="true">${FLAGS[c][1]}<path class="rim" d="M0 0h24v16H0z"/></svg>`;
const moveArt=([a,b,,k])=>{const s=lang==='he'?-1:1,at=x=>`x="${s*x-15}" y="-10" width="30" height="20"`;return`<g class="mv ${k}">${flag(a,at(-23))}<path class="to" d="M${-4*s} 0h${7*s}m${-3*s} -3l${3*s} 3l${-3*s} 3"/>${flag(b,at(23))}</g>`};
const moveFact=([a,b,y,k])=>{const side=(c,x='')=>`<span>${flag(c)} ${T(FLAGS[c][0])}${x}</span>`;return`<div class="fact"><b>${T('Move to another country')}</b><div class="moved">${side(a)}<span>${lang==='he'?'←':'→'}</span>${side(b,y?`, ${T(y)}`:'')} ${tag(k)}</div></div>`};
P.forEach(p=>{if(MOVES[p.id])p.mv=()=>moveArt(MOVES[p.id])});

// One selected person, one centre and one year drive the fan, the chart of relatives, the lifelines and the map.
const GR=F.grades||{},WORLD=F.world||{land:'',b:''},calm=matchMedia('(prefers-reduced-motion:reduce)').matches,NOW=new Date().getFullYear(),OLD=110;
let year=null,lens='side',timer=0,branch=0,trip=-1,stop=0,spot='',roam=0,pair=F.pair||[P[P.length-1].id,START[0]],first=1,eye='c',dir='up',me=START[0],scope='line',order='family';
const short=p=>nam(p).replace(/ \(.*?\)/g,''),yrs=s=>(s.match(/\b(1[5-9]|20)\d\d\b/g)||[]).map(Number),clip=(v,a,b)=>Math.min(b,Math.max(a,v));
const attr=s=>s.replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;');
const ICON={play:'<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 2l13 8-13 8z"/></svg>',stop:'<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 3h4v14H4zM12 3h4v14h-4z"/></svg>'};
const kids=once(id=>uniq(ownOf(id).flatMap(f=>f[2]))),wed=once(id=>uniq(ownOf(id).flatMap(f=>[f[0],f[1]])).filter(i=>i!==id));
// The first year of the time line: the decade of the earliest date, and 1830 at the latest
const Y0=F.from||Math.floor(EV.map(e=>e[0]).concat(P.flatMap(p=>p.f.filter(f=>f[0]==='Birth'||f[0]==='Death').map(f=>f[1]))).reduce((a,t)=>Math.min(a,...yrs(t)),1830)/10)*10;

// Lifespans come from the Birth and Death facts of each person, so there is no second list of dates.
// With no date of death, a person is presumed dead 110 years after the birth. With no date of birth, the ages of the children give the latest possible year.
const birthOf=p=>{const f=p.f.find(f=>f[0]==='Birth'&&yrs(f[1]).length);return f&&{y:yrs(f[1])[0],sure:!/not certain/.test(f[1])}};
// shortcut: a parent is at least 14 years older than a child. A higher age finds more people, and is less sure
const latest=once(id=>{const b=birthOf($p(id));return b?(b.sure?b.y:Infinity):Math.min(Infinity,...kids(id).map(k=>latest(k)-14))});
const span=once(p=>{const get=k=>p.f.filter(f=>f[0]===k&&yrs(f[1]).length),B=get('Birth'),D=get('Death'),b=B[0]&&yrs(B[0][1])[0],d=D[0]&&yrs(D[0][1])[0],dead=p.f.some(f=>f[0]==='Death');
const rough=(L,y)=>!L[0]||L[0][2]==='g'||/^(About|Before|Possibly|Probably)/.test(L[0][1])||L.some(f=>yrs(f[1])[0]!==y);
return{b,d,rb:rough(B,b),rd:rough(D,d),before:!!D[0]&&/^Before/.test(D[0][1]),live:b>=1936&&!dead,end:dead?Infinity:latest(p.id)+OLD,seen:Math.max(b||0,...p.f.filter(f=>LIFE.has(f[0])&&!/Death|Burial/.test(f[0])).flatMap(f=>yrs(f[1])))}});
const presumed=p=>span(p).end<NOW;
const stateOf=(p,y)=>{const s=span(p);if(!s.d&&y>s.end)return'past';if(!s.b&&!s.d)return'na';if(!s.b&&y<s.d-OLD)return'no';if(s.b&&y<s.b)return'no';if(s.d&&y>s.d)return'past';
return!s.b||(!s.live&&(!s.d||s.before)&&y>s.seen)?'maybe':'on'};

// Each person belongs to the family line of the nearest ancestor of the start, and the line gives the colour
const above=reach(i=>(UP[i]||NONE).filter(Boolean));
const hook=once(id=>{let q=[id];const seen=new Set;while(q.length){const h=q.filter(i=>pathOf(i));if(h.length)return h;q.forEach(i=>seen.add(i));q=q.flatMap(i=>bornIn(i).flatMap(f=>[f[0],f[1]])).filter(i=>i&&!seen.has(i))}return[]});
const LINE=Object.fromEntries(START.map((i,n)=>[i,[UP.c[n],...UP.c].find(x=>Q[x])]));(function go(id,k){(UP[id]||[]).forEach(c=>{if(c){LINE[c]=Q[c]?c:k;go(c,LINE[c])}})})('c','');
const ANC=new Set(Object.keys(LINE));const LOOSE=F.loose?.ids||[];LOOSE.forEach(i=>LINE[i]=F.loose.of);
P.forEach(({id})=>{if(LINE[id])return;const h=hook(id);LINE[id]=h.length>1?LINE[kids(h[0]).find(k=>ANC.has(k)&&h.every(x=>UP[k]?.includes(x)))]:LINE[h[0]]});P.forEach(({id})=>LINE[id]||=wed(id).map(i=>LINE[i]).find(Boolean));
const colOf=id=>Q[LINE[id]]||'#66757f';
const inkOn=h=>{const[r,g,b]=[1,3,5].map(i=>(parseInt(h.slice(i,i+2),16)/255)**2.2);return .21*r+.72*g+.07*b>.2?'#10151f':'#fff'};
const RING={up:['Parents','Grandparents','Great-grandparents'],down:['Children','Grandchildren','Great-grandchildren']},GONE='Presumed dead. More than 110 years have passed since the birth, and no date of death is known.';
document.body.insertAdjacentHTML('beforeend',`<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>${Object.entries(FACE).map(([i,f])=>`<image id="face-${i}" href="${pic(f[0]).src}" width="${f[1]}" height="${f[2]}"/>`).join('')}</defs></svg><div id="tip" aria-hidden="true" hidden></div>`);
// a face from a photo, or a dot in the colour of the family line
const av=(id,c='')=>{const f=FACE[id];return`<span class="fc ${f?c:'dot'}" style="--q:${colOf(id)}" aria-hidden="true">${f?`<svg viewBox="${f[3]-f[5]} ${f[4]-f[5]} ${2*f[5]} ${2*f[5]}"><use href="#face-${id}"/></svg>`:''}</span>`};

// The chain from the person in the middle of the fan to a person in it, one parent link at a time
const root=()=>eye==='c'?START[0]:eye,twin=i=>eye==='c'&&START[1]===i;
const chain=id=>{const w=dir==='down'?climb(id).get(root()):climb(twin(id)?id:root()).get(id);return w&&w.length>1?w:null};
const linkOf=id=>{const w=chain(id);return w?(dir==='down'?[w[0],w[1]]:[w[w.length-2],id]):null};
const below=reach(kids);
const lineOf=id=>{if(!id)return null;if(eye==='c'){const h=hook(id);return h.length?new Set([...h.flatMap(i=>pathOf(i).map(x=>x[0])),...(pathOf(id)?above(id):[]),...START]):null}
const w=chain(id);return w?new Set([...w,...(dir==='down'?[...below(id),...wed(root())]:above(id))]):null};
const light=set=>{tree.classList.toggle('lit',!!set);tree.querySelectorAll('.w').forEach(w=>w.classList.toggle('hot',!!set&&set.has(w.dataset.id)))};
// A line is only as sure as its weakest link
const sure=id=>{const w=chain(id);return w?w.slice(1).reduce((a,x,i)=>{const g=GR[w[i]]?.[x]||'g';return'dfg'.indexOf(g)>'dfg'.indexOf(a)?g:a},'d'):''};

// The line of text below the fan
const pairName=id=>[id,...wed(id).slice(0,1)].map(i=>short($p(i))).join(' + ');
const say=id=>{let h;const p=id&&$p(id);
if(p){const w=dir==='up'&&pathOf(id,eye),l=linkOf(id),c=l&&(dir==='down'?l[1]:l[0]),g=l&&GR[l[0]]?.[l[1]],s=span(p),age=year!==null&&s.b&&['on','maybe'].includes(stateOf(p,year));
h=`<b>${short(p)}</b><span>${w?T(relOf(w)):T(p.y)}${p.l?', <bdi>'+p.l+'</bdi>':''}</span>${age?`<span>${T('Age in that year:')} ${s.rb?ABOUT():''}${year-s.b}</span>`:''}${g?`<span>${T('The link to')} ${short($p(c))}: ${tag(g)}</span>`:''}`}
else if(year!==null){const L=tale(year);h=L.length?`<b>${T(L[L.length-1][0])}</b><span>${T(L[L.length-1][1])}</span>`:`<span>${T('No event before this year.')}</span>`}
else h=eye==='c'?`<span>${T('Select a name to see its line and its card.')} ${T('Press play to see who was alive in each year.')}</span>`:`<b>${dir==='down'?pairName(eye):short($p(eye))}</b><span>${T(dir==='down'?'Descendants in the tree:':'Ancestors in the tree:')} ${uniq(dir==='down'?below(eye):above(eye)).length}</span>`;
document.querySelector('.say').innerHTML=h};

// Four ways to colour the fan. Each uses only facts of the cards, and grey means that the fact is missing
const LAND=F.lands||[];
const from_=p=>{for(const k of['Birth','Birthplace','Origin','Place','Immigration'])for(const f of p.f)if(f[0]===k){const r=LAND.find(r=>r[1].test(f[1]));if(r)return{r,g:f[2]==='g'}}};
const AGE=[[1850,'Before 1850','#1d2568'],[1900,'1850 – 1899','#3f4fc4'],[1925,'1900 – 1924','#7f8ce2'],[1950,'1925 – 1949','#b3bcf1'],[9999,'1950 and later','#dde2fb']];
const age_=p=>{const f=p.f.find(f=>f[0]==='Birth'&&yrs(f[1]).length);return f&&{r:AGE.find(a=>yrs(f[1])[0]<a[0]),g:f[2]==='g'}};
const tint=p=>lens==='from'?from_(p):lens==='when'?age_(p):null;
const paint=()=>{tree.classList.toggle('timed',year!==null);tree.classList.toggle('proof',lens==='proof');tree.classList.toggle('lens',lens==='from'||lens==='when');
tree.querySelectorAll('.w').forEach(w=>{const i=w.dataset.id,p=$p(i),x=tint(p),c=x?.r[2];w.classList.toggle('maybe',!!x?.g);w.dataset.s=year===null?'':stateOf(p,year);w.dataset.g=sure(i);w.style.setProperty('--t',inkOn(w.style.getPropertyValue('--q').trim()));
w.style.setProperty('--lf',c||'light-dark(#e3e7ea,#2b3b47)');w.style.setProperty('--lt',c?inkOn(c):'var(--soft)')});
document.querySelectorAll('[data-lens]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.lens===lens));
const has=f=>[...tree.querySelectorAll('.w')].map(w=>{const x=f($p(w.dataset.id));return x?.r||x}),dot=(c,t)=>`<span><i style="background:${c}"></i>${T(t)}</span>`,none=dot('light-dark(#cfd6db,#4a5b68)','Not known')+`<span><i class="dash"></i>${T('Dashed line: a guess')}</span>`;
$('legend').innerHTML=(lens==='proof'?['d','f','g'].map(tag).join(''):lens==='from'?LAND.filter(r=>has(from_).includes(r)).map(r=>dot(r[2],r[0])).join('')+none+`<em>${T('Where the person was born, or the first place that we know.')}</em>`:lens==='when'?AGE.filter(a=>has(age_).includes(a)).map(a=>dot(a[2],a[1])).join('')+none+`<em>${T('Year of birth.')}</em>`:dir==='down'?`<em>${T('Each child has a colour, and the colour goes on to the children and grandchildren.')}</em>`:GROUP.filter(([k])=>has(p=>LINE[p.id]).includes(k)&&![...UP.c,'c'].includes(k)).map(([k,t])=>dot(Q[k],t)).join(''))+(tree.querySelector('.mv')?`<em>${T('Two flags: a move to another country, with the flags of that time.')}</em>${[...new Set([...tree.querySelectorAll('.mv')].flatMap(m=>MOVES[m.closest('.w').dataset.id].slice(0,2)))].map(c=>`<span>${flag(c)} ${T(FLAGS[c][0])}</span>`).join('')}`:'')};

// Who is in the middle: any person, with the ancestors above or the descendants
const setEye=(id,d=dir)=>{if(START.includes(id)&&d==='up')id='c';const ok=d==='up'?id==='c'||UP[id]?.some(Boolean):id!=='c'&&kids(id).length;
if(ok)me=id==='c'?START[0]:id;eye=ok?id:d==='up'?'c':EYES.down[0];dir=d;drawTree();bloom();drawTools();zoomTo(1);const w=$('wrap');w.scrollLeft=(w.scrollWidth-w.clientWidth)*(lang==='he'?-.5:.5);paint();light(lineOf(cur));say(null);drawCircle()};
const bloom=()=>{tree.classList.remove('new');tree.getBoundingClientRect();tree.classList.add('new');setTimeout(()=>tree.classList.remove('new'),1500)};
const byName=L=>[...L].sort((a,b)=>nam(a).localeCompare(nam(b),lang));
// the people offered first as the middle of the fan
const EYES=F.eyes||{up:['c',...LINES.map(l=>l[0]).filter(i=>UP[i]?.some(Boolean))],down:P.map(p=>p.id).filter(i=>kids(i).length&&!UP[i]?.some(Boolean)).sort((a,b)=>below(b).length-below(a).length).slice(0,6)};
const drawTools=()=>{const seg=(k,v,L)=>`<div class="seg ${k}" role="group" aria-label="${T(L[0])}">${k==='lens'?`<b>${T(L[0])}</b>`:''}${L.slice(1).map(([x,t])=>`<button data-${k}="${x}" aria-pressed="${x===v}">${T(t)}</button>`).join('')}</div>`;
const face=EYES[dir],can=byName(P.filter(p=>dir==='up'?UP[p.id]?.some(Boolean)&&!START.includes(p.id):kids(p.id).length));
$('tools').innerHTML=`<input class="find" type="search" list="people" autocomplete="off" aria-label="${T('Find a person')}" placeholder="${T('Find a person')}"><datalist id="people">${P.map(p=>`<option value="${nam(p)}, ${T(p.y)}">`).join('')}</datalist>${seg('dir',dir,['Direction of the fan',['up','Ancestors'],['down','Descendants']])}${seg('lens',lens,['Colours of the fan',['side','Family lines'],['proof','How sure we are'],['from','Places'],['when','Years of birth']])}
<div class="eyes" role="group" aria-label="${T('In the middle')}"><b>${T('In the middle')}</b>${face.map(i=>`<button data-eye="${i}" aria-pressed="${i===eye}">${i==='c'?START.map(x=>av(x)).join(''):av(i)}<span>${i==='c'?T(WORDS.both):dir==='down'?pairName(i).split(' + ').map(x=>x.split(' ')[0]).join(' + '):veiled(i)&&place(i)?T(place(i)):short($p(i)).split(' ')[0]}</span></button>`).join('')}<select data-pick="eye" aria-label="${T('Another person')}"><option value="">${T('Another person')}</option>${can.map(p=>`<option value="${p.id}"${p.id===eye&&!face.includes(eye)?' selected':''}>${nam(p)}, ${T(p.y)}</option>`).join('')}</select></div>`};

// The chart of relatives: a column for each line, a row for each generation
const NAME={'1,1':'Brothers and sisters','1,2':'Nephews and nieces','1,3':'Grandchildren of brothers and sisters','2,1':'Uncles and aunts','2,2':'First cousins','2,3':'Children of first cousins','2,4':'Grandchildren of first cousins','3,1':'Brothers and sisters of the grandparents','3,2':'First cousins of the parents','3,3':'Second cousins','3,4':'Children of second cousins','4,1':'Brothers and sisters of the great-grandparents','4,2':'First cousins of the grandparents','4,3':'Second cousins of the parents','4,4':'Third cousins'},
FAR='More distant relatives',UPN=['','Parents','Grandparents','Great-grandparents','Earlier generations'],DNN=['','Children','Grandchildren','Great-grandchildren','Later generations'];
let group='',kin=new Map;
const openGroup=k=>{const box=$('kinchart'),K=[...box.querySelectorAll('[data-kc]')],b=K.find(b=>b.dataset.kc===k)||K.find(b=>b.dataset.kc.startsWith('2,2,'))||K[0];K.forEach(x=>x.setAttribute('aria-expanded',x===b));box.querySelectorAll('.kp').forEach(p=>{p.hidden=p.dataset.k!==b?.dataset.kc;const f=!p.hidden&&kin.get(p.dataset.k);if(f&&!p.dataset.full){p.dataset.full=1;p.querySelector('div').innerHTML=f()}})};
const drawCircle=()=>{const C=new Map;let n=0;P.forEach(p=>{if(p.id===me)return;const r=relate(me,p.id);if(!r||r.top<0)return;n++;const u=r.top,d=r.ids.length-1-u,side=u>1&&d?UP[me].indexOf(r.ids[1]):-1,g=clip(u-d,-4,4),k=[side,side<0?0:Math.min(u,5),g,d?u:0,Math.min(d,5)].join(),c=C.get(k)||{side,u,d,g,ids:[]};c.ids.push(p.id);C.set(k,c)});
const L=[...C.values()],col=s=>[...new Set(L.filter(c=>c.side===s).map(c=>c.u))].sort((a,b)=>a-b),A=col(0).reverse(),B=col(1),G=[...new Set([0,...L.map(c=>c.g)])].sort((a,b)=>b-a),mid=A.length+1;
const face=(i,small,direct)=>`<div class="k1"><button class="k" data-id="${i}" data-go="${i}">${small?'':av(i)}<span><b>${short($p(i))}</b><small>${T($p(i).y)}</small></span></button>${(direct?[]:wed(i)).map(w=>`<button class="k2" data-go="${w}">+ ${short($p(w))}</button>`).join('')}</div>`;
const key=c=>[c.u,c.d,c.side].join(),name=c=>T(c.side<0&&!c.d?UPN[c.g]:!c.u?DNN[-c.g]:NAME[[c.u,c.d]]||FAR),by=c=>c.side<0?'':`<small>${T('Through')} ${short($p(UP[me][c.side]))}</small>`;
const box=c=>{const dist=c.side<0?0:c.side?B.indexOf(c.u)+1:A.length-A.indexOf(c.u);
return`<button data-kc="${key(c)}" class="kc${c.side<0?'':c.d>1?' down':' out'}${c.side?'':' dad'}" style="--q:${c.side<0?'var(--line)':colOf(UP[me][c.side])};--n:${dist};--o:${c.u+c.d}"><b>${name(c)} <span>${c.ids.length}</span></b>${by(c)}</button>`};
kin=new Map(L.map(c=>[key(c),()=>c.ids.map(i=>face(i,0,c.side<0&&!c.d)).join('')]));
const people=c=>`<section class="kp" data-k="${key(c)}" style="--q:${c.side<0?'var(--line)':colOf(UP[me][c.side])}" hidden><h3>${name(c)} <span>${c.ids.length}</span></h3>${by(c)}<div></div>${Math.abs(c.g)>3&&c.side<0?`<button class="btn" data-eye="${me}" data-dir="${c.g>0?'up':'down'}">${T('Show in the fan')}</button>`:''}</section>`;
const loose=!!F.loose&&!LOOSE.includes(me)&&((relate(me,F.loose.of)?.top??-1)>=0||me===F.loose.of);
const cell=(x,y,h,o)=>`<div class="kd" style="grid-column:${x};grid-row:${y};order:${o}">${h}</div>`;
$('kinchart').innerHTML=`<div class="eyes"><label>${T('Start from')} <select data-pick="me">${byName(P).map(p=>`<option value="${p.id}"${p.id===me?' selected':''}>${nam(p)}, ${T(p.y)}</option>`).join('')}</select></label>${(F.circle||[...START,...UP.c.filter(Boolean)]).map(i=>`<button data-me="${i}" aria-pressed="${i===me}">${av(i)}<span>${short($p(i)).split(' ')[0]}</span></button>`).join('')}<em>${T('Blood relatives in the tree:')} ${n}</em></div>
<div class="ks" style="--cols:${A.map(()=>'minmax(0,1fr) ').join('')}minmax(0,1.25fr)${B.map(()=>' minmax(0,1fr)').join('')}">${G.map((g,y)=>{const at=(s,u)=>L.filter(c=>c.g===g&&c.side===s&&(s<0||c.u===u)).sort((a,b)=>a.d-b.d);
const M=at(-1),m=(g?'':`<div class="kc me" style="--q:${colOf(me)};--t:${inkOn(colOf(me))}"><b>${short($p(me))}</b></div>`)+M.map(box).join('');
return[...A.map((u,x)=>[0,u,x+1]),...B.map((u,x)=>[1,u,mid+x+1])].map(([s,u,x])=>{const c=at(s,u);return c.length?cell(x,y+1,c.map(box).join(''),c[0].u+c[0].d):''}).join('')+(m?cell(mid,y+1,m,g?Math.min(...M.map(c=>c.u+c.d)):0):'')}).join('')}</div>${loose?`<button data-kc="loose" class="kc loose" style="--q:var(--line)"><b>${T(F.loose.title)} <span>${LOOSE.length}</span></b></button>`:''}${L.map(people).join('')}${loose?`<section class="kp loose" data-k="loose" style="--q:var(--line)" hidden><h3>${T(F.loose.title)} <span>${LOOSE.length}</span></h3><div>${LOOSE.map(i=>face(i,0,1)).join('')}</div></section>`:''}${L.length?'':`<p>${T('The tree does not show relatives of this person yet.')}</p>`}`;openGroup(group)};

// One year for the whole page
const tale=y=>{const L=EV.filter(e=>yrs(e[0])[0]<=y),m=Math.max(...L.map(e=>yrs(e[0])[0]));return L.filter(e=>yrs(e[0])[0]===m)};
const uniqNum=a=>[...new Set(a)].sort((x,y)=>x-y),STEPS=uniqNum(EV.flatMap(e=>yrs(e[0]).slice(0,1)));
const setYear=y=>{year=y;paint();say(null);
document.querySelectorAll('.yb').forEach(b=>{const i=b.querySelector('input');i.value=y??NOW;i.setAttribute('aria-valuetext',y??T('All years'));b.querySelector('output').textContent=y??'';b.querySelector('.all').disabled=y===null});
document.querySelectorAll('.yk').forEach(k=>k.hidden=y===null);yearLife();if(trip<0)drawWays();markTime()};
const halt=()=>{clearInterval(timer);timer=0;document.querySelectorAll('.play').forEach(b=>{b.innerHTML=ICON.play;b.setAttribute('aria-label',T('Play the years'))})};
const play=()=>{if(timer)return halt();const step=()=>{const n=STEPS.find(y=>y>(year??0));if(!n)return halt();setYear(n)};
if(year===null||year>=STEPS[STEPS.length-1])year=null;step();timer=setInterval(step,2600);document.querySelectorAll('.play').forEach(b=>{b.innerHTML=ICON.stop;b.setAttribute('aria-label',T('Stop'))})};

// Brothers, sisters and cousins, drawn as branches: a title and the people at the top
const BR=F.branches||LINES.filter(([i])=>kids(i).length&&!UP.c.includes(i)).map(([i,t])=>[t,[i]]);
const HEAD=new Set([...BR.map(b=>b[1][0]),...(F.heads||[])]);
const card=(id,c='')=>`<button class="p${c}" data-id="${id}" aria-pressed="false"><b>${nam($p(id))}</b><small>${T($p(id).y)}</small></button>`;
const grow=(id,top)=>{const F=top||!HEAD.has(id)?ownOf(id):[];if(!F.length)return`<li><div class="pair">${card(id)}</div></li>`;
return F.map(f=>{const o=f[0]===id?f[1]:f[0];return`<li><div class="pair">${card(id)}${o&&$p(o)?card(o,' wed'):''}</div><ul>${f[2].filter($p).map(k=>grow(k)).join('')}</ul></li>`}).join('')};
const drawKin=()=>$('kin').innerHTML=`<div class="tabs" role="group" aria-label="${T('Branches')}">${BR.map(([t],i)=>`<button data-br="${i}">${T(t)}</button>`).join('')}</div>`+BR.map(([,r],i)=>`<ul class="grow" data-tree="${i}">${r.map(x=>grow(x,1)).join('')}</ul>`).join('');
const openBr=i=>{branch=+i;$('kin').querySelectorAll('[data-br]').forEach(b=>b.setAttribute('aria-pressed',+b.dataset.br===branch));$('kin').querySelectorAll('[data-tree]').forEach(t=>t.hidden=+t.dataset.tree!==branch)};
const reveal=id=>{const m=mark(id)?.closest('#kin [data-tree]');if(m&&m.hidden)openBr(m.dataset.tree)};

// How two people are related: the nearest shared ancestor, or the shortest way through a marriage
const KIN={'0,1':'Parent and child','0,2':'Grandparent and grandchild','1,1':'Brothers or sisters','1,2':'Uncle or aunt, and nephew or niece','1,3':'Brother or sister of a grandparent','2,2':'First cousins','2,3':'First cousin of a parent','3,3':'Second cousins'};
const parentsOf=once(i=>bornIn(i).flatMap(f=>[f[0],f[1]]).filter(x=>x&&$p(x)));
const climb=once(id=>{const m=new Map([[id,[id]]]);for(const[i,w]of m)for(const x of parentsOf(i))if(!m.has(x))m.set(x,[...w,x]);return m});
const rank=once(id=>new Map([...climb(id).keys()].map((k,n)=>[k,n])));
const relate=(a,b)=>{const A=climb(a),B=climb(b),R=rank(a);let best=null;for(const[i,down]of B){const up=A.get(i),n=up&&up.length+down.length;if(up&&(!best||n<best.n||(n===best.n&&R.get(i)<best.r)))best={n,r:R.get(i),up,down}}
if(best){const u=best.up.length-1,d=best.down.length-1,k=[u,d].sort((x,y)=>x-y).join(),half=u===1&&d===1&&parentsOf(a).length>1&&parentsOf(b).length>1&&parentsOf(a).filter(x=>parentsOf(b).includes(x)).length<2;
return{t:half?'Half-brothers or half-sisters':KIN[k]||(!u||!d?'Direct line':'Related by blood'),top:u,ids:[...best.up,...best.down.slice(0,-1).reverse()]}}
const m=new Map([[a,[a]]]);for(const[i,w]of m){if(i===b)return{t:w.length===2?'Husband and wife':'Related through a marriage',top:-1,ids:w};
for(const x of[...parentsOf(i),...ownOf(i).flatMap(f=>[f[0],f[1],...f[2]])])if(x&&$p(x)&&!m.has(x))m.set(x,[...w,x])
for(const p of parentsOf(i))for(const x of kids(p))if(!m.has(x))m.set(x,[...w,p,x])}return null};
// A parent, a child, a brother or sister, and a marriage are one degree each. So up to a shared parent and down again is one step, not two
const degree=ids=>ids.slice(1).filter((x,i)=>!(i&&parentsOf(ids[i-1]).includes(ids[i])&&parentsOf(x).includes(ids[i]))).length;
const drawPair=()=>{const[a,b]=pair,r=a!==b&&relate(a,b),box=$('chain');if(!r){box.innerHTML=`<p style="margin-top:16px">${T(a===b?'Select two different people.':'The tree does not show a link between them yet.')}</p>`;return}
let h=0;const L=[0],E=[];r.ids.slice(1).forEach((x,i)=>{const y=r.ids[i],up=parentsOf(y).includes(x),dn=parentsOf(x).includes(y);h+=up?1:dn?-1:0;L.push(h);E.push(up?['child of',GR[y]?.[x]]:dn?['parent of',GR[x]?.[y]]:['married to'])});const lo=Math.min(...L),hi=Math.max(...L)-lo;
box.innerHTML=`<p class="verdict">${T(r.t)}</p><p class="deg"><b>${T('Degree of relation:')} ${degree(r.ids)}</b> <small>${T('A parent, a child, a brother or sister, or a marriage is one degree.')}</small></p><ol class="chain" style="--top:${hi}">${r.ids.map((x,i)=>`<li style="--h:${L[i]-lo};--n:${i}">${i?`<span>${T(E[i-1][0])}${E[i-1][1]==='g'?'<br>'+tag('g'):''}</span>`:''}${card(x,i===r.top?' top':'')}</li>`).join('')}</ol>`};
const drawKinship=()=>{const o=k=>[...P].sort((a,b)=>nam(a).localeCompare(nam(b),lang)).map(p=>`<option value="${p.id}"${p.id===k?' selected':''}>${nam(p)}, ${T(p.y)}</option>`).join('');
[...Object.values(KIN),'Half-brothers or half-sisters','Direct line','Related by blood','Husband and wife','Related through a marriage','Select two different people.','The tree does not show a link between them yet.','parent of','child of','married to'].forEach(T);
$('kinship').innerHTML=`<div>${pair.map((k,i)=>`<select data-pair="${i}" aria-label="${T(i?'Second person':'First person')}">${o(k)}</select>`).join('')}</div><div id="chain"></div>`;drawPair()};

// Lifelines: how many were alive, then a bar for each life
const pos=y=>clip((y-Y0)/(NOW-Y0)*100,0,100);
const TICK=NOW-Y0>300?50:25,TICKS=[];for(let y=Math.floor(Y0/TICK+1)*TICK;y<NOW-9;y+=TICK)TICKS.push(y);
const EVOF=new Map;EV.forEach(e=>yrs(e[0]).length&&(e[4]||[]).forEach(i=>put(EVOF,i,e)));
const GROUP=[...LINES.map(([i,t])=>[i,t]),['c',WORDS.both]],grp=i=>START.includes(i)?'c':LINE[i];
const dated=()=>P.map(p=>p.id).filter(i=>{const s=span($p(i));return(s.b||s.d)&&(scope==='all'||ANC.has(i))});
const KIND=[['b',/born/,'Birth','<circle class="f" cx="8" cy="8" r="5"/>'],['m',/marry/,'Wedding','<circle class="o" cx="5.5" cy="8" r="3.6"/><circle class="o" cx="10.5" cy="8" r="3.6"/>'],['d',/dies|killed|lost at sea/,'Death','<circle class="o" cx="8" cy="8" r="4.6"/>'],['g',/\bcomes?\b|\bsail|arrive|goes to/,'Journey','<path d="M8 2.5L14 13H2z"/>'],['s',/./,'Other event','<path d="M8 2l6 6-6 6-6-6z"/>']];
const WARS=F.eras||[[1914,1918,'First World War'],[1939,1945,'Second World War']],ABOUT=()=>lang==='he'?'כ-':'≈';
const glyph=k=>`<svg viewBox="0 0 16 16" aria-hidden="true">${k[3]}</svg>`;
const hill=ids=>{const Y=[];for(let y=Y0;y<=NOW;y+=2)Y.push(y);const S=ids.map(i=>[grp(i)==='c'?LINE[i]:grp(i),$p(i)]),row=Y.map(y=>S.filter(([,p])=>stateOf(p,y)==='on').map(([k])=>k)),max=Math.max(...row.map(r=>r.length));
let base=Y.map(()=>0);return`<svg class="hill" viewBox="0 0 ${NOW-Y0} ${max}" preserveAspectRatio="none" aria-hidden="true">${GROUP.map(([k])=>{const top=base.map((b,i)=>b+row[i].filter(x=>x===k).length),d=`M${Y.map((y,i)=>`${y-Y0} ${max-top[i]}`).join('L')}L${Y.map((y,i)=>`${y-Y0} ${max-base[i]}`).reverse().join('L')}Z`;base=top;return Q[k]?`<path d="${d}" style="--q:${Q[k]}"/>`:''}).join('')}</svg>`};
const MANY=120;let full=0;
const drawLife=()=>{const all=dated(),far=i=>pathOf(i)?.length??99,ids=full||all.length<=MANY?all:[...all].sort((a,b)=>far(a)-far(b)).slice(0,MANY),by=(a,b)=>(span($p(a)).b||span($p(a)).d-60)-(span($p(b)).b||span($p(b)).d-60),seg=(k,v,L)=>`<div class="seg" role="group" aria-label="${T(L[0])}">${L.slice(1).map(([x,t])=>`<button data-${k}="${x}" aria-pressed="${x===v}">${T(t)}</button>`).join('')}</div>`;
const row=i=>{const p=$p(i),s=span(p),a=s.b?pos(s.b):Math.max(0,pos(s.d)-12),known=s.d&&!s.before?pos(s.d):s.live?100:pos(s.seen||s.b),open=!s.live&&(!s.d||s.before),z=s.d||s.live?pos(s.d||NOW):Math.min(100,known+12),D=new Map;
(EVOF.get(i)||NONE).forEach(e=>{const y=yrs(e[0])[0];D.set(y,[...(D.get(y)||[]),e])});
return`<li data-who="${i}" data-end="${z}" style="--q:${colOf(i)}"><button class="nm" data-go="${i}">${av(i)}<span>${short(p)}<small>${s.b?(s.rb?T('about')+' ':'')+s.b:'?'} – ${s.d?(s.before?T('before')+' ':s.rd?T('about')+' ':'')+s.d:s.live?'':'?'}${presumed(p)?`, ${T('presumed dead')}`:''}</small></span></button><div class="bar"><i style="inset-inline-start:${a}%;width:${Math.max(z-a,.8)}%"><b style="width:${!s.b?0:open?Math.round(clip((known-a)/(z-a||1),0,1)*100):100}%"></b></i><em></em>${[...D].map(([y,E])=>{const t=E.map(e=>`${T(e[0])}: ${T(e[1])}`).join('. '),k=KIND.find(k=>E.some(e=>k[1].test(e[1])));return`<button class="u" data-year="${y}" data-tip="${attr(t)}" aria-label="${attr(t)}" style="inset-inline-start:${pos(y)}%">${glyph(k)}</button>`}).join('')}</div></li>`};
$('life').innerHTML=`<div class="lt">${seg('scope',scope,['Who is shown',['line','Direct ancestors'],['all','Everyone with a date']])}${seg('order',order,['Order of the bars',['family','By family'],['birth','By birth']])}</div><div class="tale" id="story" aria-live="polite"></div>
<div class="lg">${KIND.map(k=>`<span>${glyph(k)} ${T(k[2])}</span>`).join('')}<span class="wars"><i></i> ${WARS.map(w=>T(w[2])).join(', ')}</span><span>${T('The number is the age at death, or the age in the selected year.')}</span></div><div class="plot"><div class="rule" aria-hidden="true">${hill(all)}${WARS.map(([a,b,t])=>`<s style="inset-inline-start:${pos(a)}%;width:${pos(b)-pos(a)}%"><small>${T(t)}</small></s>`).join('')}${TICKS.map(y=>`<span class="${y%(2*TICK)?'half':''}" style="inset-inline-start:${pos(y)}%">${y}</span>`).join('')}<b hidden><em></em></b></div><ol>${order==='birth'?ids.sort(by).map(row).join(''):GROUP.map(([k,t])=>{const L=ids.filter(i=>grp(i)===k).sort(by);return L.length?`<li class="gh" style="--q:${Q[k]||'var(--ink)'}"><h3>${T(t)}</h3></li>${L.map(row).join('')}`:''}).join('')}</ol></div>${ids.length<all.length?`<button class="btn more" data-full="1">${T('Show everyone:')} ${all.length}</button>`:''}`;yearLife()};
const yearLife=()=>{const y=year,c=document.querySelector('.rule b');if(!c)return;c.hidden=y===null;c.style.insetInlineStart=pos(y??NOW)+'%';c.firstChild.textContent=y;let n=0;
document.querySelectorAll('.life li[data-who]').forEach(l=>{const p=$p(l.dataset.who),s=span(p),st=y===null?'':stateOf(p,y),e=l.querySelector('em');n+=st==='on';l.dataset.s=st;
e.textContent=st==='on'&&s.b?(s.rb?ABOUT():'')+(y-s.b):s.b&&s.d&&!s.before&&(st===''||st==='past')?(s.rb||s.rd?ABOUT():'')+(s.d-s.b):'';const x=st==='on'?pos(y):+l.dataset.end;e.classList.toggle('on',st==='on');e.style.insetInlineStart=x+'%';e.classList.toggle('in',x>94)});
document.querySelectorAll('.u').forEach(u=>u.classList.toggle('later',y!==null&&+u.dataset.year>y));
const L=y===null?[]:tale(y),arrow=d=>`<button class="ar" data-tale="${d}" aria-label="${T(d<0?'Event before':'Next event')}"${(d<0?y===null||y<=STEPS[0]:y!==null&&y>=STEPS[STEPS.length-1])?' disabled':''}>${(d<0)===(lang==='he')?'→':'←'}</button>`;
$('story').innerHTML=arrow(-1)+`<div>${L.length?`<b class="yy">${T(L[0][0])}</b>${L.map((e,i)=>`<p>${i&&e[0]!==L[0][0]?`<b>${T(e[0])}</b> `:''}${T(e[1])} ${tag(e[3])}</p>`).join('')}<div class="who">${uniq(L.flatMap(e=>e[4]||[])).map(i=>`<button data-go="${i}">${av(i)}<span>${short($p(i))}</span></button>`).join('')}</div>`:`<p>${T(y===null?'Go through the story of the family, one event at a time. You can also select a mark on a bar.':'No event before this year.')}</p>`}${y===null?'':`<small>${T('Known to be alive in that year, of the people in this chart:')} ${n}</small>`}</div>`+arrow(1)};

// The map: one camera over a coarse world outline, with an optional finer map of one country on top
const KM=900/181,my=a=>Math.log(Math.tan(Math.PI/4+a*Math.PI/360))*180/Math.PI,at=(a,o)=>[(o+84)*KM,(my(60)-my(a))*KM];
const MAP=F.map||{places:{},trips:[]},TRIP=MAP.trips,TC=MAP.colours||HUE,IN=MAP.inset,HUB=IN?.hub[0]||'-',IM=F.inset;
const IS=IN&&KM/IN.scale,[IX,IY]=IN?at(...IN.at):[],iso=([x,y])=>[IX+x*IS,IY+y*IS],isr=k=>!!IN&&k in IN.places;
const PL={...Object.fromEntries(Object.entries(MAP.places).map(([k,[n,a,o]])=>[k,[n,at(a,o)]])),...(IN&&Object.fromEntries(Object.entries(IN.places).map(([k,n])=>[k,[n,iso(IM.P[k])]])))};
if(IN)PL[HUB]=[IN.hub[1],iso(IM.P[IN.hub[2]])];
// names of the lands, at the borders of today. 1 = a sea
const AREA=(MAP.areas||[]).map(([n,a,o,sea])=>[n,at(a,o),sea]);
let cam=null,raf=0;
const when=(S,i)=>yrs(S[i][1])[0]??(/^After/.test(S[i][1])&&i?when(S,i-1):null),seen=(S,i)=>year===null||(when(S,i)??9999)<=year;
// All that happened in one place, from every journey
const atPlace=k=>TRIP.flatMap(([,S])=>S.map((s,i)=>[s,when(S,i),seen(S,i)])).filter(([s])=>s[0]===k&&s[3]).sort((a,b)=>(a[1]??0)-(b[1]??0));
const box=(pts,min,pad=1.6)=>{const g=$('globe'),r=g.clientHeight/g.clientWidth,X=pts.map(p=>p[0]),Y=pts.map(p=>p[1]),w=Math.max(...X)-Math.min(...X),h=Math.max(...Y)-Math.min(...Y);return{x:(Math.max(...X)+Math.min(...X))/2,y:(Math.max(...Y)+Math.min(...Y))/2,w:Math.max(min,w*pad,h*(pad+.1)/r)}};
const frame=()=>{if(trip<0)return spot&&(spot===HUB||isr(spot))?box(Object.keys(PL).filter(isr).map(k=>PL[k][1]),9,1.5):spot?box([PL[spot][1]],70):box(Object.values(PL).map(p=>p[1]),60,1.22);
const S=TRIP[trip][1],s=S[stop],pts=(s[6]?[S[stop-1][0],s[0]]:[s[0]]).map(k=>PL[k][1]);if(Array.isArray(s[6]))pts.push(at(...s[6]));
const slim=$('globe').clientWidth<600?1.3:1,far=Math.hypot(pts[0][0]-pts[pts.length-1][0],pts[0][1]-pts[pts.length-1][1])>30;const f=box(pts,far?60:isr(s[0])?9:MAP.near?.includes(s[0])?26:70),g=$('globe');f.w*=slim;f.y+=f.w*g.clientHeight/g.clientWidth*(slim>1?-.04:.06);return f};
const show2=()=>{const g=$('globe'),W=g.clientWidth,H=g.clientHeight,z=W/cam.w,hh=cam.w*H/W,s=g.querySelector('svg');if(!W)return;s.setAttribute('viewBox',`${cam.x-cam.w/2} ${cam.y-hh/2} ${cam.w} ${hh}`);g.querySelector('.ways').style.setProperty('--px',1/z);
const all=trip<0,now=all?spot:TRIP[trip][1][stop][0],used=all?Object.keys(PL).filter(k=>k===HUB?year===null||Object.keys(PL).some(q=>isr(q)&&atPlace(q).some(e=>e[2])):year===null||atPlace(k).some(e=>e[2])):TRIP[trip][1].map(t=>t[0]),hub=all&&cam.w>42,done=[],xy=([x,y])=>[(x-cam.x)*z+W/2,(y-cam.y)*z+H/2];
[...g.querySelectorAll('.pin')].sort((a,b)=>(b.dataset.pl===now)-(a.dataset.pl===now)||(b.dataset.pl===HUB)-(a.dataset.pl===HUB)||used.includes(b.dataset.pl)-used.includes(a.dataset.pl)||b.dataset.c-a.dataset.c).forEach(p=>{const k=p.dataset.pl,[X,Y]=xy(PL[k][1]),on=used.includes(k);p.style.transform=`translate(${X}px,${Y}px)`;p.hidden=k===HUB?!hub:hub&&isr(k);if(p.hidden)return;
p.classList.toggle('at',k===now);p.classList.toggle('off',!on);const w=p.dataset.w/2,hit=!on||done.some(([a,b,c])=>Math.abs(a-X)<w+c&&Math.abs(b-Y)<27);p.classList.toggle('mute',hit);done.push([X,Y,hit?10:w])});
g.querySelectorAll('.area').forEach((a,i)=>{const[X,Y]=xy(AREA[i][1]),w=a.dataset.w/2;a.style.transform=`translate(${X}px,${Y}px)`;a.classList.toggle('mute',cam.w<26||done.some(([x,y,c])=>Math.abs(x-X)<w+c&&Math.abs(y-16-Y)<30))})};
const glide=(to,fresh=[])=>{cancelAnimationFrame(raf);const from=cam,t0=performance.now(),mv=$('globe').querySelector('.mover'),way=fresh[1];mv.hidden=true;if(!from||calm){cam=to;show2();return}
if(way){mv.innerHTML=(TRIP[trip][1][stop][4]||[]).slice(0,3).map(i=>av(i)).join('');mv.hidden=false}const len=way?way.getTotalLength():0;
const far=Math.hypot(to.x-from.x,to.y-from.y),up=Math.max(from.w,to.w,far*1.2),long=way?2100:1100,tick=t=>{const u=clip((t-t0)/long,0,1),e=u<.5?4*u*u*u:1-(2-2*u)**3/2,arc=Math.sin(Math.PI*e);
cam={x:from.x+(to.x-from.x)*e,y:from.y+(to.y-from.y)*e,w:Math.exp(Math.log(from.w)*(1-e)+Math.log(to.w)*e+Math.max(0,Math.log(up/Math.max(from.w,to.w)))*arc)};show2();
if(way){fresh.forEach(p=>p.setAttribute('stroke-dashoffset',1-e));const p=way.getPointAtLength(len*e),z=$('globe').clientWidth/cam.w;mv.style.transform=`translate(${(p.x-cam.x)*z+$('globe').clientWidth/2}px,${(p.y-cam.y)*z+$('globe').clientHeight/2}px)`}
if(u<1)raf=requestAnimationFrame(tick);else mv.hidden=true};raf=requestAnimationFrame(tick)};
const bend=(S,n)=>{const a=PL[S[n-1][0]][1],b=PL[S[n][0]][1],k=.14+.09*S.slice(0,n).filter((s,i)=>s[6]&&s[0]===S[n][0]&&S[i-1][0]===S[n-1][0]).length,c=Array.isArray(S[n][6])?at(...S[n][6]):[(a[0]+b[0])/2-(b[1]-a[1])*k,(a[1]+b[1])/2+(b[0]-a[0])*k];return`M${a}Q${c} ${b}`};
const people=k=>uniq((k===HUB?Object.keys(PL).filter(isr):[k]).flatMap(q=>atPlace(q)).filter(e=>e[2]).flatMap(e=>e[0][4]||[]));
// The routes and the side panel of the whole family
const drawWays=()=>{const g=$('globe');if(!g)return;const all=trip<0;g.querySelector('.ways').innerHTML=(all?TRIP.map((t,j)=>[j,t[1],t[1].length]):[[trip,TRIP[trip][1],stop+1]]).map(([j,S,n])=>S.slice(0,n).map((s,i)=>!s[6]||(all&&!seen(S,i))?'':['case','way',].map(c=>`<path class="${c}" ${all?'':'pathLength="1" stroke-dasharray="1"'} style="--q:${TC[j]}" d="${bend(S,i)}"/>`).join('')).join('')).join('');
if(all){$('mapside').innerHTML=spot?`<button class="btn" data-spot="">${T('All journeys')}</button><h3>${T(PL[spot][0])}</h3>${spot===HUB?`<div class="chips">${Object.keys(PL).filter(isr).map(k=>`<button data-pl="${k}">${T(PL[k][0])}</button>`).join('')}</div>`:atPlace(spot).length?`<ol class="steps">${atPlace(spot).map(([s,,on])=>`<li class="${on?'':'later'}"><div>${s[1]?`<b>${T(s[1])}</b>`:''}${T(s[2])} ${tag(s[3])}</div><div class="chips open">${(s[4]||[]).map(chip).join('')}</div></li>`).join('')}</ol>`:`<p>${TRIP.flatMap(t=>t[1]).filter(s=>s[0]===spot&&!s[3]).map(s=>T(s[2])).join('')}</p>`}`
:`<ul class="routes">${TRIP.map(([t,S],j)=>{if(!S.some(s=>s[3]))return'';const y=uniqNum(S.flatMap((s,i)=>when(S,i)??[]));return`<li><button data-trip="${j}" style="--q:${TC[j]}"><b><i></i>${T(t)}</b><small>${y[0]} – ${y[y.length-1]}</small><span>${uniq(S.flatMap(s=>s[4]||[])).slice(0,5).map(i=>short($p(i)).split(' ')[0]).join(', ')}</span></button></li>`}).join('')}</ul><p>${T('Select a journey to follow it, or a place on the map to see who was there.')} ${T('Press play to see the journeys in the order of the years. Stories without a year are then hidden.')} ${T('The number in a circle is the number of people there.')}</p>`;
g.querySelectorAll('.pin').forEach(p=>{const k=p.dataset.pl,L=people(k);p.querySelector('.n').textContent=L.length>1?L.length:''})}
else g.querySelectorAll('.pin .n').forEach(n=>n.textContent='');if(cam)show2()};
const goStep=(j,i,still)=>{const was=trip;trip=+j;const all=trip<0;if(!all){stop=clip(+i,0,TRIP[trip][1].length-1);spot=''}const S=all?[]:TRIP[trip][1];
document.querySelectorAll('[data-trip]').forEach(b=>b.setAttribute('aria-pressed',+b.dataset.trip===trip));document.querySelectorAll('#maps .steps[data-j]').forEach(o=>{o.hidden=+o.dataset.j!==trip;[...o.children].forEach((l,m)=>l.toggleAttribute('aria-current',+o.dataset.j===trip&&m===stop))});
$('mapside').hidden=!all;$('maps').classList.toggle('atlas',all);drawWays();const P_=[...$('globe').querySelectorAll('.ways path')],s=S[stop],cap=$('globe').querySelector('.cap');cap.hidden=all;if(!all)cap.innerHTML=`<i style="width:${(stop+1)/S.length*100}%;--q:${TC[trip]}"></i>${(s[4]||[]).filter(i=>FACE[i]).slice(0,3).map(i=>av(i)).join('')}<div>${s[1]?`<b>${T(s[1])}</b>`:''}<span>${T(s[2])}</span></div>`;
document.querySelectorAll('[data-hop]').forEach(b=>b.disabled=b.dataset.hop<0?!stop:stop===S.length-1);if(still){cam=frame();show2()}else glide(frame(),!all&&s[6]?P_.slice(-2):[]);
if(!all&&!still&&was===trip){const l=document.querySelector(`.steps[data-j="${trip}"]`),c=l.children[stop];l.scrollTo?.({top:c.offsetTop-l.offsetTop-60,behavior:calm?'auto':'smooth'})}};
const goSpot=k=>{if(trip>=0){const i=TRIP[trip][1].findIndex(s=>s[0]===k);if(i>=0)return goStep(trip,i);trip=-1}spot=k;goStep(-1,0)};
const rest=()=>{clearInterval(roam);roam=0;const b=document.querySelector('.go2');if(b){b.innerHTML=ICON.play;b.setAttribute('aria-label',T('Play the journey'))}};
const ride=()=>{if(roam)return rest();const S=TRIP[trip][1],n=()=>stop>=S.length-1?rest():goStep(trip,stop+1);if(stop>=S.length-1)goStep(trip,0);else n();roam=setInterval(n,4200);const b=document.querySelector('.go2');b.innerHTML=ICON.stop;b.setAttribute('aria-label',T('Stop'))};
const zoomMap=(k,x,y)=>{const g=$('globe'),W=g.clientWidth,H=g.clientHeight,w=clip(cam.w/k,4,240),px=cam.x+((x??W/2)-W/2)*cam.w/W,py=cam.y+((y??H/2)-H/2)*cam.w/W;return{x:px-((x??W/2)-W/2)*w/W,y:py-((y??H/2)-H/2)*w/W,w}};
const drawMaps=()=>{if(!$('maps')||!TRIP.length)return;rest();const he=lang==='he';$('maps').innerHTML=`<div class="tabs" role="group" aria-label="${T('Journeys')}"><button data-trip="-1">${T('The whole family')}</button>${TRIP.map(([t],i)=>`<button data-trip="${i}" style="--q:${TC[i]}"><i></i>${T(t)}</button>`).join('')}</div><div class="world"><div><div class="globe" id="globe" dir="ltr"><svg preserveAspectRatio="xMidYMid slice" role="img" aria-label="${T('Map of the places and the way between them')}"><path class="soil" d="${WORLD.land}"/><path class="edge" d="${WORLD.b}"/>${IN?`<g transform="translate(${IX} ${IY}) scale(${IS})" clip-path="url(#inset)"><clipPath id="inset"><rect x="2" y="2" width="${IM.w-4}" height="${IM.h-4}"/></clipPath><rect class="sea" width="${IM.w}" height="${IM.h}"/><path class="soil" d="${IM.land}"/><path class="edge" d="${IM.b}"/></g>`:''}<g class="ways"></g></svg>${AREA.map(([n,,sea])=>`<div class="area${sea?' wet':''}"><span dir="auto">${T(n)}</span></div>`).join('')}${Object.entries(PL).map(([k,[n]])=>`<button class="pin" data-pl="${k}"><i class="n"></i><span dir="auto">${T(n)}</span></button>`).join('')}<div class="mover" aria-hidden="true" hidden></div>
<div class="hop" dir="${he?'rtl':'ltr'}"><button data-hop="-1" aria-label="${T('Step before')}">${he?'→':'←'}</button><button class="go2" aria-label="${T('Play the journey')}">${ICON.play}</button><button data-hop="1" aria-label="${T('Next step')}">${he?'←':'→'}</button></div><div class="mz"><button data-mz="1.6" aria-label="${T('Zoom in')}">+</button><button data-mz="0.625" aria-label="${T('Zoom out')}">&minus;</button><button data-mz="0" aria-label="${T('Show the whole route')}">⤢</button></div><div class="cap" dir="${he?'rtl':'ltr'}"></div></div><div class="yb"></div></div>
<div class="mside"><div id="mapside"></div>${TRIP.map(([,S],j)=>`<ol class="steps" data-j="${j}" style="--q:${TC[j]}">${S.map(([,y,t,k,w,f],i)=>`<li><button data-step="${j},${i}">${y?`<b>${T(y)}</b>`:''}${T(t)} ${k?tag(k):''}</button><div class="chips">${(w||[]).map(chip).join('')}${f?`<a href="#t-${f}">${T('In the film')}</a>`:''}</div></li>`).join('')}</ol>`).join('')}</div></div>`;
$('globe').querySelectorAll('.pin,.area').forEach(p=>{p.dataset.w=p.lastElementChild.offsetWidth*1.12;p.dataset.c=p.dataset.pl?atPlace(p.dataset.pl).length:0});Object.values(PL).forEach(p=>T(p[0]));['All journeys'].forEach(T);goStep(trip,stop,1)};
const stepOf=id=>{for(const[j,[,S]]of TRIP.entries()){const i=S.findIndex(s=>(s[4]||[]).includes(id));if(i>=0)return[j,i].join()}return''};
if($('maps'))new ResizeObserver(()=>{if(cam&&$('globe'))show2()}).observe($('maps'));

const drawLive=()=>{drawTools();
document.querySelectorAll('.yb').forEach(b=>b.innerHTML=`<button class="play" aria-label="${T('Play the years')}">${ICON.play}</button><input type="range" min="${Y0}" max="${NOW}" value="${NOW}" aria-label="${T('Year')}"><output></output><button class="all">${T('All years')}</button>`);
document.querySelectorAll('.yk').forEach(k=>k.innerHTML=[['','Alive'],['m','Perhaps alive, a date is missing'],['gone','Died before, by the dates we have, or presumed dead after 110 years'],['n','Not born yet, or no dates known']].map(([c,t])=>`<span><i class="${c}"></i>${T(t)}</span>`).join(''));
// text that shows only later, so that a check for missing Hebrew sees it
[...Object.values(FLAGS).map(f=>f[0]),...Object.values(MOVES).map(m=>m[2]).filter(Boolean),'Stop','The link to','Age in that year:','No event before this year.','Select a name to see its line and its card.','Press play to see who was alive in each year.','Descendants in the tree:','Ancestors in the tree:','Not known','Dashed line: a guess','Where the person was born, or the first place that we know.','Year of birth.','Each child has a colour, and the colour goes on to the children and grandchildren.','The tree does not show relatives of this person yet.','Known to be alive in that year, of the people in this chart:',GONE,FAR,...LAND.map(r=>r[0]),...AGE.map(a=>a[1]),...Object.values(NAME),...UPN.slice(1),...DNN.slice(1),...RING.up,...RING.down,'Show in the fan'].forEach(T);
halt();openBr(branch);drawKinship();drawCircle();drawLife();if(first){first=0;bloom()}setYear(year);light(lineOf(cur))};

// One listener for each kind of event, so that a new language needs no new listeners
const jump=id=>{const p=$p(id);if(p)pickPerson(id)};
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;const d=b.dataset;
if(b.matches('.play'))play();else if(b.matches('.go2'))ride();else if(b.matches('.all')){halt();setYear(null)}else if(d.lens){lens=d.lens;paint()}else if(d.br)openBr(d.br);
else if(d.dir){if(d.eye){from=null;if(b.closest('#who'))close();setEye(d.eye,d.dir);$('tree-top').scrollIntoView()}else setEye(eye,d.dir)}else if(d.eye)setEye(d.eye);
else if(d.kc){openGroup(group=d.kc);$('kinchart').querySelector('.kp:not([hidden])').scrollIntoView({block:'nearest',behavior:calm?'auto':'smooth'})}
else if(d.me){me=d.me;if(b.closest('#who')){from=null;close();$('circle').scrollIntoView()}drawCircle()}
else if(d.full){full=1;drawLife()}else if(d.scope){full=0;scope=d.scope;drawLife()}else if(d.order){order=d.order;drawLife()}else if(d.year){halt();setYear(+d.year)}else if(d.tale){halt();const n=d.tale>0?STEPS.find(y=>y>(year??0)):STEPS.findLast(y=>y<Math.max(...tale(year).map(e=>yrs(e[0])[0])));if(n){setYear(n);document.querySelector(`[data-tale="${d.tale}"]`).focus({preventScroll:true})}}
else if(d.trip){rest();spot='';goStep(d.trip,0)}else if(d.hop){rest();goStep(trip,stop+ +d.hop)}else if(d.mz!==undefined)glide(+d.mz?zoomMap(+d.mz):(trip<0?(spot='',drawWays(),frame()):box(TRIP[trip][1].map(s=>PL[s[0]][1]),9)));
else if('spot'in d){spot='';goStep(-1,0)}else if(d.pl){if(!moved){rest();goSpot(d.pl)}}
else if(d.step){rest();if(b.closest('#who')){from=null;close();$('map').scrollIntoView()}goStep(...d.step.split(','))}
else if(b.closest('#who'))return;else if(d.go)jump(d.go);else if(b.closest('#chain'))jump(d.id)});
document.addEventListener('input',e=>{const t=e.target;if(t.matches('.yb input')){halt();setYear(+t.value)}else if(t.dataset.pair){pair[t.dataset.pair]=t.value;drawPair()}else if(t.dataset.pick==='eye'){if(t.value){setEye(t.value);document.querySelector('[data-pick=eye]').focus({preventScroll:true})}}else if(t.dataset.pick==='me'){me=t.value;drawCircle();document.querySelector('[data-pick=me]').focus({preventScroll:true})}
else if(t.matches('.find')){const p=P.find(p=>`${nam(p)}, ${T(p.y)}`===t.value);if(p){t.value='';jump(p.id)}}});
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.matches('.find')){e.preventDefault();const v=e.target.value.trim().toLowerCase(),p=v&&P.find(p=>(p.n+' '+p.h).toLowerCase().includes(v));if(p){e.target.value='';jump(p.id)}}});
// One small label for the marks on the bars
{const tip=$('tip'),on=e=>{const b=e.target.closest?.('[data-tip]');tip.hidden=!b;if(!b)return;tip.textContent=b.dataset.tip;const r=b.getBoundingClientRect(),w=tip.offsetWidth;tip.style.left=clip(r.x+r.width/2-w/2,8,innerWidth-w-8)+'px';tip.style.top=(r.y-tip.offsetHeight-6<8?r.bottom+6:r.y-tip.offsetHeight-6)+'px'};
document.addEventListener('pointerover',on);document.addEventListener('focusin',on);addEventListener('scroll',()=>tip.hidden=true,{passive:true})}
tree.addEventListener('pointerover',e=>{const w=e.target.closest('.w');if(e.pointerType==='mouse'&&w){light(lineOf(w.dataset.id));say(w.dataset.id)}});
tree.addEventListener('pointerleave',()=>{light(lineOf(cur));say(null)});
tree.addEventListener('focusin',e=>{const w=e.target.closest('.w');if(w&&w.matches(':focus-visible')){light(lineOf(w.dataset.id));say(w.dataset.id)}});
// Arrow keys: up is away from the middle, down is back to it, sideways is the other parent, or the next brother or sister
tree.addEventListener('keydown',e=>{const id=e.target.closest('.w')?.dataset.id;if(!id||!/^Arrow/.test(e.key))return;e.preventDefault();const l=linkOf(id),down=dir==='down',mid=down?l?.[1]:l?.[0],two=eye==='c'&&!l;
const n=e.key==='ArrowUp'?(down?kids(id)[0]:(two?UP.c:UP[id]||[]).find(Boolean)):e.key==='ArrowDown'?mid:two?START.find(x=>x!==id):l&&(down?kids(mid):eye==='c'&&START.includes(mid)?UP.c:UP[mid]).filter(Boolean).find((x,i,a)=>x!==id&&(a.length<3||i===(a.indexOf(id)+(e.key==='ArrowLeft'?1:a.length-1))%a.length));if(n)mark(n)?.focus()});
{const set=e=>{const r=document.querySelector('.rule').getBoundingClientRect(),f=(e.clientX-r.x)/r.width;halt();setYear(Math.round(Y0+clip(lang==='he'?1-f:f,0,1)*(NOW-Y0)))};let drag=0;
$('life').addEventListener('pointerdown',e=>{if(e.target.closest('.rule,.bar')&&!e.target.closest('button')&&!e.button){drag=1;e.target.setPointerCapture(e.pointerId);set(e)}});$('life').addEventListener('pointermove',e=>{if(drag)set(e)});['pointerup','pointercancel'].forEach(k=>$('life').addEventListener(k,()=>drag=0))}
$('tl').addEventListener('click',e=>{const l=e.target.closest('li');if(l&&!getSelection().toString()){halt();setYear(yrs(EV[[...$('tl').children].indexOf(l)][0])[0]||year)}});
// Drag the map with a mouse or a finger, and pinch or Ctrl and scroll to zoom
let moved=0;if($('maps')){const F=new Map,m=$('maps');
m.addEventListener('pointerdown',e=>{if(e.target.closest('.globe')&&!e.target.closest('.hop,.mz,.cap')&&!e.button){F.set(e.pointerId,[e.clientX,e.clientY]);moved=0}});
addEventListener('pointermove',e=>{const f=F.get(e.pointerId);if(!f)return;const g=$('globe'),r=g.getBoundingClientRect(),z=r.width/cam.w,o=[...F].find(([k])=>k!==e.pointerId)?.[1];if(!moved&&!o&&Math.hypot(e.clientX-f[0],e.clientY-f[1])<5)return;moved=1;cancelAnimationFrame(raf);g.querySelector('.mover').hidden=true;
if(o){const d=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]);cam=zoomMap(d(o,[e.clientX,e.clientY])/(d(o,f)||1),(o[0]+f[0])/2-r.x,(o[1]+f[1])/2-r.y)}else cam={...cam,x:cam.x-(e.clientX-f[0])/z,y:cam.y-(e.clientY-f[1])/z};F.set(e.pointerId,[e.clientX,e.clientY]);show2()});
['pointerup','pointercancel'].forEach(k=>addEventListener(k,e=>{if(F.delete(e.pointerId))setTimeout(()=>moved=0)}));
m.addEventListener('wheel',e=>{if(!e.ctrlKey||!e.target.closest('.globe'))return;e.preventDefault();const r=$('globe').getBoundingClientRect();cancelAnimationFrame(raf);cam=zoomMap(Math.exp(-e.deltaY/120),e.clientX-r.x,e.clientY-r.y);show2()},{passive:false})}

// Moments of a filmed testimony
const drawTV=()=>{if($('tv'))$('tv').innerHTML=TV.map(v=>`<article id="t-${v.id}"><h3><a href="#t-${v.id}">${v[lang][0]}</a></h3><blockquote>${v[lang][1]}</blockquote><a class="btn" target="_blank" rel="noopener" href="${F.film.url+(F.film.slide?.[v.clip]??'')}">${T('Open the film at')} <bdi>${v.at}</bdi></a></article>`).join('')};
const know=[...document.querySelectorAll('#questions .q')].map(q=>{const b=document.createElement('button');b.className='btn';b.style.marginTop='10px';q.append(b);const h=q.querySelector('h3');
b.addEventListener('click',async()=>{try{await navigator.clipboard.writeText(`${T('About the family tree:')} ${h.textContent}\n${T('This is what I know:')} `);b.textContent=T(WORDS.copied)}catch{b.textContent=T(WORDS.failed)}setTimeout(()=>b.textContent=T('I know something'),4000)});return b});
// Links: #t-ID opens a moment of the film, #p-ID opens a person
const route=()=>{const h=location.hash.slice(1),i=h.slice(2);if(h.startsWith('p-')&&$p(i))pickPerson(i);else if(h.startsWith('t-')&&$(h)){if(!$('who').hidden){from=null;close()}$(h).scrollIntoView({block:'center',behavior:'instant'})}};
addEventListener('hashchange',route);
const redraw=()=>{drawTree();drawKin();drawTV();know.forEach(b=>b.textContent=T('I know something'));drawTime();drawMaps();drawLive();if(cur){const t=tab;show(cur);pick(t)}zoomTo(1);
const w=$('wrap');w.scrollLeft=(w.scrollWidth-w.clientWidth)*(lang==='he'?-.5:.5)};
