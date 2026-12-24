// The simulated GPS track, replayed fix by fix.
{const $=i=>document.getElementById(i),cv=$('trk'),c=cv.getContext('2d'),still=matchMedia('(prefers-reduced-motion:reduce)').matches,F=RAW.length/2,cum=[0];
for(let i=1;i<F;i++)cum.push(cum[i-1]+Math.hypot(RAW[2*i]-RAW[2*i-2],RAW[2*i+1]-RAW[2*i-1]));
let W,H,n=still?F:Math.round(F*.35),play=!still,seen=false,on=false;const b=[1e9,-1e9,1e9,-1e9];for(let i=0;i<F;i++){b[0]=Math.min(b[0],RAW[2*i]);b[1]=Math.max(b[1],RAW[2*i]);b[2]=Math.min(b[2],RAW[2*i+1]);b[3]=Math.max(b[3],RAW[2*i+1])}
// A canvas needs resolved colours, so read them from the elements that already use them.
const col=i=>getComputedStyle($(i)).color;const paint=()=>{const s=Math.min((W-24)/(b[1]-b[0]),(H-24)/(b[3]-b[2])),ox=(W-(b[1]-b[0])*s)/2,oy=(H-(b[3]-b[2])*s)/2,X=x=>ox+(x-b[0])*s,Y=y=>H-oy-(y-b[2])*s;c.clearRect(0,0,W,H);c.lineJoin='round';
const line=(a,k,col,w)=>{c.beginPath();for(let i=0;i<k;i++)i?c.lineTo(X(a[2*i]),Y(a[2*i+1])):c.moveTo(X(a[0]),Y(a[1]));c.strokeStyle=col;c.lineWidth=w;c.stroke()};
line(RAW,n,col('raw'),1.1);line(CLEAN,Math.max(2,Math.round(CLEAN.length/2*n/F)),col('cln'),5);const i=Math.min(F,n)-1;c.beginPath();c.arc(X(RAW[2*i]),Y(RAW[2*i+1]),6,0,7);c.fillStyle=getComputedStyle(cv).color;c.fill();
const f=n/F,raw=TOTAL.raw*cum[i]/cum[F-1];$('raw').textContent=(raw/1000).toFixed(1)+' km';$('cln').textContent=(TOTAL.clean*f/1000).toFixed(1)+' km';$('seek').value=Math.round(f*1000)};
const size=()=>{const r=cv.getBoundingClientRect(),d=Math.min(2,devicePixelRatio||1);W=r.width;H=r.height;cv.width=W*d;cv.height=H*d;c.setTransform(d,0,0,d,0,0);paint()};
const start=()=>{if(play&&seen&&!on){on=true;requestAnimationFrame(run)}};
const btn=$('replay'),lab=()=>{btn.textContent=play?'Pause':n>=F?'Replay':'Play'};
$('seek').addEventListener('input',e=>{play=false;n=Math.max(2,Math.round(e.target.value/1000*F));lab();paint()});btn.addEventListener('click',()=>{play=!play;if(play&&n>=F)n=2;lab();start()});
let last=0;const run=t=>{if(!play||!seen){on=false;return}if(t-last>32){last=t;n=Math.min(F,n+8);if(n>=F)play=false;lab();paint()}requestAnimationFrame(run)};const ro=new ResizeObserver(size);ro.observe(cv);size();lab();
const io=new IntersectionObserver(v=>{seen=v[0].isIntersecting;start()});io.observe(cv)}
