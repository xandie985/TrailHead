// Opens the technical section from any link to it, and copies the commands.
{const tech=document.getElementById('technical');
const reveal=()=>{const t=location.hash.length>1&&document.getElementById(location.hash.slice(1));if(t&&tech.contains(t)){tech.open=true;t.scrollIntoView()}};
document.addEventListener('click',e=>{const a=e.target.closest('a[href^="#"]');if(!a)return;const t=document.getElementById(a.hash.slice(1));if(t&&tech.contains(t)){tech.open=true;requestAnimationFrame(()=>t.scrollIntoView())}});
addEventListener('hashchange',reveal);reveal();
const c=document.getElementById('copy');c.addEventListener('click',()=>navigator.clipboard.writeText(document.getElementById('cmd').textContent).then(()=>{c.textContent='Copied'},()=>{c.textContent='Select the text to copy it'}))}
