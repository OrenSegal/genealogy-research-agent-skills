// The website around the engine: one page with a menu that follows it, one address for what is on the screen, search, and the list of people
const TOP=document.createElement('header'),PILL=document.querySelector('.pill'),link=(id,t)=>{const a=document.createElement('a');a.href='#'+id;a.dataset.t=t;return a};
if($('map')&&(!SPOTS.length||$('map').hidden)&&(!TRIP.length||$('map').hidden)){PILL.querySelector('[href="#map"]')?.remove();$('map').remove()}
if(!$('people')){const a=PILL.querySelector('a'),t=$(a.hash.slice(1)),s=document.createElement('section');s.className='band';s.id='people';t.after(s);a.after(link('people','People'))}
const bare_=!$('people').querySelector('h2');if(bare_)$('people').innerHTML='<h2></h2><p></p>';$('people').insertAdjacentHTML('beforeend','<p class="soft"></p><input class="sift2" type="search" autocomplete="off"><div id="folk"></div>');
const NAV=[...PILL.querySelectorAll('a')],SECS=[...document.querySelectorAll('section')],VIEW=new Map;
{let v=NAV[0].hash;SECS.forEach(s=>{const a=NAV.find(a=>{const t=$(a.hash.slice(1));return t===s||t?.contains(s)});if(a)v=a.hash;VIEW.set(s,v)})}
const viewOf=e=>VIEW.get(SECS.find(s=>s===e||s.contains(e)||e.contains(s)));
// the heading becomes the name of the site, and the reading guide goes below the fan
const H1=document.querySelector('h1');TOP.className='top';TOP.innerHTML=`<a class="brand" href="${NAV[0].hash}"></a><div class="hunt"><input class="find" type="search" autocomplete="off" role="combobox" aria-expanded="false" aria-controls="hits"><div id="hits" class="hits" role="listbox" hidden></div></div><button class="mine" hidden></button><button class="theme"></button>`;
TOP.querySelector('.brand').append(H1);TOP.querySelector('.brand').after(PILL);{const l=document.querySelector('.lang');if(l)TOP.querySelector('.theme').before(l)}document.body.prepend(TOP);
const CLANBAR=document.createElement('div');CLANBAR.className='clans';CLANBAR.setAttribute('role','group');TOP.append(CLANBAR);
{const box=$('tree-top'),intro=box.firstElementChild,d=document.createElement('details');d.className='guide';d.innerHTML='<summary></summary>';if(intro.children.length&&!intro.id){d.append(...intro.children);intro.remove();box.append(d)}}

let view='',quiet=0,later_=0;
const address=()=>{const q=new URLSearchParams;if(clan)q.set('line',clan);if(year!==null)q.set('year',year);if(view===viewOf($('maps')||document.body)){if(trip>=0)q.set('journey',[trip,stop]);else if(spot)q.set('place',spot);else if(seek)q.set('who',seek)}if(cur)q.set('person',cur);const s=q.toString().replace(/%2C/g,',');return view+(s?'?'+s:'')};
const sync=push=>{clearTimeout(later_);const go=()=>{if(quiet||!view)return;const a=address();if(a===location.hash||(!location.hash&&a===NAV[0].hash))return;try{history[push?'pushState':'replaceState'](null,'',a)}catch{}};if(push)go();else later_=setTimeout(go,300)};
// One long page. The menu scrolls to a part, and the part on the screen marks itself in the menu and in the address
let at_=null,hush=0,quietly;const scrollTo_=(e,o={})=>{hush=1;clearTimeout(quietly);quietly=setTimeout(()=>{hush=0;spy()},1500);const far=Math.abs(e.getBoundingClientRect().top)>innerHeight*3;e.scrollIntoView({block:'start',behavior:far||calm||o.now?'instant':'smooth'})};
const mark_=(v,s)=>{at_=s;CLANBAR.hidden=CLANS.length<2||!['tree','maps','people','life'].some(i=>s.contains($(i)));if(v===view)return;view=v;NAV.forEach(a=>a.toggleAttribute('aria-current',a.hash===v));
const a=NAV.find(a=>a.hash===v).getBoundingClientRect(),p=PILL.getBoundingClientRect();PILL.scrollBy({left:a.x+a.width/2-p.x-p.width/2,behavior:'instant'});naming()};
const spy=()=>{if(hush||quiet)return;const s=SECS.findLast(s=>s.offsetHeight&&s.getBoundingClientRect().top<=innerHeight*.4)||SECS[0],v=VIEW.get(s);if(s===at_)return;const was=view;mark_(v,s);if(v!==was)sync()};
{let due=0;addEventListener('scroll',()=>{if(!due)due=requestAnimationFrame(()=>{due=0;spy()})},{passive:true});addEventListener('scrollend',()=>{if(hush){clearTimeout(quietly);hush=0;spy()}})}
const setView=(v,push,now)=>{if(v===view)return;const s=$(v.slice(1));mark_(v,s.matches('section')?s:s.querySelector('section'));scrollTo_(s,{now});sync(push)};
// the height of the bar that stays, for the parts that stand under it. The keyboard moves a way (.pan) to the stop that has the focus
new ResizeObserver(()=>document.documentElement.style.setProperty('--bar',TOP.offsetHeight+(parseFloat(getComputedStyle(TOP).top)||0)+'px')).observe(TOP);
document.addEventListener('focusin',e=>{const s=e.target.closest('.track>*'),p=s?.closest('.pan');if(!p||!e.target.matches(':focus-visible'))return;const L=[...s.parentNode.children],r=p.getBoundingClientRect();if(r.height>innerHeight*1.5)scrollTo({top:scrollY+r.y+(r.height-innerHeight)*(L.indexOf(s)+.5)/L.length,behavior:'instant'})});
// each stop stands still for half of its time, so that it can be read
document.querySelectorAll('.pan').forEach(p=>{const n=p.querySelector('.track').children.length;p.style.setProperty('--n',n);p.style.setProperty('--stay',`linear(${[...Array(n)].flatMap((_,i)=>[.25,.75].map(h=>`${i/(n-1)} ${(i+h)/n*100}%`)).join(',')})`)});
// the fan opens ring by ring when it comes into sight
new IntersectionObserver((e,o)=>{if(e[0].isIntersecting){o.disconnect();bloom()}}).observe(tree);
const naming=()=>{document.title=[NAV.find(a=>a.hash===view)?.textContent,H1.textContent].filter(Boolean).join(' · ')};
const goTo=(e,push=1)=>{const v=e&&viewOf(e);if(v)setView(v,push)};

const setClan=k=>{clan=CLANS.some(c=>c[0]===k)?k:'';drawClans();paint();drawLife();drawFolk();if(trip<0){spot='';seek=''}atlas();if(cam&&trip<0)glide(frame());sync()};
const drawClans=()=>{const n=k=>{const was=clan;clan=k;const x=FOLK.filter(p=>inClan(p.id)).length;clan=was;return x};CLANBAR.setAttribute('aria-label',T('Family line'));
CLANBAR.innerHTML=[['','The whole family'],...CLANS].map(([k,t])=>`<button data-clan="${k}" aria-pressed="${k===clan}">${k?`<i style="background:${Q[k]}"></i>`:''}${T(t)} <small>${n(k)}</small></button>`).join('')};

// Everyone, by family line. The mark is the weakest link between the person and the start
const linkMark=once(i=>{const r=relate(START[0],i);if(!r||r.top<0||r.ids.length<2)return'';return r.ids.slice(1).reduce((a,x,n)=>{const y=r.ids[n],g=GR[y]?.[x]||GR[x]?.[y]||'g';return'dfg'.indexOf(g)>'dfg'.indexOf(a)?g:a},'d')});
let sift2='';const wide=new Set,few=()=>sift2?60:8;
const words_=p=>alias(p)+' '+plain_(trail(p.id).map(k=>PL[k][0]+' '+T(PL[k][0])).join(' '));
const drawFolk=()=>{const box=$('people'),L=FOLK.filter(p=>inClan(p.id)&&has_(words_(p),sift2)),hid=P.length-FOLK.length;
if(bare_){box.querySelector('h2').textContent=T('People');box.querySelector('p').textContent=T('The mark says how sure the link to that person is: Documented, Told by family or Guess.')}box.querySelector('.soft').textContent=`${T('People in the tree:')} ${FOLK.filter(p=>inClan(p.id)).length}.${hid?` ${T('Living people, not named here:')} ${hid}.`:''}`;const f=box.querySelector('input');f.placeholder=T('Filter by name or place');f.setAttribute('aria-label',f.placeholder);
const card=p=>`<li><button data-go="${p.id}" style="--q:${colOf(p.id)}">${av(p.id,'big')}<span><b>${nam(p)}</b>${yours(p.id)&&yours(p.id)!==T(BYWED)?`<small class="yours">${yours(p.id)}</small>`:''}<small>${T(p.y)}</small>${trail(p.id).length?`<small>${trail(p.id).slice(0,4).map(k=>T(PL[k][0])).join(', ')}</small>`:''}${linkMark(p.id)?tag(linkMark(p.id)):''}</span></button></li>`;
const age=(a,b)=>(span(a).b??span(a).d??9999)-(span(b).b??span(b).d??9999),groups=[...GROUP.map(([k,t])=>[k,t,L.filter(p=>grp(p.id)===k)]),['-','Others',L.filter(p=>!GROUP.some(([k])=>k===grp(p.id)))]];if(you)groups.sort((a,b)=>(b[0]===grp(you))-(a[0]===grp(you)));
$('folk').innerHTML=groups.filter(g=>g[2].length).map(([k,t,M])=>`<h3 style="--q:${Q[k]||'var(--ink)'}">${T(t)} <span>${M.length}</span></h3><ul class="folk">${M.sort(age).slice(0,wide.has(k)?1/0:few()).map(card).join('')}</ul>${M.length>few()&&!wide.has(k)?`<button class="btn" data-wide="${k}">${T('Show everyone:')} ${M.length}</button>`:''}`).join('')||`<p>${T('Nobody has that name or place here.')}</p>`};

// Search: people, places and journeys from one box
const hits=$('hits'),FIND=TOP.querySelector('.find');
const option=(d,a,b)=>`<button role="option" tabindex="-1" aria-selected="false" ${d}>${a}<small>${b}</small></button>`;
// A field with a list under it. rows gives the HTML of the list for a text. The arrow keys move, Enter takes the first or the marked one
const combo=(field,list,rows)=>{let at=-1;const end=()=>{list.hidden=true;field.setAttribute('aria-expanded',false);field.removeAttribute('aria-activedescendant')},
draw=()=>{const v=field.value.trim();at=-1;if(!v)return end();list.innerHTML=rows(v);[...list.children].forEach((b,n)=>b.id=list.id+'-'+n);list.hidden=false;field.setAttribute('aria-expanded',true);field.removeAttribute('aria-activedescendant')};
field.addEventListener('input',draw);field.addEventListener('focus',draw);
field.addEventListener('keydown',e=>{const L=[...list.querySelectorAll('button')];if(e.key==='Enter'){e.preventDefault();if(list.hidden)draw();list.querySelectorAll('button')[Math.max(0,at)]?.click()}
else if(e.key==='Escape'){if(!list.hidden){e.preventDefault();e.stopPropagation();end()}}else if(/^Arrow(Up|Down)$/.test(e.key)&&L.length){e.preventDefault();at=(at+(e.key==='ArrowDown'?1:at<0?0:-1)+L.length)%L.length;L.forEach((b,n)=>b.setAttribute('aria-selected',n===at));L[at].scrollIntoView({block:'nearest'});field.setAttribute('aria-activedescendant',L[at].id)}});
document.addEventListener('pointerdown',e=>{if(!field.parentNode.contains(e.target))end()});return end};
const endSearch=combo(FIND,hits,v=>{const rank=new Map(FOLK.filter(p=>has_(words_(p),v)).map(p=>[p,has_(alias(p),v)+plain_(p.n).startsWith(plain_(v))])),ps=[...rank.keys()].sort((a,b)=>rank.get(b)-rank.get(a)).slice(0,8),pl=$('maps')?Object.keys(PL).filter(k=>SPOTS.some(s=>s.k===k)&&has_(plain_(PL[k][0]+' '+T(PL[k][0])),v)).slice(0,4):[],tr=$('maps')?TRIP.map((t,j)=>[t[0],j]).filter(([t])=>has_(plain_(t+' '+T(t)),v)).slice(0,3):[];
return ps.map(p=>option(`data-go="${p.id}"`,`${av(p.id)}<span>${nam(p)}${trail(p.id).length?`<em>${trail(p.id).slice(0,3).map(k=>T(PL[k][0])).join(', ')}</em>`:''}</span>`,T(p.y))).join('')+pl.map(k=>option(`data-pl="${k}"`,`<span>${T(PL[k][0])}</span>`,T('Place'))).join('')+tr.map(([t,j])=>option(`data-trip="${j}"`,`<span>${T(t)}</span>`,T('Journey'))).join('')+(rank.size>8?`<p class="soft">${T('Add a surname or a place to see fewer. People found:')} ${rank.size}</p>`:'')||`<p>${T('Nothing found.')}</p>`});
addEventListener('keydown',e=>{if(e.key==='/'&&!e.target.closest('input,select,textarea,dialog')){e.preventDefault();FIND.focus()}});

// Buttons of the site. This runs before the listener of the engine, so that the view is open when the engine draws in it
document.addEventListener('click',e=>{const a=e.target.closest('a[href^="#"]'),b=e.target.closest('button'),line=e.target.closest('.hit');
if(line&&!moved){spot=seek='';goStep(line.dataset.j,0);sync(1);return}
if(a&&!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&!e.button){const h=a.getAttribute('href');if(NAV.some(n=>n.hash===h)){e.preventDefault();if(!$('who').hidden){from=null;close()}if(h===view)scrollTo_($(h.slice(1)));setView(h,1)}return}
if(!b)return;const d=b.dataset;
if(b.closest('#hits')){endSearch();FIND.value=''}
if((d.pl||d.trip)&&!b.closest('#maps')){goTo($('maps'))}
if(d.clan!==undefined)setClan(d.clan);else if(d.wide){wide.add(d.wide);drawFolk()}
else if(d.layer){layers.has(d.layer)?layers.delete(d.layer):layers.add(d.layer);atlas();$('layers').querySelector(`[data-layer=${d.layer}]`).focus()}
else if(d.side){side=d.side;spot=seek='';atlas();$('mapside').scrollTop=0;$('mapside').querySelector(`[data-side=${side}]`).focus({preventScroll:true})}
else if(d.seek){seek=d.seek;spot='';if(trip>=0)trip=-1;goStep(-1,0);sync(1)}
else if(b.matches('.theme')){const dark=getComputedStyle(document.documentElement).colorScheme==='dark'||(!document.documentElement.dataset.theme&&matchMedia('(prefers-color-scheme:dark)').matches);theme(dark?'light':'dark');try{localStorage.theme=dark?'light':'dark'}catch{}}},true);
document.addEventListener('input',e=>{if(e.target.matches('.sift')){sift=e.target.value;$('mapside').querySelector('.found').innerHTML=peopleRows()}else if(e.target.matches('.sift2')){sift2=e.target.value;drawFolk()}});
const theme=t=>{if(t==='light'||t==='dark')document.documentElement.dataset.theme=t};try{theme(localStorage.theme)}catch{}

const drawSite=()=>{besides();NAV.forEach(a=>a.dataset.t&&(a.textContent=T(a.dataset.t)));FIND.placeholder=T('Find a person or a place');FIND.setAttribute('aria-label',FIND.placeholder);hits.setAttribute('aria-label',T('Search results'));
const t=TOP.querySelector('.theme');t.setAttribute('aria-label',T('Light or dark'));t.innerHTML='<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2a8 8 0 1 0 0 16z"/><circle cx="10" cy="10" r="7.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>';
const g=document.querySelector('.guide summary');if(g)g.textContent=T('How to read the fan');drawClans();drawFolk();drawHello();if(view)naming()};
// Links: #map?year=1929&line=ID opens the page as it was. #p-ID opens a person and #t-ID a moment of the film
const own_=h=>NAV.some(a=>a.hash==='#'+h);
const route=()=>{const[h,q]=location.hash.slice(1).split('?'),s=new URLSearchParams(q||''),old=h.startsWith('p-')&&$p(h.slice(2))?h.slice(2):'',el=!old&&h&&$(h),v=el&&viewOf(el);quiet=1;
if(!view){mark_(NAV[0].hash,SECS[0]);if(cam)cam=frame();if($('globe')&&cam)show2()}if(v&&own_(h))setView(v,0,1);else if(!h&&view!==NAV[0].hash){scrollTo({top:0,behavior:'instant'});mark_(NAV[0].hash,SECS[0])}const own=!h||own_(h);
if(own){const c=s.get('line')||'',y=/^\d{4}$/.test(s.get('year'))?clip(+s.get('year'),Y0,NOW):null,j=(s.get('journey')||'').split(',').map(Number);if(c!==clan)setClan(c);if(y!==year){halt();setYear(y)}
if($('globe')&&v===viewOf($('maps'))){const t=s.get('journey')&&TRIP[j[0]]?j[0]:-1,k=t<0&&PL[s.get('place')]?s.get('place'):'',w=t<0&&!k&&OFMINE.has(s.get('who'))?s.get('who'):'';if(t!==trip||(t>=0&&j[1]!==stop)||k!==spot||w!==seek){rest();trip=-1;spot=k;seek=w;goStep(t,j[1]||0)}}}
const p=old||(own&&$p(s.get('person'))?s.get('person'):'');if(p){if(p!==cur)pickPerson(p)}else if(own||el){if(!$('who').hidden){from=null;close()}}
if(el&&!own)el.scrollIntoView({block:el.matches('section')?'start':'center',behavior:'instant'});else if(own&&h&&!at_seen)scrollTo_(el,{now:1});at_seen=1;quiet=0;spy()};
let at_seen=0;addEventListener('hashchange',route);addEventListener('popstate',route);
