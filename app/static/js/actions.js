// 页面跳转后，旧请求的结果不能盖住新页面。
function flash(text){
    $('notice').textContent=text
    setTimeout(()=>{if($('notice').textContent===text)$('notice').textContent=''},3200)
}
async function perform(btn,work){
    if(btn.disabled)return
    const view=screenId
    btn.disabled=true
    const error=btn.closest('form')?.querySelector('.problem')
    if(error)error.textContent=''
    try{await work()}
    catch(e){
        if(view!==screenId||!user)return
        if(error)error.textContent=e.message
        else warn(e)
    }finally{btn.disabled=false}
}
async function saved(message,destination){
    if(destination)history.replaceState(null,'','#/'+destination)
    await refresh()
    if(user&&!$('notice').textContent)flash(message)
}
const submitBtn=t=>'<p class="problem" role="alert"></p><button class="btn primary" type="submit">'+t+'</button>'
function bindForm(id,work){
    $(id).onsubmit=e=>{
        e.preventDefault()
        const form=e.currentTarget
        perform(form.querySelector('[type=submit]'),()=>work(Object.fromEntries(new FormData(form)),form))
    }
}
function assetActions(){
    const mc=monitorCfg||{interval_min:0}
    const pill='<span class="pill">'+(mc.interval_min>0?'自动巡检：每 '+mc.interval_min+' 分钟':'自动巡检：关闭')+'</span>'
    page.insertAdjacentHTML('afterbegin',strip(button('＋ 新增资产',"go('edit')",true)+button('一键全员测活',"probeAllLedger(this,null,'全员资产')")+button('批量导入',"go('upload')")+button('回收站',"go('recycle')")+pill))
}
const columns={asset_no:'资产编号',name:'设备名称',kind:'资产类型',ip:'IP 地址',room:'所属机房',seat:'座位编号',importance:'重要程度',contact:'联系人'}
function editAsset(id){
    const d=id?devices.find(a=>a.id===Number(id)):{}
    if(!d){page.innerHTML=card('设备不存在',button('返回台账','assets()'));return}
    const limits=[40,80,40,45,40,20,0,120]
    const fields=Object.keys(columns).map((k,i)=>{
        const control=k==='importance'?'<select name="importance"><option>一般</option><option>重要</option><option>核心</option></select>':
            '<input name="'+k+'" maxlength="'+limits[i]+'" '+(i<3?'required':'')+'>'
        return '<label>'+columns[k]+(i<3?' *':'')+control+'</label>'
    })
    page.innerHTML=card(id?'编辑资产':'新增资产','<form id="editForm"><div class="fields">'+fields.join('')+'</div><div class="strip"><label class="check-inline"><input type="checkbox" name="auto_probe" checked> 保存后自动探测在线状态（已填写 IP 时）</label></div>'+submitBtn('保存资产')+'</form><div id="recycleHint" hidden style="margin-top:8px"><button class="btn" type="button" onclick="go(\'recycle\')">前往回收站清理重名资产</button></div>')+strip(button('取消',id?'detail('+d.id+')':'assets()')+button('回收站',"go('recycle')"))
    for(const k in columns)if(d[k]!=null)$('editForm').elements.namedItem(k).value=d[k]
    bindForm('editForm',async data=>{
        if($('recycleHint'))$('recycleHint').hidden=true
        const doProbe=!!data.auto_probe
        const payload={}
        for(const k in columns)payload[k]=data[k]
        let out
        try{
            out=id?await api('assets/'+d.id,payload,'PATCH'):await api('assets',payload)
        }catch(e){
            if($('recycleHint')&&String(e.message).includes('回收站'))$('recycleHint').hidden=false
            throw e
        }
        let msg='资产已保存'
        if(doProbe&&payload.ip&&payload.ip.trim()){
            try{
                const p=await api('assets/'+out.id+'/probe',{method:'auto'})
                msg='资产已保存，自动探测结果：'+p.status
            }catch(e){
                msg='资产已保存（自动探测跳过：'+e.message+'）'
            }
        }
        await saved(msg,'device?v='+out.id)
    })
}
function upload(){
    const url='data:text/csv;charset=utf-8,'+encodeURIComponent('\uFEFF'+Object.keys(columns).join(',')+'\r\n')
    page.innerHTML=strip(button('返回台账','assets()'))+card('导入资产',
        '<p class="sub">请用 UTF-8 CSV，最多 1000 行、2 MB。编号、名称、类型必填，重要程度可填一般、重要或核心。任何一行出错，整批不会写入。</p>'+
        '<a download="assets.csv" class="btn" href="'+url+'">下载空白模板</a><form id="csvForm"><label>选择文件<input type="file" required name="file" accept=".csv"></label>'+submitBtn('确认导入')+'</form>')
    bindForm('csvForm',async data=>{
        if(data.file.size>2097152)throw Error('文件超过 2 MB，请分批导入')
        const r=await api('assets/import',data.file)
        await saved('已导入 '+r.imported+' 台设备','assets')
    })
}
async function recycle(){
    const view=screenId
    page.innerHTML=strip(button('返回台账','assets()')+'<button class="btn danger" id="emptyBinBtn" disabled>清空回收站</button>')+
        card('回收站','<p class="sub" style="margin-bottom:10px">移入回收站的设备仍保留原资产编号；如需释放编号或永久清除关联历史，请点击「彻底删除」或「清空回收站」。</p><div id="bin">正在读取…</div>')
    try{
        const rows=await api('recycle')
        if(view!==screenId||!user)return
        const emptyBtn=$('emptyBinBtn')
        emptyBtn.disabled=!rows.length
        emptyBtn.onclick=()=>emptyRecycle(emptyBtn,rows.length)
        $('bin').innerHTML=rows.map(d=>{
            const meta=[d.ip||'无 IP',d.room||'未分配机房',d.kind,'删除于 '+stamp(d.deleted_at)].join(' · ')
            const acts=button('恢复','restore(this,'+d.id+')')+
                '<button class="btn danger" onclick="purgeAsset(this,'+d.id+',\''+esc(d.asset_no).replaceAll("'","\\'")+'\')">彻底删除</button>'
            return line(d.asset_no+' · '+d.name,meta,acts)
        }).join('')||'<p class="empty">回收站为空</p>'
    }catch(e){if(view===screenId&&user)$('bin').textContent=e.message}
}
function purgeAsset(btn,id,no){
    if(!confirm('确定彻底删除「'+no+'」？此操作会永久清除该设备的历史状态、服务、Web 指纹、DNS 变更与告警记录，不可恢复！'))return
    perform(btn,async()=>{
        const res=await api('recycle/'+id,{},'DELETE')
        await saved(res.message,'recycle')
    })
}
function emptyRecycle(btn,count){
    if(!confirm('确定清空回收站中的全部 '+count+' 台设备？此操作会永久清除关联记录且不可恢复！'))return
    perform(btn,async()=>{
        const res=await api('recycle',{},'DELETE')
        await saved(res.message,'recycle')
    })
}
function restore(btn,id){
    perform(btn,async()=>{
        await api('assets/'+id+'/restore',{})
        await saved('已恢复，请重新登记状态')
    })
}
function removeDevice(btn,id){
    const d=devices.find(a=>a.id===id)
    if(!confirm('将 '+d.asset_no+' · '+d.name+' 移入回收站？该设备的待审核变更将过期。'))return
    perform(btn,async()=>{
        await api('assets/'+id,{},'DELETE')
        await saved('已移入回收站','assets')
    })
}
function line(title,note,action=''){
    return '<div class="record"><div><b>'+esc(title)+'</b><p class="sub">'+esc(note)+'</p></div><div class="ops">'+action+'</div></div>'
}
async function devicePage(id){
    const d=devices.find(a=>a.id===Number(id))
    if(!d){page.innerHTML=card('未找到设备',button('查看台账','assets()'));return}
    const view=screenId
    let buttons=button('返回台账','assets()')+button('资产关联',"go('graph',"+d.id+")")
    if(admin()){
        buttons+=(d.ip?button('立即测活','probeSingleAsset(this,'+d.id+')',true):'')+
            button('扫描端口',"go('portscan',"+d.id+")")+
            (d.ip?button('Web 识别',"go('webfp','"+esc(d.ip)+"')"):'')+
            button('编辑资产',"go('edit',"+d.id+")")+
            button('移入回收站','removeDevice(this,'+d.id+')')
    }
    page.innerHTML=head(symbol(d),esc(d.name),esc(d.asset_no)+' · '+esc(d.status))+strip(buttons)+
        split(card('资产信息',info(Object.keys(columns).map(k=>[columns[k],d[k]||'—']))),'<div id="timeline">正在读取…</div>')+
        '<div id="assetExtras" class="detail-section"></div>'
    try{
        const r=await api('assets/'+d.id)
        if(view!==screenId||!user)return
        const autoCard=admin()?card('在线状态自动探测',
            '<p class="sub">当前状态：'+badge(r.status)+'　'+(r.ip?'IP：'+esc(r.ip):'未填写 IP，请先编辑资产补充 IP 后自动测活')+'</p>'+
            (r.ip?'<div class="strip">'+button('立即检测存活','probeSingleAsset(this,'+d.id+')',true)+button('检测并扫描端口',"go('portscan',"+d.id+")")+'</div>':'')+
            '<details><summary>手动修正状态（人工核实 / 标注异常）</summary><form id="stateForm"><label>设备状态<select name="status"><option>在线</option><option>离线</option><option>异常</option><option>未知</option></select></label><label>修正原因<input name="reason" maxlength="160" required></label>'+submitBtn('保存人工状态')+'</form></details>'
        ):''
        $('timeline').innerHTML=autoCard+card('状态历史',r.history.map(h=>line(h.status+' · '+h.reason,stamp(h.checked_at))).join('')||'暂无记录')
        if(admin()){
            $('stateForm').elements.status.value=r.status
            bindForm('stateForm',async data=>{
                await api('assets/'+d.id+'/status',data)
                await saved('状态已登记')
            })
        }

        // 端口/服务基线
        const svcTable=r.services.length?grid(['协议','端口','服务','基线','状态','更新时间'],r.services.map(s=>[
            esc(s.protocol),esc(s.port),esc(s.service||'—'),esc(s.expected||'—'),badge(s.result),esc(stamp(s.updated_at))
        ])):'<p class="sub">暂无服务记录</p>'
        const svcForm=admin()?'<details><summary>手动登记端口/服务</summary><form id="svcForm"><div class="fields">'+
            '<label>协议<select name="protocol"><option>TCP</option><option>UDP</option></select></label>'+
            '<label>端口<input name="port" type="number" min="1" max="65535" required></label>'+
            '<label>识别服务<input name="service" maxlength="64" placeholder="如 HTTPS"></label>'+
            '<label>期望基线<input name="expected" maxlength="64" placeholder="留空则沿用原基线"></label>'+
            '</div>'+submitBtn('保存服务记录')+'</form></details>':''

        // Web 指纹历史
        const webList=r.web.length?r.web.map(w=>line(
            w.site+' · '+w.result,
            '识别：'+(w.detected||'无')+(w.confirmed?' · 人工确认：'+w.confirmed:'')+' · '+stamp(w.created_at)
        )).join(''):'<p class="sub">暂无 Web 指纹记录</p>'
        const webForm=admin()?'<details><summary>手动登记 Web 指纹</summary><form id="webAddForm"><div class="fields">'+
            '<label>站点域名<input name="site" required placeholder="如 lab.test"></label>'+
            '<label>人工确认组件<input name="confirmed" maxlength="160" placeholder="如 Nginx / Flask"></label>'+
            '</div><label>HTML 片段（可选，提取 generator）<textarea name="html" style="height:80px"></textarea></label>'+
            submitBtn('保存指纹记录')+'</form></details>':''

        // DNS 变更记录
        const dnsList=r.dns.length?r.dns.map(c=>line(
            c.domain+' · '+c.rr_type+' · '+c.state,
            (JSON.parse(c.old_values).join('、')||'无')+' → '+(JSON.parse(c.new_values).join('、')||'无')+' · '+c.source
        )).join(''):'<p class="sub">暂无 DNS 变更记录</p>'
        const dnsForm=admin()?'<details><summary>提交 DNS 变更（进入审核流程）</summary><form id="dnsAddForm"><div class="fields">'+
            '<label>域名<input name="domain" required placeholder="如 www.lab.test"></label>'+
            '<label>记录类型<select name="type"><option>A</option><option>AAAA</option><option>CNAME</option><option>NS</option><option>MX</option></select></label>'+
            '<label>记录值（逗号分隔）<input name="values" placeholder="如 192.0.2.8"></label>'+
            '<label>来源<input name="source" value="台账手工登记" required></label>'+
            '</div>'+submitBtn('提交变更申请')+'</form></details>':''

        // 关联告警
        const alertList=r.alerts.length?r.alerts.map(a=>line(
            a.category+' · '+a.severity+'风险',
            a.message+(a.closed_at?' · 已处理 / '+a.closed_by:' · '+stamp(a.created_at)),
            badge(a.severity)+(admin()&&!a.closed_at?button('标记已处理','decide(this,'+a.id+')'):'')
        )).join(''):'<p class="sub">暂无关联告警</p>'

        $('assetExtras').innerHTML=
            '<div class="detail-section">'+card('端口 / 服务基线（'+r.services.length+'）',svcTable+svcForm)+'</div>'+
            '<div class="detail-section">'+split(
                card('Web 指纹历史（'+r.web.length+'）',webList+webForm),
                card('关联告警（'+r.alerts.length+'）',alertList)
            )+'</div>'+
            '<div class="detail-section">'+card('DNS 域名变更（'+r.dns.length+'）',dnsList+dnsForm)+'</div>'

        if(admin()){
            bindForm('svcForm',async data=>{
                const payload={protocol:data.protocol,port:Number(data.port),service:data.service}
                if(data.expected.trim())payload.expected=data.expected.trim()
                await api('assets/'+d.id+'/services',payload)
                await saved('服务记录已保存')
            })
            bindForm('webAddForm',async data=>{
                await api('assets/'+d.id+'/web',{site:data.site,confirmed:data.confirmed,html:data.html})
                await saved('Web 指纹已登记')
            })
            bindForm('dnsAddForm',async data=>{
                const values=data.values.split(/[\s,;]+/).map(x=>x.trim()).filter(Boolean)
                const out=await api('assets/'+d.id+'/dns',{domain:data.domain,type:data.type,values,source:data.source})
                await saved(out.state==='无变化'?'记录无变化':'已提交 DNS 变更，待审核')
            })
        }
    }catch(e){if(view===screenId&&user)$('timeline').textContent=e.message}
}

function risks(mode="全部"){
    const notices=alerts.filter(a=>mode==="全部"||(mode==="待处理"?!a.closed_at:!!a.closed_at)).map(a=>line(a.asset_no+' · '+a.category+' · '+a.severity+'风险',
        a.message+(a.closed_at?' · 已处理 / '+a.closed_by+' · '+stamp(a.closed_at):' · '+stamp(a.created_at)),
        badge(a.severity)+(a.closed_at?'':button('标记已处理','decide(this,'+a.id+')'))))
    const reviews=changes.map(c=>{
        const action=c.state==='待审核'?button('通过',"decide(this,"+c.id+",'已通过')",true)+button('驳回',"decide(this,"+c.id+",'已驳回')"):''
        const values=s=>JSON.parse(s).join('、')||'无'
        return line(c.domain+' · '+c.rr_type+' · '+c.state,
            values(c.old_values)+' → '+values(c.new_values)+' · '+c.source+(c.reviewer?' / '+c.reviewer+' · '+stamp(c.reviewed_at):''),action)
    })
    const tabs=['全部','待处理','已处理'].map(t=>button(t,"risks('"+t+"')",mode===t)).join('')
    page.innerHTML=strip(tabs)+split(card('告警记录 · '+stats.open_alerts+' 待处理',notices.join('')||'暂无告警'),
        card('变更审核 · '+stats.pending+' 待审核',reviews.join('')||'暂无变更'))
}
function decide(btn,id,state){
    const label=state?(state==='已通过'?'通过':'驳回')+'变更':'关闭告警'
    if(!confirm('确认'+label+' #'+id+'？'))return
    perform(btn,async()=>{
        if(state)await api('changes/'+id+'/review',{state})
        else await api('alerts/'+id+'/close',{})
        await saved(state||'告警已处理')
    })
}
let healthMode='tools'
function health(id){
    const switchBar=strip(
        button('网络命令工具',"healthMode='tools';health()",healthMode==='tools')+
        button('本机网络体检',"healthMode='check';health()",healthMode==='check')
    )
    if(healthMode==='check'){
        const row=checks.find(c=>c.id===Number(id))||checks[0]
        const r=row?.report
        const tabs=checks.map(c=>button('#'+c.id+'　'+esc(stamp(c.checked_at)),"go('health',"+c.id+")",row===c)).join('')
        let report='尚无记录，点击上方按钮开始体检。'
        if(r){
            const rows=r.interfaces.map(a=>[a.name+' · '+a.state,a.addresses.join(' / ')])
            rows.push(['默认网关',r.default_routes.map(t=>t.match(/via (\S+)/)?.[1]||t).join('；')||'无'],['DNS',r.dns.join('；')||'无'])
            report=head('pulse',esc(r.summary),'记录 #'+row.id)+info(rows)+
                r.tips.map(t=>'<p>'+esc(t)+'</p>').join('')+
                '<details><summary>原始记录</summary>'+Object.entries(r.raw).map(([k,v])=>'<h3>'+esc(k)+'</h3><pre>'+esc(v)+'</pre>').join('')+'</details>'
        }
        page.innerHTML=switchBar+strip(button('一键体检','runCheck(this)',true)+'<span class="sub">读取运行 NetKit 的主机配置</span>')+
            split(card('体检结果',report),card('最近 20 次体检',strip(tabs)||'暂无记录'))
        return
    }

    page.innerHTML=switchBar+split(
        card('安全网络命令工具',
            '<form id="netToolForm"><div class="fields">'+
            '<label>工具类型<select name="tool" id="ntType"><option value="ping">Ping 连通性</option><option value="dns">DNS 解析查询</option><option value="tcp">TCP 端口连通性</option><option value="http">HTTP 头与 TLS 探测</option><option value="local_ports">本机监听端口 (ss)</option></select></label>'+
            '<label id="ntTargetWrap">目标地址（IP / 域名 / URL）<input name="target" id="ntTarget" placeholder="如 127.0.0.1 或 example.com"></label>'+
            '<label id="ntPortWrap" hidden>端口<input name="port" type="number" min="1" max="65535" value="80"></label>'+
            '<label id="ntRrWrap" hidden>记录类型<select name="rr_type"><option>A</option><option>AAAA</option><option>CNAME</option><option>MX</option><option>NS</option><option>TXT</option><option>SOA</option><option>PTR</option></select></label>'+
            '<label id="ntNsWrap" hidden>指定 DNS（可选 IP）<input name="nameserver" placeholder="留空使用系统 DNS"></label>'+
            '<label id="ntCountWrap">发包数（1–4）<input name="count" type="number" min="1" max="4" value="3"></label>'+
            '<label id="ntMethodWrap" hidden>HTTP 方法<select name="method"><option>GET</option><option>HEAD</option></select></label>'+
            '</div>'+submitBtn('执行探测')+'</form><div id="ntResult"></div>'
        ),
        card('工具执行历史','<div id="ntHistory"></div>')
    )

    function syncNtFields(){
        const t=$('ntType').value
        $('ntTargetWrap').hidden=t==='local_ports'
        $('ntPortWrap').hidden=t!=='tcp'
        $('ntRrWrap').hidden=t!=='dns'
        $('ntNsWrap').hidden=t!=='dns'
        $('ntCountWrap').hidden=t!=='ping'
        $('ntMethodWrap').hidden=t!=='http'
    }
    $('ntType').onchange=syncNtFields
    syncNtFields()

    function renderNtResult(res){
        const box=$('ntResult')
        if(!box||!res)return
        if(res.tool==='ping'){
            box.innerHTML='<div class="scan-meta">'+badge(res.reachable?'在线':'离线')+'<span class="sub">丢包 '+esc(res.loss_pct)+'%</span></div>'+
                (res.rtt?.avg_ms!=null?info([['最小/平均/最大 RTT',res.rtt.min_ms+' / '+res.rtt.avg_ms+' / '+res.rtt.max_ms+' ms']]):'')+
                '<pre>'+esc(res.raw)+'</pre>'
        }else if(res.tool==='dns'){
            box.innerHTML='<div class="scan-meta">'+badge(res.rr_type)+'<span class="sub">TTL '+esc(res.ttl??'—')+' · '+esc(res.elapsed_ms)+' ms</span></div>'+
                (res.error?'<p class="problem">'+esc(res.error)+'</p>':grid(['解析结果'],res.records.map(v=>['<span class="mono-sm">'+esc(v)+'</span>'])))
        }else if(res.tool==='tcp'){
            box.innerHTML='<div class="scan-meta">'+badge(res.reachable?'在线':'离线')+'<span class="sub">'+esc(res.latency_ms)+' ms</span></div>'+
                info([['目标',res.target+':'+res.port],['Banner',res.banner||'—'],['错误',res.error||'无']])
        }else if(res.tool==='http'){
            box.innerHTML='<div class="scan-meta">'+badge(String(res.status_code??'失败'))+'<span class="sub">'+esc(res.elapsed_ms)+' ms</span></div>'+
                (res.error?'<p class="problem">'+esc(res.error)+'</p>':'')+
                info([['最终地址',res.final_url],['跳转次数',String((res.redirects||[]).length)]])+
                (res.tls&&!res.tls.error?info([['TLS 版本',res.tls.tls_version],['证书 CN',res.tls.subject_cn],['签发者',res.tls.issuer_cn],['到期时间',res.tls.not_after]]):'')+
                grid(['响应头','值'],Object.entries(res.headers||{}).map(([k,v])=>[esc(k),'<span class="mono-sm">'+esc(v)+'</span>']))
        }else{
            box.innerHTML='<div class="scan-meta">'+badge((res.listeners||[]).length+' 个监听端口')+'</div>'+
                grid(['协议','状态','本地地址','端口'],(res.listeners||[]).map(l=>[esc(l.protocol),esc(l.state),esc(l.address),esc(l.port)]))
        }
    }

    bindForm('netToolForm',async data=>{
        const payload={tool:data.tool}
        if(data.tool==='ping'){payload.target=data.target;payload.count=Number(data.count)||3}
        if(data.tool==='dns'){payload.target=data.target;payload.rr_type=data.rr_type;payload.nameserver=data.nameserver}
        if(data.tool==='tcp'){payload.target=data.target;payload.port=Number(data.port)}
        if(data.tool==='http'){payload.url=data.target;payload.method=data.method}
        const res=await api('nettools/run',payload)
        renderNtResult(res)
        flash(res.summary)
        loadScanHistory('nettool','ntHistory',renderNtResult)
    })

    loadScanHistory('nettool','ntHistory',renderNtResult)
}
function runCheck(btn){
    perform(btn,async()=>{
        btn.textContent='体检中…'
        try{
            const result=await api('diagnostics',{})
            await saved('体检完成','health?v='+result.id)
        }finally{btn.textContent='一键体检'}
    })
}
function hbarChart(items,labelKey,valKey,warnTone=false){
    if(!items||!items.length)return '<p class="sub">暂无统计数据</p>'
    const max=Math.max(1,...items.map(i=>Number(i[valKey])||0))
    return '<div class="hbar-list">'+items.map(i=>{
        const v=Number(i[valKey])||0
        const pct=Math.max(2,Math.round(v*100/max))
        return '<div class="hbar-row"><span class="hbar-label" title="'+esc(i[labelKey])+'">'+esc(i[labelKey])+'</span>'+
            '<div class="hbar-track"><div class="hbar-fill'+(warnTone?' warn':'')+'" style="width:'+pct+'%"></div></div>'+
            '<span class="hbar-num">'+v+'</span></div>'
    }).join('')+'</div>'
}
function reports(){
    const tabs=[7,30,90].map(n=>button(n+' 天','refresh('+n+')',periodDays===n)).join('')
    const csvLink='<a class="btn primary" download href="/api/stats/export?days='+periodDays+'">导出 CSV</a>'
    const mdLink='<a class="btn" download href="/api/stats/report?days='+periodDays+'">导出 Markdown</a>'
    const aiBtn=admin()?button('AI 生成评估报告',"go('ai','reports')"):''
    const sc=stats.scan_counts||{host:0,port:0,subdomain:0,web:0,nettool:0}
    const totalScans=sc.host+sc.port+sc.subdomain+sc.web+sc.nettool
    const portItems=(stats.ports||[]).map(p=>({label:p.protocol+'/'+p.port+' '+(p.service||''),n:p.n}))
    const roomItems=(stats.rooms_summary||[]).map(r=>({label:r.room+' ('+r.online+'/'+r.total+')',rate:r.online_rate}))
    const ast=stats.alert_stats||{open_high:0,open_mid:0,open_low:0,closed:0}
    const kpis='<div class="report-kpis">'+
        '<div class="card"><span>台账设备总数</span><strong>'+stats.total+'</strong></div>'+
        '<div class="card"><span>当前在线率</span><strong>'+stats.online_rate+'%</strong></div>'+
        '<div class="card"><span>已登记服务</span><strong>'+(stats.open_services_count??0)+'</strong></div>'+
        '<div class="card"><span>待处理告警</span><strong>'+stats.open_alerts+'</strong></div>'+
        '<div class="card"><span>累计探测任务</span><strong>'+totalScans+'</strong></div>'+
        '</div>'
    const trendBars=stats.trend.map(r=>'<i title="'+esc(r.date)+' · '+r.online_rate+'%（'+r.online+'/'+r.total+'）" style="height:'+Math.max(2,r.online_rate)+'%"></i>').join('')
    const trendCard=card('近 '+periodDays+' 天在线率趋势','<div class="bars bars-tall">'+trendBars+'</div><div class="between sub"><span>'+esc(stats.trend[0]?.date||'')+'</span><span>'+esc(stats.trend.at(-1)?.date||'')+'</span></div>')
    const alertKpi='<div class="kpi-mini"><div><strong>'+ast.open_high+'</strong><span>高危待处理</span></div>'+
        '<div><strong>'+ast.open_mid+'</strong><span>中危待处理</span></div>'+
        '<div><strong>'+ast.open_low+'</strong><span>低危待处理</span></div>'+
        '<div><strong>'+ast.closed+'</strong><span>已关闭</span></div></div>'
    const scanInfo=info([
        ['主机存活探测',sc.host+' 次'],
        ['端口扫描',sc.port+' 次'],
        ['子域名发现',sc.subdomain+' 次'],
        ['Web 指纹识别',sc.web+' 次'],
        ['网络命令工具',sc.nettool+' 次']
    ])
    const reversed=stats.trend.slice().reverse()
    page.innerHTML=strip(tabs+csvLink+mdLink+aiBtn)+kpis+
        split(
            trendCard+
            '<div class="detail-section">'+card('各机房在线率对比（%）',hbarChart(roomItems,'label','rate'))+'</div>'+
            '<div class="detail-section">'+card('开放端口 / 服务 Top 10',hbarChart(portItems,'label','n'))+'</div>'+
            '<div class="detail-section">'+card('Web 指纹组件 Top 10',hbarChart(stats.web_fingerprints||[],'name','n'))+'</div>'+
            '<div class="detail-section">'+card('每日登记明细','<div id="dailyTable"></div>')+'</div>',
            card('当前状态',info(Object.entries(stats.status)))+
            card('告警严重度分布',alertKpi)+
            card('资产重要程度',hbarChart(stats.importance||[],'importance','n',true))+
            card('资产分类',hbarChart(stats.kinds||[],'kind','n'))+
            card('信息收集统计',scanInfo)
        )
    pages($('dailyTable'),reversed,rows=>grid(['日期','总数','在线','在线率'],rows.map(r=>[esc(r.date),esc(r.total),esc(r.online),esc(r.online_rate+'%')])))
}
function accounts(key){
    const create=key==='users'
    const fields=create?'<label>用户名<input name="username" required maxlength="40" autocomplete="off"></label>':
        '<label>原密码<input type="password" name="old_password" required autocomplete="current-password"></label>'
    const form='<form id="accountForm">'+fields+
        '<label>新密码<input name="password" type="password" required minlength="8" maxlength="128" autocomplete="new-password"></label>'+
        '<label>确认密码<input name="confirm" type="password" required autocomplete="new-password"></label>'+
        '<p class="sub">8–128 位，包含大小写字母、数字和符号。</p>'+submitBtn(create?'创建普通用户':'修改密码并退出')+'</form>'
    page.innerHTML=split(card(create?'新建普通用户':'修改我的密码',form),
        card('当前账号',info([['用户名',user.username],['身份',admin()?'系统管理员':'普通用户']])+strip(create?button('修改我的密码',"go('profile')"):button('退出登录','logout()'))))
    bindForm('accountForm',async(data,form)=>{
        if(data.password!==data.confirm)throw Error('两次输入的密码不一致')
        const result=await api(create?'users':'password',data)
        form.reset()
        if(create){$('members').remove();userList();flash('已创建普通用户 '+result.username)}
        else signIn(result.message)
    })
}
function toolsPage(){
    page.innerHTML=card('数据编码、摘要与加密工具箱','<form id="convertForm"><div class="fields">'+
        '<label>方式<select name="method" id="toolMethod">'+
        '<optgroup label="编码转换"><option value="base64">Base64</option><option value="base32">Base32</option><option value="hex">Hex</option><option value="url">URL</option><option value="html">HTML 实体</option><option value="unicode">Unicode 转义</option><option value="rot13">ROT13</option></optgroup>'+
        '<optgroup label="对称加密"><option value="fernet">Fernet（系统密钥）</option><option value="aes_gcm">AES-GCM（自定义密钥）</option></optgroup>'+
        '<optgroup label="摘要与令牌"><option value="md5">MD5 摘要</option><option value="sha1">SHA-1 摘要</option><option value="sha256">SHA-256 摘要</option><option value="sha512">SHA-512 摘要</option><option value="hmac_sha256">HMAC-SHA256</option><option value="jwt_decode">JWT 解码</option></optgroup>'+
        '</select></label>'+
        '<label id="toolActionWrap">方向<select name="action" id="toolAction"><option value="encode">编码 / 加密 / 计算</option><option value="decode">解码 / 解密</option></select></label>'+
        '<label id="toolKeyWrap" hidden style="grid-column:1/-1">自定义密钥（AES-GCM / HMAC-SHA256 必填）<input name="key" id="toolKey" placeholder="输入自定义密钥字符串"></label>'+
        '<label>输入<textarea name="text" required></textarea></label><label>结果<textarea id="output" readonly></textarea></label></div>'+
        submitBtn('开始转换')+'</form>'+strip(button('用结果反向转换','reverseText()')))
    const syncTool=()=>{
        const m=$('toolMethod').value
        const isHash=['md5','sha1','sha256','sha512','hmac_sha256'].includes(m)
        const isJwt=m==='jwt_decode'
        $('toolKeyWrap').hidden=!['aes_gcm','hmac_sha256'].includes(m)
        $('toolActionWrap').hidden=isHash||isJwt
        if(isHash)$('toolAction').value='encode'
        if(isJwt)$('toolAction').value='decode'
    }
    $('toolMethod').onchange=syncTool
    syncTool()
    bindForm('convertForm',async(data,form)=>{
        const out=form.querySelector('#output')
        out.value=''
        const payload={method:data.method,action:data.action,text:data.text}
        if(['aes_gcm','hmac_sha256'].includes(data.method))payload.key=data.key
        out.value=(await api('convert',payload)).result
    })
}
function reverseText(){
    if(!$('output').value)return
    const f=$('convertForm')
    f.elements.text.value=$('output').value
    const a=f.elements.namedItem('action')
    a.value=a.value==='encode'?'decode':'encode'
    f.requestSubmit()
}

// 资产关联：支持「单设备关联图」与「全局机房/网段拓扑」双视图
let graphMode='device'
function relations(id){
    const safeId=String(id||'').replace(/[^0-9]/g,'')
    const switchBar=strip(
        button('单设备图谱',"graphMode='device';go('graph','"+safeId+"')",graphMode==='device')+
        button('全局拓扑总览',"graphMode='global';go('graph','"+safeId+"')",graphMode==='global')
    )
    if(!devices.length){page.innerHTML=switchBar+card('设备关系','暂无设备');return}
    if(graphMode==='global'){
        const connected=key=>graph.edges.filter(e=>e.source===key)
        const byRoom={}
        for(const d of devices){
            const r=d.room||'未分配机房'
            if(!byRoom[r])byRoom[r]=[]
            byRoom[r].push(d)
        }
        const cardsHtml=Object.entries(byRoom).map(([rname,items])=>
            '<div class="topo-room"><h3>'+esc(rname)+'（'+items.length+'）</h3>'+items.map(d=>{
                const es=connected('asset:'+d.id)
                const svcs=es.filter(e=>e.type==='服务').length
                const doms=es.filter(e=>e.type==='域名').length
                const webs=es.filter(e=>e.type==='Web').length
                return '<button class="topo-node" onclick="graphMode=\'device\';go(\'graph\','+d.id+')">'+
                    '<div><b>'+esc(d.asset_no)+' · '+esc(d.name)+'</b><small>'+esc(d.ip||'无 IP')+' · 域名 '+doms+' / 服务 '+svcs+' / Web '+webs+'</small></div>'+
                    badge(d.status)+'</button>'
            }).join('')+'</div>'
        ).join('')
        page.innerHTML=switchBar+card('全局资产拓扑总览（共 '+devices.length+' 台 / '+graph.edges.length+' 条关系）',
            '<input id="topoFilter" placeholder="搜索设备编号、名称、IP 或机房" style="margin-bottom:10px">'+
            '<div class="topo-grid" id="topoGrid">'+cardsHtml+'</div>')
        $('topoFilter').oninput=e=>{
            const q=e.target.value.trim().toLowerCase()
            $('topoGrid').querySelectorAll('.topo-node').forEach(btn=>{
                btn.hidden=q&&!btn.textContent.toLowerCase().includes(q)
            })
        }
        return
    }
    const d=devices.find(a=>a.id===Number(id))||devices[0]
    const nodeMap=new Map(graph.nodes.map(n=>[n.id,n]))
    const connected=key=>graph.edges.filter(e=>e.source===key)
    const nodes=connected('asset:'+d.id).map(e=>{
        const targetNode=nodeMap.get(e.target)||{name:e.target,kind:''}
        const cls=e.type==='服务'?'svc-node':e.type==='Web'?'web-node':''
        const children=connected(e.target).map(c=>{
            const cn=nodeMap.get(c.target)||{name:c.target}
            return '<li><span><small>'+esc(c.type)+'</small>'+esc(cn.name)+'</span></li>'
        })
        return '<li><span class="'+cls+'"><small>'+esc(e.type)+'</small>'+esc(targetNode.name)+'</span>'+(children.length?'<ul>'+children.join('')+'</ul>':'')+'</li>'
    })
    const ops=button('设备详情','detail('+d.id+')')+
        (admin()&&d.ip?button('立即测活','probeSingleAsset(this,'+d.id+')'):'')+
        (admin()?button('扫描端口',"go('portscan',"+d.id+")"):'')+
        (admin()&&d.ip?button('Web 识别',"go('webfp','"+esc(d.ip)+"')"):'')
    const tree='<div class="tree"><button onclick="detail('+d.id+')">'+icon('server')+esc(d.asset_no)+'</button>'+(nodes.length?'<ul>'+nodes.join('')+'</ul>':'<p>暂无关联（扫描端口/Web 或登记 DNS 后自动呈现）</p>')+'</div>'
    const list=devices.map(a=>button(esc(a.asset_no),"go('graph',"+a.id+")",a===d)).join('')
    page.innerHTML=switchBar+split(card(esc(d.name)+' · 关联图',strip(ops)+tree),card('选择设备',strip(list)))
}
