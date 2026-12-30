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
    page.insertAdjacentHTML('afterbegin',strip(button('＋ 新增资产',"go('edit')",true)+button('批量导入',"go('upload')")+button('回收站',"go('recycle')")))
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
    page.innerHTML=card(id?'编辑资产':'新增资产','<form id="editForm"><div class="fields">'+fields.join('')+'</div>'+submitBtn('保存资产')+'</form>')+strip(button('取消',id?'detail('+d.id+')':'assets()'))
    for(const k in columns)if(d[k]!=null)$('editForm').elements.namedItem(k).value=d[k]
    bindForm('editForm',async data=>{
        const out=id?await api('assets/'+d.id,data,'PATCH'):await api('assets',data)
        await saved('资产已保存','device?v='+out.id)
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
    page.innerHTML=strip(button('返回台账','assets()'))+card('回收站','<div id="bin">正在读取…</div>')
    try{
        const rows=await api('recycle')
        if(view!==screenId||!user)return
        $('bin').innerHTML=rows.map(d=>line(d.asset_no+' · '+d.name,'恢复后状态将重置为未知',button('恢复','restore(this,'+d.id+')'))).join('')||'回收站为空'
    }catch(e){if(view===screenId&&user)$('bin').textContent=e.message}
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
    if(admin())buttons+=button('编辑资产',"go('edit',"+d.id+")",true)+button('移入回收站','removeDevice(this,'+d.id+')')
    page.innerHTML=head(symbol(d),esc(d.name),esc(d.asset_no)+' · '+esc(d.status))+strip(buttons)+
        split(card('资产信息',info(Object.keys(columns).map(k=>[columns[k],d[k]||'—']))),'<div id="timeline">正在读取…</div>')
    try{
        const r=await api('assets/'+d.id)
        if(view!==screenId||!user)return
        const form='<form id="stateForm"><label>设备状态<select name="status"><option>在线</option><option>离线</option><option>异常</option><option>未知</option></select></label><label>登记原因<input name="reason" maxlength="160" required></label>'+submitBtn('登记状态')+'</form>'
        $('timeline').innerHTML=(admin()?card('状态登记',form):'')+card('状态历史',r.history.map(h=>line(h.status+' · '+h.reason,stamp(h.checked_at))).join('')||'暂无记录')
        if(admin()){
            $('stateForm').elements.status.value=r.status
            bindForm('stateForm',async data=>{
                await api('assets/'+d.id+'/status',data)
                await saved('状态已登记')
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
function health(id){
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
    page.innerHTML=strip(button('一键体检','runCheck(this)',true)+'<span class="sub">读取运行 NetKit 的主机配置</span>')+
        split(card('体检结果',report),card('最近 20 次体检',strip(tabs)||'暂无记录'))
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
function reports(){
    const tabs=[7,30,90].map(n=>button(n+' 天','refresh('+n+')',periodDays===n)).join('')
    const link='<a class="btn primary" download href="/api/stats/export?days='+periodDays+'">导出 CSV</a>'
    const rows=stats.trend.slice().reverse().map(r=>'<tr><td>'+esc(r.date)+'</td><td>'+r.total+'</td><td>'+r.online+'</td><td>'+r.online_rate+'%</td></tr>')
    page.innerHTML=strip(tabs+link)+split(card('每日登记情况','<table><thead><tr><th>日期</th><th>总数</th><th>在线</th><th>在线率</th></tr></thead><tbody>'+rows.join('')+'</tbody></table>'),
        card('当前状态',info(Object.entries(stats.status)))+card('资产分类',info(stats.kinds.map(k=>[k.kind,k.n+' 台']))))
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
    page.innerHTML=card('文本转换','<form id="convertForm"><div class="fields">'+
        '<label>方式<select name="method"><option value="base64">Base64</option><option value="hex">Hex</option><option value="url">URL</option><option value="fernet">Fernet</option></select></label>'+
        '<label>方向<select name="action"><option value="encode">编码 / 加密</option><option value="decode">解码 / 解密</option></select></label>'+
        '<label>输入<textarea name="text" required></textarea></label><label>结果<textarea id="output" readonly></textarea></label></div>'+
        submitBtn('开始转换')+'</form>'+strip(button('用结果反向转换','reverseText()')))
    bindForm('convertForm',async(data,form)=>{
        const out=form.querySelector('#output')
        out.value=''
        out.value=(await api('convert',data)).result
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

// 只画所选设备已经登记的关系，域名再展开一层。
function relations(id){
    const d=devices.find(a=>a.id===Number(id))||devices[0]
    if(!d){page.innerHTML=card('设备关系','暂无设备');return}
    const names=new Map(graph.nodes.map(n=>[n.id,n.name]))
    const connected=key=>graph.edges.filter(e=>e.source===key)
    const nodes=connected('asset:'+d.id).map(e=>{
        const children=connected(e.target).map(c=>'<li><span><small>'+esc(c.type)+'</small>'+esc(names.get(c.target))+'</span></li>')
        return '<li><span><small>'+esc(e.type)+'</small>'+esc(names.get(e.target))+'</span>'+(children.length?'<ul>'+children.join('')+'</ul>':'')+'</li>'
    })
    const tree='<div class="tree"><button onclick="detail('+d.id+')">'+icon('server')+esc(d.asset_no)+'</button>'+(nodes.length?'<ul>'+nodes.join('')+'</ul>':'<p>暂无关联</p>')+'</div>'
    const list=devices.map(a=>button(esc(a.asset_no),"go('graph',"+a.id+")",a===d)).join('')
    page.innerHTML=split(card(esc(d.name)+' · 关联图',tree),card('选择设备',strip(list)))
}
