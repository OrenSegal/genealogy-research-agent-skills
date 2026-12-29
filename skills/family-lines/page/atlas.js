// The map of everyone: each fact, journey and event that names a place becomes one entry of one person at that place
const LAYER={birth:'Births',marriage:'Weddings',home:'Homes and work',move:'Journeys',death:'Deaths and burials',other:'Other events'};
const KINDOF={Birth:'birth',Birthplace:'birth',Baptism:'birth',Marriage:'marriage','Second marriage':'marriage',Death:'death','Date of death':'death',Burial:'death',Immigration:'move',Emigration:'move',Ship:'move',Route:'move',Landing:'move',Arrival:'move',Move:'move',
Place:'home',Origin:'home',Childhood:'home',Residence:'home',Census:'home',Kibbutz:'home',Work:'home',Occupation:'home',Army:'other',War:'other',Home:'home',Homes:'home','First home':'home'};
const EVENTOF={b:'birth',m:'marriage',d:'death',g:'move',s:'other'};
const CALLED=Object.entries(PL).map(([k,[n]])=>[k,n]).sort((a,b)=>b[1].length-a[1].length);
// The places that a text names. The longest name wins, a name counts only as a whole word, and a country is dropped when a town in it is named
const placesIn=once(t=>{const out=[];for(const[k,n]of CALLED)for(let i=t.indexOf(n);i>=0;i=t.indexOf(n,i+1)){if(/[\p{L}\d]/u.test((t[i-1]||'')+(t[i+n.length]||'')))continue;out.push([i,k]);t=t.slice(0,i)+'\0'.repeat(n.length)+t.slice(i+n.length)}
const L=[...new Set(out.sort((a,b)=>a[0]-b[0]).map(x=>x[1]))];return L.some(isr)?L.filter(k=>k!==HUB):L});
const SPOTS=[];{const seen=new Set,cards=new Set,add=(k,i,kind,y,m,t,l,j)=>{const id=[k,i,kind,y].join('|');if(!PL[k]||!$p(i)||seen.has(id))return;seen.add(id);SPOTS.push({k,i,kind,y,m,t,l,j})};
P.forEach(p=>p.f.forEach(([l,t,m])=>{const kind=KINDOF[l],L=kind?placesIn(t):NONE;
// nobody is born or dies in two places, so two names in such a fact are two guesses
L.forEach(k=>{const y=yrs(t)[0]??null;cards.add([k,p.id,y,l].join('|'));add(k,p.id,kind,y,L.length>1&&/birth|death/.test(kind)?'g':m,t,l)})}));
TRIP.forEach(([,S],j)=>S.forEach((s,n)=>s[3]&&(s[4]||[]).forEach(i=>add(s[0],i,'move',when(S,n),s[3],s[2],s[1],[j,n]))));
// a shared event of the tree, "Census, Haifa: ...", is on the card of each person in it already, so it is not counted again.
// an event with two people and two places does not say who was where, so it stays off the map
EV.forEach(([d,t,,m,w])=>{const L=placesIn(t),kind=EVENTOF[KIND.find(k=>k[1].test(t))[0]];if(L.length<2||(w||[]).length<2)L.forEach(k=>(w||[]).forEach(i=>{const y=yrs(d)[0]??null;if(!cards.has([k,i,y,t.split(/[,:]/)[0]].join('|')))add(k,i,kind,y,m,t,d)}))})}
const OFMINE=new Map;SPOTS.forEach(s=>put(OFMINE,s.i,s));
const byYear=(a,b)=>(a.y??9999)-(b.y??9999),trail=once(i=>[...new Set([...(OFMINE.get(i)||NONE)].sort(byYear).map(s=>s.k))]);
const FOLK=P.filter(p=>!veiled(p.id));
const layers=new Set(Object.keys(LAYER));let side='places',seek='',HERE=new Map,sift='';

// One family line for every view: its first ancestor, the people of that line, and the way down from it to the start
const wayDown=once(k=>new Set((pathOf(k)||[]).map(x=>x[0])));
const inClan=i=>!clan||LINE[i]===clan||wayDown(clan).has(LINE[i])||START.includes(i);
const CLANS=GROUP.filter(([k])=>k!=='c'&&!(UP[k]||NONE).some(x=>Q[x]));

// Who is where: everyone at each place, or in one year the last known place of each person who was alive
const locate=()=>{HERE=new Map;const set=s=>{const m=HERE.get(s.k)||new Map;m.set(s.i,[...(m.get(s.i)||[]),s]);HERE.set(s.k,m)};
const use=SPOTS.filter(s=>layers.has(s.kind)&&inClan(s.i)&&(!seek||s.i===seek));if(year===null)return use.forEach(set);
const last=new Map;use.forEach(s=>{if(s.y!==null&&s.y<=year&&(!last.has(s.i)||s.y>=last.get(s.i).y))last.set(s.i,s)});
last.forEach(s=>{if(s.y===year||['on','maybe'].includes(stateOf($p(s.i),year)))set(s)})};
const first3=ids=>{const L=ids.slice(0,ids.length>3?2:3).map(i=>short($p(i)).split(' ')[0]);return L.join(', ')+(ids.length>3?` +${ids.length-2}`:'')};

// Places that would cover each other become one circle, with the colours of the family lines in it
const drawPins=(xy,trail_)=>{const g=$('globe'),pins=new Map([...g.querySelectorAll('.pin')].map(p=>[p.dataset.pl,p])),now=trail_?TRIP[trip][1][stop][0]:spot,groups=[];
const L=trail_?[...new Set(TRIP[trip][1].map(s=>s[0]))].map(k=>[k,0]):[...HERE].map(([k,m])=>[k,m.size]);
L.sort((a,b)=>(b[0]===now)-(a[0]===now)||b[1]-a[1]||(a[0]<b[0]?-1:1)).forEach(([k,n])=>{const[X,Y]=xy(PL[k][1]),r=trail_?7:clip(9+3.4*Math.sqrt(n),13,32),c=!trail_&&groups.find(c=>Math.hypot(c.X-X,c.Y-Y)<c.r+r*.7);if(c)c.keys.push(k);else groups.push({X,Y,r,keys:[k]})});
pins.forEach(p=>p.hidden=true);const W=g.clientWidth,H=g.clientHeight,boxes=groups.map(c=>[c.X-c.r,c.Y-c.r,c.X+c.r,c.Y+c.r,c]),hits=b=>boxes.some(o=>o[4]!==b[4]&&b[0]<o[2]&&b[2]>o[0]&&b[1]<o[3]&&b[3]>o[1]);{const n=$('mapnote'),l=n.offsetLeft;if(n.offsetWidth&&n.firstChild)boxes.push([l-4,n.offsetTop-4,l+n.offsetWidth+4,n.offsetTop+n.offsetHeight+4,0])}
groups.forEach(c=>{const k=c.keys[0],p=pins.get(k),sig=c.keys.join()+(k===now)+stamp;p.hidden=false;p.style.transform=`translate(${c.X}px,${c.Y}px)`;p.classList.toggle('at',k===now);p.classList.toggle('dot',!!trail_);
if(p.dataset.sig!==sig){p.dataset.sig=sig;const ids=trail_?[]:[...new Set(c.keys.flatMap(q=>[...HERE.get(q).keys()]))],all=ids.length,home=c.keys.length>1&&k!==now&&c.keys.every(q=>q===HUB||isr(q))?HUB:k;
let at=0;const tally=new Map;ids.forEach(i=>tally.set(colOf(i),(tally.get(colOf(i))||0)+1));
c.r=trail_?7:clip(9+3.4*Math.sqrt(all),13,32);p.style.setProperty('--r',c.r+'px');p.dataset.r=c.r;p.dataset.keys=c.keys.join('|');
p.style.setProperty('--ring',`conic-gradient(${[...tally].map(([q,n])=>`${q} ${at/all*100}% ${(at+=n)/all*100}%`).join()})`);
const guess=all>0&&c.keys.every(q=>[...HERE.get(q).values()].flat().every(s=>s.m==='g'));p.classList.toggle('guess',guess);p.style.setProperty('--q',[...tally.keys()][0]||'');p.querySelector('.n').textContent=all||'';const more=c.keys.length>1&&home===k?` +${c.keys.length-1}`:'';
p.querySelector('span').innerHTML=`<b>${T(PL[home][0])}${more}</b>${all?`<small>${first3(ids)}</small>`:''}`;
p.setAttribute('aria-label',T(PL[home][0])+(c.keys.length>1&&home===k?`, ${T('and other places:')} ${c.keys.length-1}`:'')+(all?`. ${T('People:')} ${all}`:'')+(guess?`. ${T('Guess')}`:''));
p.dataset.w=p.querySelector('span').offsetWidth;p.dataset.h=p.querySelector('span').offsetHeight}
// a label goes above its circle, below it or beside it, or it waits for more room
const r=+p.dataset.r+4,w=+p.dataset.w,h=+p.dataset.h,x=clip(c.X-w/2,4,Math.max(4,W-w-4)),out=c.X<-r||c.X>W+r||c.Y<-r||c.Y>H+r,spots=[[x,c.Y-r-h],[x,c.Y+r],[c.X+r,c.Y-h/2],[c.X-r-w,c.Y-h/2]],
a=!out&&(spots.find(([x,y])=>x>=0&&y>=0&&x+w<=W&&y+h<=H&&!hits([x,y,x+w,y+h,c]))||(k===now&&spots[0]));p.classList.toggle('mute',!a);const[lx,ly]=a||spots[0];p.style.setProperty('--dx',lx-c.X+'px');p.style.setProperty('--dy',ly-c.Y+'px');if(a)boxes.push([lx,ly,lx+w,ly+h,c])});
return boxes};
let stamp=0;

// The side of the map: places, people and journeys, then one place or one person
const mark3=s=>s.m?tag(s.m):'';
const placeBox=k=>{const keys=k===HUB?[HUB,...Object.keys(PL).filter(isr)]:[k],E=SPOTS.filter(s=>keys.includes(s.k)&&layers.has(s.kind)&&inClan(s.i)),who=new Set(E.map(s=>s.i));
const said=TRIP.flatMap(t=>t[1]).filter(s=>s[0]===k&&!s[3]);
return`<button class="btn" data-spot="">${T('The whole map')}</button><h3>${T(PL[k][0])}</h3><p class="soft">${T('People:')} ${who.size}</p>${said.map(s=>`<p>${T(s[2])}</p>`).join('')}${Object.keys(LAYER).map(kind=>{const same=new Map;E.filter(s=>s.kind===kind).sort(byYear).forEach(s=>{const id=s.t+s.l;same.set(id,[...(same.get(id)||[]),s])});
return same.size?`<h4>${T(LAYER[kind])}</h4><ol class="steps">${[...same.values()].map(L=>`<li class="${year!==null&&(L[0].y??9999)>year?'later':''}"><div>${T(L[0].l)?`<b>${T(L[0].l)}</b>`:''}${T(L[0].t)} ${mark3(L[0])}</div><div class="chips open">${uniq(L.map(s=>s.i)).map(chip).join('')}</div></li>`).join('')}</ol>`:''}).join('')}`};
const seekBox=i=>{const p=$p(i),L=[...(OFMINE.get(i)||NONE)].filter(s=>layers.has(s.kind)).sort(byYear);
return`<button class="btn" data-spot="">${T('The whole map')}</button><h3>${short(p)}</h3><p class="soft">${T(p.y)}</p><div class="chips open"><button data-go="${i}">${T('Open the card')}</button>${stepOf(i)?`<button data-step="${stepOf(i)}">${T('Follow the journey')}</button>`:''}</div><ol class="steps">${L.map(s=>`<li class="${year!==null&&(s.y??9999)>year?'later':''}"><button data-pl="${s.k}"><b>${T(PL[s.k][0])}</b>${T(s.l)}: ${T(s.t)} ${mark3(s)}</button></li>`).join('')}</ol>`};
const plain_=s=>s.normalize('NFD').replace(/\p{M}/gu,'').toLowerCase(),alias=once(p=>plain_([p.n,p.h,...p.f.filter(f=>f[0]==='Also written').map(f=>f[1])].join(' '))),has_=(t,v)=>plain_(v).split(/\s+/).every(w=>t.includes(w));
const ROWS=150;
const peopleRows=()=>{const L=byName(FOLK.filter(p=>inClan(p.id)&&has_(alias(p),sift))),on=L.filter(p=>OFMINE.has(p.id)),off=L.filter(p=>!OFMINE.has(p.id));
const row=p=>`<li><button ${OFMINE.has(p.id)?`data-seek="${p.id}"`:`data-go="${p.id}"`}>${av(p.id)}<span><b>${nam(p)}</b><small>${trail(p.id).length?trail(p.id).map(k=>T(PL[k][0])).join(', '):T(p.y)}</small></span></button></li>`;
const part=(t,L)=>L.length?`<h4>${T(t)} <span>${L.length}</span></h4><ul class="rows">${L.slice(0,ROWS).map(row).join('')}</ul>${L.length>ROWS?`<p class="soft">${T('Type a name to see the others.')}</p>`:''}`:'';
return part('On the map',on)+part('No place known yet',off)||`<p>${T('Nobody has that name here.')}</p>`};
const drawSide=()=>{const box=$('mapside');if(!box||trip>=0)return;if(spot||seek){box.innerHTML=spot?placeBox(spot):seekBox(seek);return}
const L=[...HERE].sort((a,b)=>b[1].size-a[1].size||T(PL[a[0]][0]).localeCompare(T(PL[b[0]][0]),lang)),J=TRIP.map((t,j)=>[t,j]).filter(([[,S]])=>S.some(s=>s[3])&&(!clan||S.some(s=>(s[4]||[]).some(inClan))));
const tabs=[['places','Places',L.length],['people','People',FOLK.filter(p=>inClan(p.id)).length],...(TRIP.length?[['trips','Journeys',J.length]]:[])];
box.innerHTML=`<div class="seg" role="group" aria-label="${T('What the list shows')}">${tabs.map(([k,t,n])=>`<button data-side="${k}" aria-pressed="${k===side}">${T(t)} <small>${n}</small></button>`).join('')}</div>
<div ${side==='places'?'':'hidden'}>${L.length?`<ul class="rows">${L.map(([k,m])=>`<li><button data-pl="${k}"><i class="n">${m.size}</i><span><b>${T(PL[k][0])}</b><small>${first3([...m.keys()])}</small></span></button></li>`).join('')}</ul>`:`<p>${T('Nobody has a known place with these choices.')}</p>`}</div>
<div ${side==='people'?'':'hidden'}><input class="sift" type="search" autocomplete="off" value="${attr(sift)}" aria-label="${T('Filter by name')}" placeholder="${T('Filter by name')}"><div class="found">${side==='people'?peopleRows():''}</div></div>
<div ${side==='trips'?'':'hidden'}><ul class="routes">${J.map(([[t,S],j])=>{const y=uniqNum(S.flatMap((s,i)=>when(S,i)??[]));return`<li><button data-trip="${j}" style="--q:${TC[j%TC.length]}"><b><i></i>${T(t)}</b>${y.length?`<small>${y[0]} – ${y[y.length-1]}</small>`:''}<span>${uniq(S.flatMap(s=>s[4]||[])).slice(0,5).map(i=>short($p(i)).split(' ')[0]).join(', ')}</span></button></li>`}).join('')}</ul></div>`};
// What the map shows, and how many people it cannot show
const drawNote=()=>{const n=$('mapnote');if(!n)return;const on=new Set([...HERE.values()].flatMap(m=>[...m.keys()])).size,L=FOLK.filter(p=>inClan(p.id)),alive=year===null?0:L.filter(p=>['on','maybe'].includes(stateOf(p,year))).length;
n.innerHTML=trip>=0||seek?'':year===null?`<b>${on} / ${L.length}</b> ${T('people have a known place.')} <button data-side="people">${T('See everyone')}</button>`:`<b class="yy">${year}</b> <span>${T('People at their last known place:')} ${on}. ${T('Perhaps alive that year:')} ${alive}</span>`};
const drawLayers=()=>{const box=$('layers');if(!box)return;const n=k=>new Set(SPOTS.filter(s=>s.kind===k&&inClan(s.i)).map(s=>s.i+s.k+s.y)).size;box.innerHTML=Object.entries(LAYER).filter(([k])=>SPOTS.some(s=>s.kind===k)).map(([k,t])=>`<button data-layer="${k}" aria-pressed="${layers.has(k)}">${T(t)} <small>${n(k)}</small></button>`).join('')};
const atlas=()=>{if(!$('globe'))return;stamp++;locate();drawLayers();drawWays();drawSide();drawNote()};
