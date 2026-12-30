const $=id=>document.getElementById(id), paths={logout:'M10 3H4v18h6M9 12h12m-5-5 5 5-5 5',
menu:'M3 4h18v16H3z M9 4v16',home:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
pc:'M2 4h20v13H2zM12 17v4M8 21h8',server:'M3 3h18v7H3zM3 14h18v7H3zM6 6.5h2M6 17.5h2',
room:'M3 21V3h12v18M15 9h6v12M7 7h1m3 0h.2M7 11h1m3 0h.2M7 15h1m3 0h.2M1 21h22',
graph:'M8 5a3 3 0 1 0 0 .1M21 12a3 3 0 1 0 0 .1M8 19a3 3 0 1 0 0 .1M8 6l7 5M8 18l7-5',
bell:'M4 17h16l-2-4V9a6 6 0 1 0-12 0v4zM10 20q2 3 4 0M12 2v1',
moon:'M21 13A9 9 0 1 1 11 3a8 8 0 0 0 10 10Z',search:'M18 10a8 8 0 1 0 0 .1M16 16l6 6',
gear:'M3 7h5m4 0h9M3 17h10m4 0h4M12 7a2 2 0 1 0 0 .1M17 17a2 2 0 1 0 0 .1',
alert:'M12 3 1.7 21h20.6ZM12 10v4m0 3v.4',pulse:'M2 12h5l3-9 4 18 3-9h5',close:'M5 5l14 14M5 19 19 5',
time:'M22 12a10 10 0 1 0 0 .1M12 6v6l4 2',logs:'M5 3h14v18H5zM9 8h6m-6 4h6m-6 4h4',
sun:'M17 12a5 5 0 1 0 0 .1M12 1v2m0 18v2M1 12h2m18 0h2M4 4l1 1m14 14 1 1M4 20l1-1M19 5l1-1'}
function icon(i,c='currentColor'){return '<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="'+c+'" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[i]+'"/></svg>'}
document.querySelectorAll('[data-i]').forEach(el=>el.insertAdjacentHTML('afterbegin',icon(el.dataset.i)))

function toggle(){document.body.classList.toggle(innerWidth<=1180?'expand':'collapsed');if(innerWidth>1180)pref('dock',document.body.classList.contains('collapsed')?'mini':'full')}
if(innerWidth>1180&&pref('dock')==='mini')document.body.classList.add('collapsed')
setTheme(pref('theme')==='dark')
window.addEventListener('resize',()=>{if(innerWidth<=1180)document.body.classList.remove('collapsed');else{document.body.classList.remove('expand');document.body.classList.toggle('collapsed',pref('dock')==='mini')}})
let stats=null,periodDays=7
function plot(n=7){
if(!stats || !stats.trend.length)return;
n=stats.trend.length;
periodDays=n
$('period').innerHTML=[7,30,90].map(t=>'<button class="'+(n===t?'active':'')+'" onclick="changePeriod('+t+')">'+t+' 天</button>').join('')
let nums=stats.trend.map(row=>Number(row.online_rate))
let w=Math.max(265,$('chart').clientWidth),end=w-19,steps=w<450?3:6
let x=i=>40+i*(end-40)/(n-1),y=v=>168-v*1.54,date=i=>stats.trend[i].date.slice(5).replace('-','/')
let path='M40 '+y(nums[0]),lines='',marks=''
for(let v=0;v<=100;v+=25)lines+='<path d="M40 '+y(v)+'H'+end+'" stroke="var(--line)" stroke-dasharray="4 5"/><text y="'+(y(v)+5)+'">'+v+'%</text>'
nums.forEach((v,i)=>{if(i){let mid=(x(i-1)+x(i))/2;path+=' C'+mid+' '+y(nums[i-1])+' '+mid+' '+y(v)+' '+x(i)+' '+y(v)}
if(n===7||i===n-1)marks+='<circle cx="'+x(i)+'" cy="'+y(v)+'" r="4" stroke="#468ff9" stroke-width="2.5" fill="white"/>'})
for(let k=0;k<=steps;k++){let i=Math.round(k*(n-1)/steps);marks+='<text text-anchor="middle" x="'+x(i)+'" y="195">'+date(i)+'</text>'}
let el=$('chart')
el.innerHTML='<svg viewBox="0 0 '+w+' 202" preserveAspectRatio="none" fill="var(--sub)" font-size="'+13+'"><defs><linearGradient id="fill" x2="0" y2="1"><stop stop-color="#5097ff" stop-opacity=".38"/><stop offset="1" stop-color="#5097ff" stop-opacity=".015"/></linearGradient></defs>'+lines+'<path d="'+path+' L'+end+' 168H40Z" fill="url(#fill)"/><path d="'+path+'" stroke="#468ff9" fill="none" stroke-width="3" vector-effect="non-scaling-stroke"/>'+marks+'</svg><div class="tip" hidden></div>'
let tip=el.lastChild
el.onpointermove=e=>{let j=Math.max(0,Math.min(n-1,Math.round(((e.clientX-el.getBoundingClientRect().left)*w/el.clientWidth-40)*(n-1)/(end-40))));tip.hidden=false;tip.style.left=Math.min(100-5400/w,Math.max(5400/w,x(j)*100/w))+'%';tip.style.top=y(nums[j])/2+'%';tip.textContent=date(j)+' · '+nums[j]+'%'}
el.onpointerdown=el.onpointermove;el.onpointerleave=()=>tip.hidden=true
}
if(typeof ResizeObserver!=='undefined')new ResizeObserver(()=>{if(!$('home').hidden)plot(periodDays)}).observe($('chart'))
function pref(k,v){
 try{if(v!==undefined)localStorage.setItem('nk-'+k,v);return localStorage.getItem('nk-'+k)}catch{return null}
}
function opacity(v){
 const alpha=Math.round(255*(1-Number(v)/100)).toString(16).padStart(2,'0')
 document.body.style.setProperty('--glass',(document.body.classList.contains('dark')?'#14253c':'#ffffff')+alpha)
 pref('opacity',v)
 if($('level'))$('level').textContent=v+'%'
}
function setTheme(dark){
 document.body.classList.toggle('dark',dark)
 $('theme').innerHTML=icon(dark?'sun':'moon')
 pref('theme',dark?'dark':'light')
 opacity(pref('opacity')||14)
}
function themeSwitch(){setTheme(!document.body.classList.contains('dark'))}
function settings(){
 page.innerHTML=card('外观偏好',strip(button('浅色',"setTheme(false)")+button('深色',"setTheme(true)"))+'<label>卡片透明度　<span id="level"></span><input id="transparency" type="range" min="0" max="48" oninput="opacity(this.value)"></label><p class="sub">偏好设置会保存在当前浏览器中。</p>')
 let v=pref('opacity')||14
 $('transparency').value=v;opacity(v)
}
const head=(i,t,p)=>'<div class="row statusHead"><div class="mini">'+icon(i)+'</div><div><h2>'+t+'</h2><p class="sub">'+p+'</p></div></div>'
const split=(a,b)=>'<div class="split">'+a+'<div class="pile">'+b+'</div></div>'
const button=(t,fn,active=false)=>'<button class="btn '+(active?'active':'')+'" onclick="'+fn+'">'+t+'</button>'
const strip=b=>'<div class="strip">'+b+'</div>'
const card=(t,b)=>'<section class="card"><h2>'+t+'</h2>'+b+'</section>'
const page=$('page')
