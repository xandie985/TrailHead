// Charts for the local model results. Figures: docs/LOCAL_MODELS.md (checked by tests/test_site.py).
{const M=[["Keyword search",46,2,16,1,null,null],["Gemma 1.1 2B",0,0,64,0,3.89,null],["Qwen 3.5 0.8B",38,11,15,0,1.44,3.4],["Qwen 3.5 2B",51,6,7,0,2.92,8.4],["Gemma 4 E2B",59,5,0,0,5.13,2.7],["Qwen 3.5 4B",58,1,5,0,5.95,12.6],["Gemma 4 E4B",61,2,1,0,8.54,5.5]],MISSED=[3,14,24,25,26,29,35,36,37,38,39,42],PICK='Gemma 4 E2B';
const $=i=>document.getElementById(i),el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n};
const tip=$('tip'),show=(n,text)=>{const on=()=>{tip.textContent=text;tip.hidden=false;const r=n.getBoundingClientRect();tip.style.left=Math.max(8,Math.min(innerWidth-tip.offsetWidth-8,r.left+r.width/2-tip.offsetWidth/2))+'px';tip.style.top=Math.max(8,r.top-tip.offsetHeight-8)+'px'},off=()=>{tip.hidden=true};n.tabIndex=0;n.setAttribute('aria-label',text);n.addEventListener('pointerenter',on);n.addEventListener('focus',on);n.addEventListener('pointerleave',off);n.addEventListener('blur',off)};
addEventListener('scroll',()=>{tip.hidden=true},{passive:true});
// Stacked bars: what happened to each of the 64 first-aid test questions.
for(const [name,right,wrong,none] of M){const row=el('div','srow'+(name===PICK?' pick':'')),track=el('div','track');row.append(el('span','nm',name),track,el('b','num',String(right)));
for(const [cls,n,word] of [['ok',right,'right section'],['bad',wrong,'wrong section'],['nil',none,'no answer']])if(n){const seg=el('i',cls);seg.style.flexGrow=n;show(seg,`${name}: ${word} ${n} of 64`);track.append(seg)}$('outcomes').append(row)}
// Dot plot: memory against right answers. Gemma 1.1 (none right) is left off and said so below.
const NS='http://www.w3.org/2000/svg',box=$('tradeoff'),base=M[0][1];
const draw=()=>{const W=box.clientWidth,H=360,l=34,r=12,t=14,b=46,X=g=>l+g/10*(W-l-r),Y=v=>t+(64-v)/34*(H-t-b),svg=document.createElementNS(NS,'svg');svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.setAttribute('height',H);
const add=(tag,a,text)=>{const n=document.createElementNS(NS,tag);for(const k in a)n.setAttribute(k,a[k]);if(text)n.textContent=text;svg.append(n);return n};
for(const v of[30,40,50,60]){add('line',{x1:l,x2:W-r,y1:Y(v),y2:Y(v),class:'grid'});add('text',{x:l-8,y:Y(v)+4,'text-anchor':'end'},v)}
for(const g of[0,2,4,6,8,10])add('text',{x:X(g),y:H-b+20,'text-anchor':'middle'},g);
add('text',{x:(l+W-r)/2,y:H-6,'text-anchor':'middle'},'Peak memory, GB');
add('line',{x1:l,x2:W-r,y1:Y(base),y2:Y(base),class:'ref'});add('text',{x:W-r,y:Y(base)+16,'text-anchor':'end'},`Keyword search: ${base}`);
const at={'Qwen 3.5 0.8B':[10,5,'start'],'Qwen 3.5 2B':[10,14,'start'],'Gemma 4 E2B':[-10,-6,'end'],'Qwen 3.5 4B':[4,22,'start'],'Gemma 4 E4B':[0,-12,'middle']};
for(const [name,right,,,,gb,sec] of M.slice(2)){const [dx,dy,anchor]=at[name],dot=add('circle',{cx:X(gb),cy:Y(right),r:name===PICK?9:6,class:name===PICK?'dot pick':'dot'});add('text',{x:X(gb)+dx,y:Y(right)+dy,'text-anchor':anchor,class:name===PICK?'lab pick':'lab'},name);show(dot,`${name}: ${right} of 64 right, ${gb.toFixed(1)} GB, ${sec} s per summary`)}
box.replaceChildren(svg)};new ResizeObserver(draw).observe(box);
// Time per summary.
const timed=M.filter(m=>m[6]).sort((a,b)=>a[6]-b[6]),max=timed.at(-1)[6];
for(const m of timed){const row=el('div','srow'+(m[0]===PICK?' pick':'')),track=el('div','track one'),bar=el('i','ok');bar.style.width=m[6]/max*100+'%';show(bar,`${m[0]}: ${m[6]} s per summary (median of 8)`);track.append(bar);row.append(el('span','nm',m[0]),track,el('b','num',m[6]+' s'));$('times').append(row)}
// One square per summary that was read.
for(let i=0;i<64;i++){const sq=el('i',MISSED.includes(i)?'bad':'');$('waffle').append(sq)}}
