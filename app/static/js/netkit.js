// 登录态由 Flask 管理，浏览器只保存界面偏好。
let user=null, devices=[], rooms={}, alerts=[], changes=[], logs=[], checks=[], graph={}
let version=0
const titles={home:'工作台',assets:'资产台账',rooms:'机房地图',graph:'资产关联',
    health:'网络体检',risks:'风险中心',logs:'操作日志',settings:'外观设置',profile:'个人中心',device:'设备详情'}
const icons={home:'home',assets:'pc',rooms:'room',graph:'graph',health:'pulse',risks:'alert',logs:'logs'}
const adminPages=['health','risks','logs']
const admin=()=>user?.role==='admin'

// 数据库里的名字和日志都按纯文本展示。
function esc(v){
    const el=document.createElement('span')
    el.textContent=String(v??'')
    return el.innerHTML
}
function info(rows){
    return rows.map(([k,v])=>'<div class="between info"><span class="sub">'+esc(k)+'</span><span>'+esc(v)+'</span></div>').join('')||'<p class="sub">暂无记录</p>'
}

function signIn(message=''){
    version++
    page.replaceChildren()
    user=null
    stats=null
    $('shell').hidden=true
    $('entry').hidden=false
    $('error').textContent=message
    $('notice').textContent=''
    $('password').value=''
    $('password').type='password'
    $('show').textContent='显示'
    document.title='登录 · NetKit'
}

async function api(path,body,method='POST'){
    const options={cache:'no-store'}
    if(body!==undefined){
        options.method=method
        const csv=body instanceof File
        options.headers={'Content-Type':csv?'text/csv':'application/json'}
        options.body=csv?body:JSON.stringify(body)
    }
    const response=await fetch('/api/'+path,options)
    const result=await response.json()
    if(!response.ok){
        if(response.status===401 && path!=='login'){
            signIn(user?'登录已失效，请重新登录':'')
        }
        if(result.errors)throw Error(result.errors.map(x=>'第 '+x.line+' 行：'+x.error).join('\n'))
        throw Error(result.error||'请求失败')
    }
    return result
}
function warn(e){
    const message=e instanceof TypeError?'连接失败，请检查后端服务':e.message
    $(user?'notice':'error').textContent=message
    if(user)setTimeout(()=>{if($('notice').textContent===message)$('notice').textContent=''},4500)
}
$('show').onclick=()=>{
    const hide=$('password').type==='text'
    $('password').type=hide?'password':'text'
    $('show').textContent=hide?'显示':'隐藏'
}
$('login').onsubmit=async e=>{
    e.preventDefault()
    $('submit').disabled=true
    $('error').textContent=''
    try{
        await api('login',{username:$('username').value.trim(),password:$('password').value})
        $('password').value=''
        history.replaceState(null,'','#/home')
        await refresh()
    }catch(e){warn(e)}
    finally{$('submit').disabled=false}
}
async function logout(){
    try{
        await api('logout',{})
        history.replaceState(null,'','/')
        location.reload()
    }catch(e){if(user)warn(e)}
}

// 先查角色，再取对应数据，普通用户不会请求后台管理接口。
async function refresh(days=periodDays){
    const current=++version
    $('notice').textContent='正在加载…'
    try{
        const me=await api('me')
        const paths=['stats?days='+days,'assets','rooms','graph']
        if(me.role==='admin')paths.push('alerts','changes','logs','diagnostics')
        const rows=await Promise.all(paths.map(path=>api(path)))
        if(current!==version)return
        user=me
        ;[stats,devices,rooms,graph,alerts=[],changes=[],logs=[],checks=[]]=rows
        periodDays=days
        $('entry').hidden=true
        $('shell').hidden=false
        $('avatar').textContent=user.username[0].toUpperCase()
        $('identity').innerHTML=esc(user.username)+'<small>'+(admin()?'系统管理员':'普通用户')+'</small>'
        $('bell').hidden=!admin()
        $('light').hidden=!stats.open_alerts&&!stats.pending
        $('nav').innerHTML=Object.keys(icons).filter(k=>admin()||!adminPages.includes(k)).map(k=>
            (k==='health'?'<small>运行管理</small>':'')+'<a title="'+titles[k]+'" href="#/'+k+'">'+icon(icons[k])+'<span>'+titles[k]+'</span></a>').join('')
        render()
        $('notice').textContent=''
    }catch(e){
        if(current!==version)return
        if(!user)signIn()
        warn(e)
    }
}
$('reload').onclick=()=>refresh()
async function changePeriod(days){
    const current=++version
    try{
        const result=await api('stats?days='+days)
        if(current!==version)return
        stats=result
        periodDays=days
        if(!$('home').hidden)dashboard()
    }catch(e){if(user)warn(e)}
}
function go(key,v=''){
    const hash='#/'+key+(v?'?v='+encodeURIComponent(v):'')
    if(location.hash===hash)render()
    else location.hash=hash
}
function assets(q=''){go('assets',q)}
function openPanel(title){go(title==='外观设置'?'settings':'risks')}
function detail(id){go('device',id)}
const statusClass=s=>s==='在线'?'green':s==='异常'||s==='离线'?'orange':''
function deviceTable(list,full=false){
    if(!list.length)return '<div class="empty">没有匹配的设备</div>'
    const cols=full?['设备名称','资产编号','IP 地址','类型','所属机房','座位','状态']:['设备名称','IP 地址','所属机房','状态']
    let html='<div class="device head">'+cols.map(c=>'<span>'+c+'</span>').join('')+'</div>'
    for(const d of list){
        let values=full?[d.asset_no,d.ip,d.kind,d.room,d.seat]:[d.ip,d.room]
        html+='<button class="device" onclick="detail('+Number(d.id)+')"><span class="row">'+icon(symbol(d),'#7394ba')+esc(d.name)+'</span>'+
          values.map(v=>'<span>'+esc(v||'—')+'</span>').join('')+'<span class="tag '+statusClass(d.status)+'">'+esc(d.status)+'</span></button>'
    }
    return html
}
function ring(){
    let parts=[],legend=[],start=0
    const colors=['#518ff4','#71c9c6','#aea6eb','#efad6b','#7d9cc2']
    stats.kinds.forEach((item,i)=>{
        const pct=item.n*100/stats.total
        const color=colors[i%colors.length]
        const action='onclick="assets(stats.kinds['+i+'].kind)"'
        parts.push('<circle cx="100" cy="100" r="81" pathLength="100" transform="rotate(-90 100 100)" fill="none" stroke-width="24" stroke="'+color+'" stroke-dasharray="'+(pct-Math.min(.8,pct*.08))+' 100" stroke-dashoffset="-'+start+'" style="cursor:pointer" '+action+'/>')
        start+=pct
        legend.push('<button '+action+'><i class="dot" style="background:'+color+'"></i><span>'+esc(item.kind)+'</span><b>'+item.n+'</b><small>'+Math.round(pct*10)/10+'%</small></button>')
    })
    $('ring').innerHTML='<svg viewBox="0 0 200 200"><circle cx="100" cy="100" r="81" fill="none" stroke-width="24" stroke="var(--soft)"/>'+parts.join('')+'</svg><div><strong>'+stats.total+'</strong><small>设备总数</small></div>'
    $('legend').innerHTML=legend.join('')||'暂无设备'
}
function dashboard(){
    $('date').textContent=stats.trend.at(-1)?.date+'　·　'+Object.keys(rooms).length+' 个机房'
    const cards=[['pc','资产总数',stats.total,'assets','#4688f1'],['pulse','在线率',stats.online_rate+'<em>%</em>','online','#199e9c']]
    if(admin())cards.push(['alert','待处理告警',stats.open_alerts,'risks','#ed9654'],['time','待审核变更',stats.pending,'risks','#8776de'])
    else cards.push(['room','机房数',Object.keys(rooms).length,'rooms','#9286de'],['time','状态未知',stats.status['未知'],'unknown','#e9a257'])
    $('metrics').innerHTML=cards.map(([i,k,v,key,c])=>'<button class="metric" data-key="'+key+'"><span>'+icon(i,c)+k+'</span><strong>'+v+'</strong></button>').join('')
    $('metrics').onclick=e=>{
        let k=e.target.closest('button')?.dataset.key
        if(k==='online'||k==='unknown')assets(k==='online'?'在线':'未知')
        else if(k)go(k)
    }
    plot()
    ring()
    $('devices').innerHTML=deviceTable(devices.slice(0,5))
    $('eventLabel').textContent=admin()?'待处理事项':'设备状态'
    $('eventMore').onclick=()=>go(admin()?'risks':'rooms')
    $('events').innerHTML=admin()?pendingItems():info(Object.entries(stats.status))
}
function pendingItems(){
    const list=alerts.filter(a=>!a.closed_at).map(a=>[a.asset_no+' · '+a.category,a.message,a.severity+'风险',a.asset_id])
    for(const row of changes)if(row.state==='待审核')list.push([row.domain,row.rr_type+' 记录变更','待审核',row.asset_id])
    const html=list.slice(0,4).map(([title,msg,label,id])=>'<button class="event" onclick="detail('+Number(id)+')"><span class="mini">'+icon('alert')+'</span><span>'+esc(title)+'<small>'+esc(msg)+'</small></span><span class="tag orange">'+esc(label)+'</span></button>').join('')
    return html+(stats.status['未知']?'<button class="event" onclick="assets(\'未知\')"><span class="mini">'+icon('time')+'</span>'+stats.status['未知']+' 台设备状态待确认</button>':'')||'<p class="sub">暂无待处理事项</p>'
}

function ledger(params){
 const data=devices.map(d=>({...d,no:d.asset_no,type:d.kind}))
 const types=stats.kinds.map(k=>k.kind)
 const rooms=[...new Set(data.map(d=>d.room).filter(Boolean))]
 const search=new URLSearchParams(params)
 const initial=search.get('v')||''
 const groups=[['room','全部机房',rooms],['type','全部类型',types],['status','全部状态',['在线','离线','异常','未知']]]
 const options=groups.map(([key,label,list])=>'<select required id="'+key+'" aria-label="'+label+'"><option value="">'+label+'</option>'+list.map(v=>'<option>'+esc(v)+'</option>').join('')+'</select>').join('')
 page.innerHTML=card('设备清单','<div class="filters"><input id="query" type="search" placeholder="搜索名称、编号或 IP" aria-label="搜索设备">'+options+'<button class="btn" id="reset">重置</button></div><div id="counter" class="summaryline"></div><div id="results" class="list"></div>')
 if(admin())assetActions()
 const q=$('query')
 q.value=search.get('q')||initial
 groups.forEach(([key,label,list])=>{
  if(list.includes(initial)){q.value='';$(key).value=initial}
  if(list.includes(search.get(key)))$(key).value=search.get(key)
  $(key).onchange=filter
 })
 function filter(){
  let str=q.value.trim().toLowerCase(),p=new URLSearchParams()
  if(q.value)p.set('q',q.value)
  let a=data.filter(d=>[d.no,d.ip,d.name].some(t=>String(t??'').toLowerCase().includes(str)))
  groups.forEach(([key])=>{
   let v=$(key).value
   if(v){a=a.filter(d=>d[key]===v);p.set(key,v)}
  })
  history.replaceState(null,'','#/assets'+(p.toString()?'?'+p:''))
  $('counter').innerHTML='匹配 <b>'+a.length+'</b> / '+data.length+' 台设备'
  inventory(a)
 }
 q.oninput=filter
 $('reset').onclick=()=>{q.value='';groups.forEach(([k])=>$(k).value='');filter();q.focus()}
 filter()
 if(!params)q.focus({preventScroll:true})
}
function roomMap(val){
    const names=Object.keys(rooms)
    if(!names.length){page.innerHTML=card('机房地图','暂无分配机房的设备');return}
    const name=names.includes(val)?val:names[0]
    const list=rooms[name]
    const tabs=names.map((n,i)=>button(esc(n),"go('rooms',Object.keys(rooms)["+i+"])",n===name)).join('')
    const counts=Object.keys(stats.status).map(s=>[s,list.filter(a=>a.status===s).length+' 台'])
    page.innerHTML=strip(tabs)+split(card(esc(name)+' · 座位分布',floorPlan(name,list)),card('机房概况',info([['设备总数',list.length+' 台'],...counts])))
}
function render(){
    screenId++
    if(!user)return
    document.body.classList.remove('expand')
    let [key,params]=location.hash.slice(2).split('?')
    const val=new URLSearchParams(params).get('v')||''
    if(!Object.hasOwn(titles,key)||(!admin()&&adminPages.includes(key)))key='home'
    document.title=titles[key]+' · NetKit'
    document.querySelector('header h1').textContent=titles[key]
    document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('active',a.hash==='#/'+(['device','edit','upload','recycle'].includes(key)?'assets':key)))
    $('home').hidden=key!=='home'
    page.hidden=key==='home'
    page.innerHTML=''
    window.scrollTo(0,0)
    if(key==='home')dashboard()
    if(key==='assets')ledger(params)
    if(key==='rooms')roomMap(val)
    if(key==='settings')settings()
    if(key==='profile'||key==='users')accounts(key)
    if(key==='device')devicePage(val)
    if(key==='graph')relations(val)
    if(key==='risks')risks()
    if(key==='health')health(val)
    if(key==='reports')reports()
    if(key==='tools')toolsPage()
    if(key==='recycle')recycle()
    if(key==='edit')editAsset(val)
    if(key==='upload')upload()
    if(key==='logs')logsPage()
    if(key==='users')userList()
    if(key==='graph'&&devices.length)graphControls()
    if(key==='reports')bars()
    if(key==='tools')toolControls()

}
let screenId=0
Object.assign(titles,{users:'用户管理',reports:'统计报表',tools:'工具箱',edit:'资产资料',upload:'批量导入',recycle:'回收站'})
Object.assign(icons,{reports:'chart',tools:'tools',users:'users'})
Object.assign(paths,{chart:'M3 3v18h18M8 16v-4m5 4V5m5 11V9',tools:'M3 7h18v13H3zM9 7V4h6v3M3 12h18M10 12v2h4v-2',users:'M13 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M2 21v-2q0-5 7-5t7 5v2M19 6v6m-3-3h6'})
adminPages.push('users','tools','edit','upload','recycle')
window.addEventListener('hashchange',render)
window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()})
document.addEventListener('keydown',e=>{
    if(user&&(e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();assets()}
    if(e.key==='Escape')document.body.classList.remove('expand')
})
document.addEventListener('pointerdown',e=>{
    if(innerWidth<=720&&!e.target.closest('aside,header button'))document.body.classList.remove('expand')
})
$('nav').onclick=()=>document.body.classList.remove('expand')
refresh()
