// The half-circle. Each cell is one person: ring, angle, name, face
const flip=lang==='he'?-1:1,pt=(r,a)=>{const t=a*Math.PI/180;return`${(r*Math.sin(t)).toFixed(1)} ${(-r*Math.cos(t)).toFixed(1)}`};
const ring=(r0,r1,a,b)=>{const big=b-a>180?1:0;return`M${pt(r0,a)}L${pt(r1,a)}A${r1} ${r1} 0 ${big} 1 ${pt(r1,b)}L${pt(r0,b)}A${r0} ${r0} 0 ${big} 0 ${pt(r0,a)}Z`};
const btn=(id,cls,css,body)=>{const p=$p(id);return`<g class="w${cls}" role="button" tabindex="0" data-id="${id}" aria-pressed="false" aria-label="${nam(p).replace(/"/g,'&quot;')}, ${T(p.y)}" style="${css}">${body}</g>`};
const cell=(id,g,a,b,q)=>{const p=$p(id);let A=a*flip,B=b*flip;if(A>B)[A,B]=[B,A];
const mid=(A+B)/2,rm=(R[g-1]+R[g])/2,arc=(B-A)*Math.PI/180*rm,th=R[g]-R[g-1],flat=arc>=84,W=(flat?arc:th)-14,H=(flat?th:arc)-8,face=FACE[id],mv=p.mv?.()||'',C=mv?37:44,D=face?C+2:0,E=mv?24:0;
const wd=(t,z)=>t.length*z*.52,fit=(t,z,w)=>t.split(' ').reduce((l,x)=>{const n=l.length-1;if(n>=0&&wd(l[n]+' '+x,z)<=w)l[n]+=' '+x;else l.push(x);return l},[]);
const name=nam(p).replace(/ \(.*?\)/g,''),sub=g>5&&lang==='en'?'':p.side?.()||p.l||T(p.y);let z=[0,23,20,17,15.5,14,14][g],ls,sl,zs;
for(;;z-=.5){zs=Math.min(13,z-1.5);ls=fit(name,z,W);sl=!sub?[]:p.l?[sub]:fit(sub,zs,W-8);if(z<=11||([...ls].every(l=>wd(l,z)<=W)&&sl.every(l=>wd(l,zs)<=W)&&ls.length*z*1.1+sl.length*zs*1.15+D+E<=H))break}
const h=ls.length*z*1.1+sl.length*zs*1.15+D+E,rot=flat?mid:mid<0?mid+90:mid-90;let y=-h/2+D;
const line=(t,z,k,c='')=>{y+=z*k;return`<tspan${c} x="0" y="${(y-z*.24).toFixed(1)}" font-size="${z}">${t}</tspan>`};
const tx=ls.map(l=>line(l,z,1.1)).join('')+sl.map(l=>line(l,zs,1.15,' class="s"')).join('');
const[im,iw,ih,fx,fy,fr]=face||[],src=face&&pic(im).src;
const ph=face?`<svg x="${-C/2}" y="${(-h/2).toFixed(1)}" width="${C}" height="${C}" viewBox="${fx-fr} ${fy-fr} ${2*fr} ${2*fr}"><clipPath id="f-${id}"><circle cx="${fx}" cy="${fy}" r="${fr}"/></clipPath><image href="${src}" width="${iw}" height="${ih}" clip-path="url(#f-${id})"/></svg>`:'';
return btn(id,(g>3?' o':'')+(p.u?' u':''),`--q:${q};--m:${[0,100,96,88,28,20,13][g]}%`,`<path d="${ring(R[g-1],R[g],A,B)}"/>${p.u?`<path class="e" d="${ring(R[g-1]+3,R[g]-3,A+.4,B-.4)}"/>`:''}<g transform="translate(${pt(rm,mid)}) rotate(${rot.toFixed(1)})">${ph}<text font-size="${z}">${tx}</text>${mv&&`<g transform="translate(0 ${(h/2-10).toFixed(1)})">${mv}</g>`}</g>`)};
