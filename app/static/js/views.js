// MySQL 的 DATETIME 没有时区；保留记录里的年月日和时分秒。
function stamp(value){
    if(!value)return '—'
    if(!value.endsWith('GMT'))return value
    return new Date(value).toISOString().slice(0,19).replace('T',' ')
}
paths.switch='M2 7h20v10H2zM5 11v2m4-2v2m4-2v2m4-2v2'
const symbol=d=>d.kind.includes('交换')?'switch':d.kind.includes('服务器')?'server':'pc'
function badge(t){
    const tone=['高','异常','失败','离线'].includes(t)?'bad':['在线','成功','已通过'].includes(t)?'green':['中','待审核'].includes(t)?'orange':''
    return '<span class="tag '+tone+'">'+esc(t)+'</span>'
}
function grid(headers,rows){
    return '<div class="scroll"><table><thead><tr>'+headers.map(t=>'<th>'+t+'</th>').join('')+'</tr></thead><tbody>'+
        rows.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
}
function pages(box,data,draw){
    let n=0
    function show(){
        const count=Math.max(1,Math.ceil(data.length/10))
        box.innerHTML=(data.length?draw(data.slice(n*10,n*10+10)):'<p class="empty">暂无匹配记录</p>')+
            '<div class="pager"><button class="btn prev">上一页</button><span>'+(n+1)+' / '+count+' 页</span><button class="btn next">下一页</button></div>'
        const prev=box.querySelector('.prev'),next=box.querySelector('.next')
        prev.disabled=n===0
        next.disabled=n===count-1
        prev.onclick=()=>{n--;show()}
        next.onclick=()=>{n++;show()}
    }
    show()
}
function inventory(data){
    const selected=new Set()
    const box=$('results')
    function draw(rows){
        const headers=['设备名称','资产编号','IP 地址','类型','重要程度','机房 / 座位','状态','操作']
        if(admin())headers.unshift('选择')
        return grid(headers,rows.map(d=>{
            const impTone=d.importance==='核心'?'bad':d.importance==='重要'?'orange':''
            const impBadge='<span class="tag '+impTone+'">'+esc(d.importance||'一般')+'</span>'
            const cells=['<button class="link" onclick="detail('+d.id+')">'+icon(symbol(d))+esc(d.name)+'</button>',esc(d.asset_no),esc(d.ip||'—'),esc(d.kind),impBadge,esc((d.room||'—')+' / '+(d.seat||'—')),badge(d.status),
                '<button class="link" onclick="detail('+d.id+')">详情</button>']
            if(admin()){
                cells.unshift('<input aria-label="选择 '+esc(d.id)+'" type="checkbox" value="'+d.id+'" '+(selected.has(d.id)?'checked':'')+'>')
                if(d.ip)cells[cells.length-1]+=' <button class="link" onclick="probeSingleAsset(this,'+d.id+')">测活</button>'
                cells[cells.length-1]+=' <button class="link" onclick="go(\'edit\','+d.id+')">编辑</button>'
            }
            return cells
        }))
    }
    const counter=$('counter')
    counter.querySelector('.ops')?.remove()
    pages(box,data,draw)
    if(!admin())return
    counter.insertAdjacentHTML('beforeend','<div class="ops"><button id="allRows" class="link">选择全部匹配项</button><button id="clearRows" class="link">清空选择</button><button id="probeRows" class="btn">探测所选</button><button id="exportRows" class="btn">导出所选</button></div>')
    function update(){
        $('exportRows').disabled=!selected.size
        $('exportRows').textContent='导出所选（'+selected.size+'）'
        $('probeRows').disabled=!selected.size
        $('probeRows').textContent='探测所选（'+selected.size+'）'
    }
    $('probeRows').onclick=()=>probeAllLedger($('probeRows'),[...selected],'所选资产')
    box.onchange=e=>{
        const k=Number(e.target.value)
        if(e.target.checked)selected.add(k)
        else selected.delete(k)
        update()
    }
    $('allRows').onclick=()=>{data.forEach(d=>selected.add(d.id));pages(box,data,draw);update()}
    $('clearRows').onclick=()=>{selected.clear();pages(box,data,draw);update()}
    $('exportRows').onclick=()=>{
        const fields=['asset_no','name','kind','ip','room','seat','importance']
        // 避免表格软件把文本识别成公式。
        function quote(v){
            const s=String(v??'')
            return '"'+(/^\s*[=+\-@]/.test(s)?"'":'')+s.replaceAll('"','""')+'"'
        }
        const rows=data.filter(d=>selected.has(d.id)).map(d=>fields.map(k=>quote(d[k])).join(','))
        const a=document.createElement('a')
        a.href=URL.createObjectURL(new Blob(['\uFEFF'+[fields.join(','),...rows].join('\r\n')],{type:'text/csv'}))
        a.download='NetKit-assets.csv'
        a.click()
        setTimeout(()=>URL.revokeObjectURL(a.href),2000)
    }
    update()
}

function logsPage(){
    const labels={
        login:'用户登录',logout:'退出登录',users:'创建用户',password:'修改密码',convert:'文本转换',
        diagnostics:'本机体检',import:'批量导入',status:'状态登记',restore:'恢复资产',web:'网页指纹登记',
        dns:'域名登记',services:'服务登记',review:'变更审核',close:'处理告警',signout:'要求重新登录',
        run:'网络工具探测',hosts:'主机存活探测',ledger:'台账巡检/AI',ports:'端口扫描',
        sync:'同步服务基线',subdomains:'子域名发现',config:'配置更新',models:'获取 AI 模型',
        test:'测试 AI 连通',discover:'AI 资产发现',fingerprint:'AI 指纹分析',reports:'生成 AI 报告',
        probe:'自动测活',monitor:'自动巡检配置',recycle:'清理/清空回收站'
    }
    page.innerHTML=card('操作日志 · 最近 '+logs.length+' 条','<div class="filters"><input id="keyword" placeholder="搜索人员、操作或路径"><select id="outcome"><option value="">全部结果</option><option>成功</option><option>失败</option></select></div><div id="logRows"></div>')
    function filter(){
        const list=logs.map(l=>{
            const title=labels[l.action.split('/').pop()]||({PATCH:'编辑资产',DELETE:'移入回收站',POST:'新增资产'}[l.action.split(' ')[0]]||l.action)
            return {...l,title,resultText:l.result<400?'成功':'失败'}
        }).filter(l=>(!$('outcome').value||l.resultText===$('outcome').value)&&[l.username,l.action,l.title,l.result].join(' ').toLowerCase().includes($('keyword').value.trim().toLowerCase()))
        pages($('logRows'),list,rows=>grid(['操作人员','操作内容','结果','操作时间','详情'],rows.map(l=>[
            esc(l.username),esc(l.title),badge(l.resultText),esc(stamp(l.created_at)),
            '<details><summary>查看</summary>'+esc(l.action)+' · '+l.result+'</details>'
        ])))
    }
    $('keyword').oninput=$('outcome').onchange=filter
    filter()
}
async function userList(){
    const current=screenId
    page.insertAdjacentHTML('beforeend','<section class="card" id="members">正在读取账号…</section>')
    try{
        const rows=await api('users')
        if(current!==screenId||!user)return
        $('members').innerHTML='<h2>系统账号 · '+rows.length+'</h2><div id="membersTable"></div>'
        pages($('membersTable'),rows,a=>grid(['账号','角色','登录管理'],a.map(u=>[esc(u.username),u.role==='admin'?'系统管理员':'普通用户',
            u.role==='admin'?'—':button('要求重新登录','signoutUser(this,'+u.id+')')])))
    }catch(e){if(user&&current===screenId)$('members').textContent=e.message}
}
function signoutUser(btn,id){
    if(confirm('让 '+btn.closest('tr').cells[0].textContent+' 在所有设备上重新登录？')){
        perform(btn,async()=>flash((await api('users/'+id+'/signout',{})).message))
    }
}
function floorPlan(name,list,statusFilter=''){
    const filtered=statusFilter?list.filter(s=>s.status===statusFilter):list
    const groups={}
    for(const seat of filtered){
        const prefix=seat.seat.match(/^[a-z]+/i)?.[0]
        const zone=prefix?prefix.toUpperCase()+' 区':'设备区'
        if(!groups[zone])groups[zone]=[]
        groups[zone].push(seat)
    }
    const percent=list.length?Math.round(list.filter(d=>d.status==='在线').length*100/list.length):0
    const clsMap={'在线':'online','离线':'offline','异常':'abnormal','未知':'unknown'}
    const zones=Object.entries(groups).map(([zone,items])=>'<h3>'+esc(zone)+'</h3><div class="seats">'+items.map(s=>{
        const d=devices.find(a=>a.id===s.id)||{...s,kind:'',name:s.asset_no}
        const title=esc([d.name,d.ip,d.contact].filter(Boolean).join(' · ')).replaceAll('"','&quot;')
        const stCls=clsMap[d.status]||'unknown'
        return '<button title="'+title+'" class="'+stCls+'" onclick="detail('+s.id+')">'+icon(symbol(d))+'<b>'+esc(s.seat||'未分配')+'</b><small>'+esc(d.asset_no)+'</small>'+badge(d.status)+'</button>'
    }).join('')+'</div>').join('')||'<p class="empty">当前筛选条件下无设备</p>'
    return '<div class="floor">'+(name.includes('实验室')?'<div class="desk">讲 台</div>':'')+zones+'</div>'+
        '<div class="mapkey"><span>在线</span><span class="k-off">离线</span><span class="k-bad">异常</span><span class="k-unk">未知</span></div>'+
        '<div class="rate" style="--rate:'+percent+'%"><b>'+percent+'% 在线</b></div>'
}

function graphControls(){
    const tree=page.querySelector('.tree')
    if(!tree)return
    tree.innerHTML='<div class="branches">'+tree.innerHTML+'</div>'
    tree.insertAdjacentHTML('beforebegin','<div class="ops"><button class="btn" id="less">−</button><button class="btn" id="actual">100%</button><button class="btn" id="more">＋</button></div>')
    const nodes=tree.firstElementChild
    let zoom=1
    function scale(z){
        zoom=Math.max(.6,Math.min(2,z))
        nodes.style.zoom=zoom
        $('actual').textContent=Math.round(zoom*100)+'%'
    }
    $('less').onclick=()=>scale(zoom-.2)
    $('more').onclick=()=>scale(zoom+.2)
    $('actual').onclick=()=>scale(1)
    tree.onpointerdown=e=>{
        if(e.target.closest('button')||e.pointerType!=='mouse')return
        tree.setPointerCapture(e.pointerId)
        const x=e.clientX+tree.scrollLeft,y=e.clientY+tree.scrollTop
        tree.onpointermove=p=>{tree.scrollLeft=x-p.clientX;tree.scrollTop=y-p.clientY}
    }
    tree.onlostpointercapture=()=>tree.onpointermove=null
    const list=page.querySelector('.pile .strip')
    list.insertAdjacentHTML('beforebegin','<input id="findNode" placeholder="搜索编号、名称或 IP">')
    $('findNode').oninput=e=>devices.forEach((d,i)=>{
        list.children[i].hidden=![d.asset_no,d.name,d.ip].join(' ').toLowerCase().includes(e.target.value.trim().toLowerCase())
    })
}
function toolControls(){
    const f=$('convertForm'),input=f.elements.text,out=$('output')
    const bar=page.querySelector('.strip')
    f.append(bar)
    bar.prepend(f.querySelector('[type=submit]'))
    bar.firstChild.setAttribute('form','convertForm')
    bar.insertAdjacentHTML('beforeend','<button class="btn" id="copyText">复制结果</button><button class="btn" id="swap">交换</button><button class="btn" id="wipe">清空</button><span class="sub" id="lengths"></span>')
    function count(){
        $('lengths').textContent='输入 '+Array.from(input.value).length+' 字符 · '+new TextEncoder().encode(input.value).length+' 字节'
    }
    bar.querySelectorAll('button:not([type=submit])').forEach(b=>b.type='button')
    $('wipe').onclick=()=>{input.value=out.value='';f.querySelector('.problem').textContent='';count();input.focus()}
    $('swap').onclick=()=>{[input.value,out.value]=[out.value,input.value];count()}
    $('copyText').onclick=async()=>{
        if(!out.value)return flash('暂无结果')
        try{await navigator.clipboard.writeText(out.value);flash('已复制')}
        catch{out.select();flash('已选中，请按 Ctrl+C 复制')}
    }
    input.oninput=count
    f.addEventListener('submit',count)
    count()
}
function bars(){
    const rows=stats.trend
    const chart=rows.map(r=>'<i title="'+esc(r.date)+' · '+r.online_rate+'%" style="height:'+Math.max(1,r.online_rate)+'%"></i>').join('')
    page.querySelector('.pile').insertAdjacentHTML('afterbegin',card('在线率趋势','<div class="bars">'+chart+'</div><div class="between sub">'+esc(rows[0].date)+'<span>'+esc(rows.at(-1).date)+'</span></div>'))
}
