// The zoom of the chart, the mark on the chosen person, and Enter or Space on a cell. A page needs $, lang, tree and zoom
const zoomTo=z=>{const w=$('wrap'),wide=+getComputedStyle(tree).getPropertyValue('--wide'),x=(w.scrollLeft+(lang==='he'?-1:1)*w.clientWidth/2)/w.scrollWidth,y=(w.scrollTop+w.clientHeight/2)/w.scrollHeight;zoom=Math.min(3.4,Math.max(Math.min(1,w.clientWidth/wide),z));tree.style.cssText=Math.abs(zoom-1)>.01?`width:${Math.max(1,zoom)*100}%;min-width:${wide*zoom}px`:'';w.scrollLeft=x*w.scrollWidth-(lang==='he'?-1:1)*w.clientWidth/2;w.scrollTop=y*w.scrollHeight-w.clientHeight/2};
const press=id=>document.querySelectorAll('.p,.w').forEach(b=>b.setAttribute('aria-pressed',!!id&&b.dataset.id===id));
const shut=()=>{$('who').hidden=true;document.body.classList.remove('open');press()};
const onEnter=(e,go)=>{const b=e.target.closest?.('.w');if(b&&(e.key==='Enter'||e.key===' ')){e.preventDefault();go(b)}};
