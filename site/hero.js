// The pixel hero: real ridges, the real height profile, and a hiker who walks it.
{const $=i=>document.getElementById(i),cv=$('scene'),c=cv.getContext('2d'),N=180,still=matchMedia('(prefers-reduced-motion:reduce)').matches;
const pal={k:'#17130e',r:'#e10500',o:'#fa500f',s:'#f0b48a',b:'#2b59c3',w:'#fffaeb',g:'#1f6b45',l:'#3f9a5c',t:'#6b3a1e',y:'#ffd800'};
const hiker=[['...rrrr...','..rrrrrr..','..rssss...','...sksk...','...ssss...','.oobbbb...','ooobbbbss.','ooobbbb.t.','.oobbbb.t.','...kkkk.t.','...kk.kk.t','..kk...kk.','..tt...tt.'],['...rrrr...','..rrrrrr..','..rssss...','...sksk...','...ssss...','.oobbbb...','ooobbbbss.','ooobbbb.t.','.oobbbb.t.','...kkkk.t.','....kkk.t.','....kk..t.','....ttt...']];
const tree=['....l....','...lll...','...lgl...','..llggg..','..lllgg..','.lllgggg.','.llllggg.','lllllgggg','....t....','....t....'],hut=['.....rr.....','....rrrr....','...rrrrrr...','..rrrrrrrr..','.rrrrrrrrrr.','..wwwwwwww..','..wyywwttw..','..wyywwttw..','..wwwwwttw..'],flag=['krrrr','krrrrr','krrrr','k....','k....','k....','k....'];
const draw=(a,x,y)=>a.forEach((row,j)=>[...row].forEach((ch,i)=>{if(ch!=='.'){c.fillStyle=pal[ch];c.fillRect(Math.round(x)+i,Math.round(y)+j,1,1)}}));
let W,H,px,at=20,lost=0,frame=0,auto=!still,seen=true;
const lo=Math.min(...R.ele),hi=Math.max(...R.ele),lerp=(a,t)=>{t=Math.min(1,Math.max(0,t))*(a.length-1);const i=Math.floor(t);return a[i]+(a[Math.min(i+1,a.length-1)]-a[i])*(t-i)};
const top=x=>Math.round(H-10-(lerp(R.ele,x/(W-1))-lo)/(hi-lo)*H*.27);
const size=()=>{const r=cv.getBoundingClientRect();px=r.width<600?3:Math.max(4,Math.round(r.width/330));W=cv.width=Math.ceil(r.width/px);H=cv.height=Math.ceil(r.height/px);bg=null;paint()};
let bg=null;
const back=()=>{bg=document.createElement('canvas');bg.width=W;bg.height=H;const g=bg.getContext('2d');
const sky=['#ffe9a8','#ffd800','#ffaf00','#ff8205'];const edge=[0,.46,.56,.66].map(v=>Math.round(v*H));
for(let y=0;y<H;y++)for(let x=0;x<W;x++){let k=0;while(k<3&&y>=edge[k+1])k++;const left=k<3?edge[k+1]-y:99,near=left<=4&&(x+y)%2===0,mid=left<=9&&x%2===0&&y%2===0;g.fillStyle=sky[near||mid?k+1:k];g.fillRect(x,y,1,1)}
const sx=Math.round(W*.79),sy=Math.round(H*(W<220?.52:.42)),sr=Math.round(Math.min(W,H)*.12);for(let y=-sr;y<=sr;y++)for(let x=-sr;x<=sr;x++)if(x*x+y*y<=sr*sr){g.fillStyle='#fffaeb';g.fillRect(sx+x,sy+y,1,1)}
const cols=['#fa500f','#e10500','#7a1410'],base=[.5,.6,.7],amp=[.2,.17,.12];SKY.forEach((s,i)=>{const a=Math.min(...s),b=Math.max(...s);for(let x=0;x<W;x++){const h=Math.round(H*(base[i]+amp[i]*(1-(lerp(s,x/(W-1))-a)/(b-a)))/2)*2;g.fillStyle=cols[i];g.fillRect(x,h,1,H-h);if((x+h)%3===0){g.fillStyle=i?cols[i-1]:'#ffaf00';g.fillRect(x,h,1,1)}}});
for(let x=0;x<W;x++){const t=top(x);g.fillStyle='#3f9a5c';g.fillRect(x,t,1,2);g.fillStyle='#1f6b45';g.fillRect(x,t+2,1,4);g.fillStyle='#17130e';g.fillRect(x,t+6,1,H);if((x*7+t)%5===0){g.fillStyle='#1f6b45';g.fillRect(x,t+6,1,2)}if((x*13)%17===0){g.fillStyle='#4a3420';g.fillRect(x,t+10+(x*5)%9,2,1)}}};
const paint=()=>{if(!bg)back();c.drawImage(bg,0,0);const sc=(f,a,h)=>draw(a,W*f-a[0].length/2,top(Math.round(W*f))-h+1);
[.07,.115,.2,.56,.6,.635,.74,.9,.945].forEach(f=>sc(f,tree,10));sc(.83,hut,9);const pk=R.ele.indexOf(hi)/N;draw(flag,W*pk,top(Math.round(W*pk))-7);
const f=at/N,x=Math.round(f*(W-12)),step=!lost&&auto&&Math.floor(frame/8)%2;draw(hiker[step?1:0],x,top(Math.min(W-1,x+5))-12);
if(lost){c.fillStyle=pal.w;c.fillRect(x+1,top(x+5)-24,9,9);c.fillStyle=pal.r;c.fillRect(x+4,top(x+5)-23,3,4);c.fillRect(x+4,top(x+5)-18,3,2)}
const i=Math.round(at),t=R.t[i];$('km').textContent=(R.km*at/N).toFixed(1)+' km';$('hm').textContent=R.ele[i]+' m';$('tm').textContent=t<60?t+' min':Math.floor(t/60)+' h '+t%60+' min';cv.setAttribute('aria-valuenow',Math.round(f*100));cv.setAttribute('aria-valuetext',`${R.ele[i]} m high at ${(R.km*at/N).toFixed(1)} km`)};
const say=()=>{$('hud').classList.toggle('bad',!!lost);$('msg').textContent=lost?'Off route. The trail is 62 m to the N.':'On route.'};
$('wrong').addEventListener('click',()=>{lost=still?1:210;say();paint();if(still)setTimeout(()=>{lost=0;say();paint()},3500)});
const move=e=>{const r=cv.getBoundingClientRect();at=Math.min(N,Math.max(0,(e.clientX-r.left)/r.width*N));lost=0;say();paint()};let down=false;
cv.addEventListener('pointerdown',e=>{down=true;move(e)});cv.addEventListener('pointermove',e=>{if(down)move(e)});addEventListener('pointerup',()=>{down=false});
cv.addEventListener('keydown',e=>{const k={ArrowRight:at+2,ArrowUp:at+2,ArrowLeft:at-2,ArrowDown:at-2,Home:0,End:N}[e.key];if(k!==undefined){e.preventDefault();at=Math.min(N,Math.max(0,k));paint()}});
$('play').addEventListener('click',()=>{auto=!auto;$('play').textContent=auto?'Pause':'Walk';if(auto)tick()});$('play').textContent=auto?'Pause':'Walk';
const io=new IntersectionObserver(v=>{const was=seen;seen=v[0].isIntersecting;if(seen&&!was&&auto)tick()});io.observe(cv);
let on=false,last=0;const run=t=>{if(!auto||!seen){on=false;return}if(t-last>32){last=t;frame++;if(lost){if(--lost===0)say()}else if(!down)at=(at+.09)%N;paint()}requestAnimationFrame(run)};const tick=()=>{if(!on){on=true;requestAnimationFrame(run)}};
const ro=new ResizeObserver(size);ro.observe(cv);size();say();if(auto)tick()}
