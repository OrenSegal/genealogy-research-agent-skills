// The two languages. HEBREW is keyed by the English text. In a key, <1> stands for the first tag with attributes.
// The words of the site itself, so that a family translates only its own text. An entry of the family wins
const SITE={'People':'אנשים','Places':'מקומות','Journeys':'מסעות','Place':'מקום','Journey':'מסע','Others':'אחרים','Find a person or a place':'חיפוש אדם או מקום','Search results':'תוצאות החיפוש','Nothing found.':'לא נמצא דבר.','Light or dark':'בהיר או כהה','How to read the fan':'איך קוראים את המניפה','Family line':'ענף במשפחה','The whole family':'כל המשפחה',
'The mark says how sure the link to that person is: Documented, Told by family or Guess.':'הסימון אומר עד כמה הקשר לאדם בטוח: מתועד, מהמשפחה או ניחוש.','Add a surname or a place to see fewer. People found:':'כדי לצמצם, מוסיפים שם משפחה או מקום. נמצאו:','People in the tree:':'אנשים בעץ:','Living people, not named here:':'אנשים חיים, בלי שמות כאן:','Filter by name or place':'סינון לפי שם או מקום','Filter by name':'סינון לפי שם','Nobody has that name or place here.':'אין כאן אדם עם שם או מקום כזה.','Nobody has that name here.':'אין כאן אדם בשם הזה.','Show everyone:':'להציג את כולם:',
'What the map shows':'מה המפה מראה','What the list shows':'מה הרשימה מראה','The whole map':'כל המפה','Births':'לידות','Weddings':'חתונות','Homes and work':'בתים ועבודה','Deaths and burials':'פטירות וקבורות','Other events':'אירועים אחרים','On the map':'על המפה','No place known yet':'עדיין לא ידוע מקום','Type a name to see the others.':'כדי לראות את האחרים, כותבים שם.','Nobody has a known place with these choices.':'לאף אחד אין מקום ידוע בבחירה הזאת.',
'people have a known place.':'אנשים עם מקום ידוע.','See everyone':'לראות את כולם','People:':'אנשים:','and other places:':'ועוד מקומות:','People at their last known place:':'אנשים במקום האחרון שידוע:','Perhaps alive that year:':'אולי חיו באותה שנה:','Open the card':'לפתוח את הכרטיס','Follow the journey':'לעקוב אחרי המסע'};
const HE={...SITE,...window.HEBREW},log=window.heLog={miss:new Set,used:new Set};let lang='en';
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
