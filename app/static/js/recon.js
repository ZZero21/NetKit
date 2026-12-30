// 信息收集前端模块：主机存活、端口扫描、子域名发现、Web 指纹识别

let lastPortResult = null
let lastSubResult = null
let lastWebResult = null
let pendingSubWords = ''

function proxyWarnHtml(msg) {
    if (!msg) return ''
    return '<div class="warn-banner" role="alert"><b>⚠ 疑似 TUN / 透明代理干扰</b><p>' + esc(msg) + '</p></div>'
}

async function probeSingleAsset(btn, assetId) {
    return perform(btn, async () => {
        const prev = btn.textContent
        btn.textContent = '探测中…'
        try {
            const res = await api('assets/' + assetId + '/probe', { method: 'auto' })
            await saved(res.asset_no + '：' + res.status + '（' + res.reason + '）')
        } finally {
            btn.textContent = prev
        }
    })
}

async function probeAllLedger(btn, assetIds = null, label = '台账资产') {
    const withIp = assetIds
        ? devices.filter(d => assetIds.includes(d.id) && d.ip)
        : devices.filter(d => d.ip)
    if (!withIp.length) {
        flash('没有填写了 IP 的可探测设备')
        return
    }
    return perform(btn, async () => {
        const prev = btn.textContent
        btn.textContent = '探测中…'
        try {
            const payload = { method: 'auto', timeout: 1.0, update_status: true }
            if (assetIds && assetIds.length) payload.asset_ids = assetIds
            const res = await api('scan/hosts/ledger', payload)
            await refresh()
            if (res.proxy_warning) {
                flash(res.summary + '（注意：疑似 TUN 代理劫持，请关闭 TUN 后重测）')
            } else {
                flash(label + '：' + res.summary)
            }
        } finally {
            btn.textContent = prev
        }
    })
}

async function updateAutoProbe(selectEl) {
    const interval_min = Number(selectEl.value)
    selectEl.disabled = true
    try {
        monitorCfg = await api('monitor/config', { interval_min, method: monitorCfg?.method || 'auto' })
        flash(interval_min > 0 ? '已开启每 ' + interval_min + ' 分钟自动巡检' : '已关闭定时自动巡检')
        if (!$('home').hidden) dashboard()
    } catch (e) {
        warn(e)
        selectEl.value = String(monitorCfg?.interval_min || 0)
    } finally {
        selectEl.disabled = false
    }
}

function assetOptions(selectedId = '') {
    return '<option value="">不关联资产</option>' + devices.map(d =>
        '<option value="' + d.id + '"' + (String(d.id) === String(selectedId) ? ' selected' : '') + '>' +
        esc(d.asset_no + ' · ' + d.name + (d.ip ? ' (' + d.ip + ')' : '')) + '</option>'
    ).join('')
}

async function loadScanHistory(type, boxId, onPick) {
    const view = screenId
    const box = $(boxId)
    if (!box) return
    box.innerHTML = '<p class="sub">正在读取历史…</p>'
    try {
        const rows = await api('scans?type=' + encodeURIComponent(type) + '&limit=15')
        if (view !== screenId || !user || !$(boxId)) return
        if (!rows.length) {
            box.innerHTML = '<p class="sub">暂无历史记录</p>'
            return
        }
        box.innerHTML = rows.map(r =>
            '<div class="record"><div><b>' + esc(r.target) + '</b><p class="sub">' +
            esc(r.summary) + ' · ' + esc(stamp(r.created_at)) + '</p></div>' +
            '<div class="ops"><button class="btn" data-task="' + r.id + '">查看</button></div></div>'
        ).join('')
        box.querySelectorAll('button[data-task]').forEach(btn => {
            btn.onclick = () => perform(btn, async () => {
                const detail = await api('scans/' + btn.dataset.task)
                if (view !== screenId || !user) return
                onPick(detail.result, detail)
            })
        })
    } catch (e) {
        if (view === screenId && user && $(boxId)) box.textContent = e.message
    }
}

async function quickAddAsset(ip, name = '', kind = '服务器') {
    const defaultNo = 'AUTO-' + String(Date.now()).slice(-6)
    const assetNo = prompt('请输入资产编号：', defaultNo)
    if (!assetNo) return
    const assetName = prompt('请输入设备名称：', name || ip)
    if (!assetName) return
    try {
        const res = await api('assets', { asset_no: assetNo.trim(), name: assetName.trim(), kind, ip: ip || '' })
        await saved('已加入台账：' + assetNo, 'device?v=' + res.id)
    } catch (e) {
        warn(e)
    }
}

// ===== 1. 主机存活探测 =====
function hostScanPage(preset = '') {
    page.innerHTML = split(
        card('主机存活探测',
            '<form id="hostScanForm">' +
            '<label>探测目标（支持单 IP、范围 192.168.1.1-50、CIDR 192.168.1.0/24，逗号/换行分隔，最多 256 个）' +
            '<textarea name="targets" required style="height:96px" placeholder="例如：127.0.0.1 或 192.168.1.1-192.168.1.20">' + esc(preset) + '</textarea></label>' +
            '<div class="fields">' +
            '<label>探测方式<select name="method"><option value="auto">自动（ICMP 优先 + TCP 兜底）</option><option value="icmp">仅 ICMP Ping</option><option value="tcp">仅 TCP 常用端口</option></select></label>' +
            '<label>超时（秒）<input name="timeout" type="number" step="0.2" min="0.3" max="3" value="1.0"></label>' +
            '</div>' +
            '<div class="strip">' +
            '<button class="btn primary" type="submit">开始探测</button>' +
            '<button class="btn" type="button" id="probeLedgerBtn">一键巡检台账全部资产</button>' +
            '</div><p class="problem" role="alert"></p></form>' +
            '<div id="hostResult"></div>'
        ),
        card('最近探测记录', '<div id="hostHistory"></div>')
    )

    function renderHostResult(res) {
        const box = $('hostResult')
        if (!box || !res) return
        const rows = (res.hosts || []).map(h => {
            const linked = h.asset_id
                ? '<button class="link" onclick="detail(' + h.asset_id + ')">' + esc(h.asset_no) + '</button>'
                : (h.alive ? '<button class="link" onclick="quickAddAsset(\'' + esc(h.ip) + '\')">＋ 入库</button>' : '—')
            return [
                esc(h.ip),
                badge(h.alive ? '在线' : '离线'),
                esc((h.method || '').toUpperCase() + (h.open_port ? '/' + h.open_port : '')),
                esc(h.latency_ms != null ? h.latency_ms + ' ms' : '—'),
                linked
            ]
        })
        box.innerHTML = proxyWarnHtml(res.proxy_warning) +
            '<div class="scan-meta">' + badge(res.alive_count + ' / ' + res.total + ' 存活') +
            '<span class="sub">耗时 ' + esc(res.elapsed_ms) + ' ms</span></div>' +
            grid(['IP 地址', '状态', '方式', '延迟', '台账关联'], rows)
    }

    bindForm('hostScanForm', async data => {
        const res = await api('scan/hosts', {
            targets: data.targets,
            method: data.method,
            timeout: Number(data.timeout) || 1.0
        })
        renderHostResult(res)
        flash(res.summary)
        loadScanHistory('host', 'hostHistory', renderHostResult)
    })

    $('probeLedgerBtn').onclick = () => perform($('probeLedgerBtn'), async () => {
        if (!confirm('将探测台账中所有带 IP 的资产，并自动更新设备状态与告警，是否继续？')) return
        const f = $('hostScanForm')
        const res = await api('scan/hosts/ledger', {
            method: f.elements.method.value,
            timeout: Number(f.elements.timeout.value) || 1.0,
            update_status: true
        })
        renderHostResult(res)
        await refresh()
        flash(res.summary)
    })

    loadScanHistory('host', 'hostHistory', renderHostResult)
}

// ===== 2. 端口/服务扫描 =====
function portScanPage(preset = '') {
    const presetAsset = devices.find(d => String(d.id) === String(preset))
    const initialTarget = presetAsset ? presetAsset.ip : preset
    const initialAssetId = presetAsset ? presetAsset.id : ''

    page.innerHTML = split(
        card('端口与服务扫描',
            '<form id="portScanForm">' +
            '<div class="fields">' +
            '<label>目标 IP 或域名<input name="target" value="' + esc(initialTarget) + '" placeholder="如 127.0.0.1 或 example.com"></label>' +
            '<label>关联台账资产（可选）<select name="asset_id" id="portAssetSel">' + assetOptions(initialAssetId) + '</select></label>' +
            '<label>端口预设<select name="preset"><option value="common">常用端口（41 个）</option><option value="web">Web 端口（16 个）</option><option value="db">数据库/缓存（10 个）</option><option value="campus">校园网常用（18 个）</option></select></label>' +
            '<label>自定义端口（优先于预设，上限 1024）<input name="ports" placeholder="如 22,80,443,8000-8090"></label>' +
            '</div>' +
            '<div class="strip">' +
            '<label class="check-inline"><input type="checkbox" name="grab_banner" checked> 抓取服务 Banner</label>' +
            '<label class="check-inline"><input type="checkbox" name="sync_to_asset"> 扫描后同步至所选资产基线</label>' +
            '</div>' +
            submitBtn('开始扫描') + '</form>' +
            '<div id="portResult"></div>'
        ),
        card('最近扫描记录', '<div id="portHistory"></div>')
    )

    $('portAssetSel').onchange = e => {
        const d = devices.find(a => String(a.id) === e.target.value)
        if (d && d.ip) $('portScanForm').elements.target.value = d.ip
    }

    function renderPortResult(res) {
        lastPortResult = res
        const box = $('portResult')
        if (!box || !res) return
        const ops = []
        if (res.open_ports?.length) {
            ops.push('<button class="btn" id="syncPortBtn">同步开放端口到资产基线</button>')
        }
        if (res.task_id) {
            ops.push('<button class="btn" id="aiPortBtn">AI 风险研判</button>')
        }
        const rows = (res.open_ports || []).map(p => [
            '<b>' + esc(p.protocol + '/' + p.port) + '</b>',
            esc(p.service || 'Unknown'),
            esc(p.latency_ms + ' ms'),
            p.risk ? badge('高') + ' <small>' + esc(p.risk) + '</small>' : badge('正常'),
            '<span class="mono-sm">' + esc(p.banner || '—') + '</span>'
        ])
        box.innerHTML = proxyWarnHtml(res.proxy_warning) +
            '<div class="scan-meta">' +
            badge(res.open_count + ' 个开放 / ' + res.scanned_count + ' 已扫') +
            (res.risky_count ? '<span class="tag bad">高危端口 ' + res.risky_count + '</span>' : '') +
            '<span class="sub">目标 ' + esc(res.target) + ' · ' + esc(res.elapsed_ms) + ' ms</span>' +
            '</div>' +
            (ops.length ? '<div class="strip">' + ops.join('') + '</div>' : '') +
            (rows.length ? grid(['端口', '服务', '延迟', '风险提示', 'Banner 信息'], rows) : '<p class="empty">未发现开放端口</p>') +
            '<div id="portAiBox"></div>'

        if ($('syncPortBtn')) {
            $('syncPortBtn').onclick = () => perform($('syncPortBtn'), async () => {
                const aid = $('portAssetSel').value || res.asset_id
                if (!aid) throw Error('请先在上方下拉框选择要关联的台账资产')
                const out = await api('assets/' + aid + '/services/sync', { open_ports: res.open_ports })
                flash('已同步 ' + out.synced + ' 个端口到资产服务基线')
            })
        }
        if ($('aiPortBtn')) {
            $('aiPortBtn').onclick = () => perform($('aiPortBtn'), async () => {
                $('portAiBox').innerHTML = '<p class="sub">AI 正在分析暴露面…</p>'
                const out = await api('ai/discover', { mode: 'analyze_scan', task_id: res.task_id })
                $('portAiBox').innerHTML = '<div class="ai-box"><h3>AI 暴露面研判（' + esc(out.model) + '）</h3><div class="md-body">' + renderMarkdown(out.analysis) + '</div></div>'
            })
        }
    }

    bindForm('portScanForm', async data => {
        const payload = {
            target: data.target.trim(),
            asset_id: data.asset_id ? Number(data.asset_id) : null,
            preset: data.preset,
            ports: data.ports.trim(),
            grab_banner: !!data.grab_banner,
            sync_to_asset: !!data.sync_to_asset
        }
        const res = await api('scan/ports', payload)
        renderPortResult(res)
        flash(res.summary)
        loadScanHistory('port', 'portHistory', renderPortResult)
    })

    loadScanHistory('port', 'portHistory', renderPortResult)
}

// ===== 3. 子域名发现 =====
function subdomainPage(presetDomain = '') {
    const wordsInit = pendingSubWords
    pendingSubWords = ''
    page.innerHTML = split(
        card('子域名发现',
            '<form id="subForm">' +
            '<div class="fields">' +
            '<label>根域名<input name="domain" required value="' + esc(presetDomain) + '" placeholder="如 example.com"></label>' +
            '<label>自定义 DNS（可选 IP）<input name="nameserver" placeholder="默认使用系统 DNS"></label>' +
            '</div>' +
            '<label>自定义子域名前缀（空格/逗号/换行分隔，上限 300）' +
            '<textarea name="custom_words" id="subWords" style="height:96px" placeholder="portal, oa, jwgl, vpn...">' + esc(wordsInit) + '</textarea></label>' +
            '<div class="strip">' +
            '<label class="check-inline"><input type="checkbox" name="use_builtin" checked> 内置字典（170+ 常见前缀）</label>' +
            '<label class="check-inline"><input type="checkbox" name="use_crtsh"> 被动查询 crt.sh</label>' +
            '<button class="btn" type="button" id="aiSubBtn">AI 推荐字典</button>' +
            '</div>' +
            submitBtn('开始发现') + '</form>' +
            '<div id="subResult"></div>'
        ),
        card('最近发现记录', '<div id="subHistory"></div>')
    )

    $('aiSubBtn').onclick = () => perform($('aiSubBtn'), async () => {
        const domain = $('subForm').elements.domain.value.trim()
        if (!domain) throw Error('请先输入根域名')
        const scene = prompt('可选：简要描述业务/校园场景（便于 AI 推荐更精准的子域名）', '高校校园网与信息系统')
        if (scene === null) return
        const out = await api('ai/discover', { mode: 'subdomain_wordlist', domain, scene })
        const cur = $('subWords').value.trim()
        const merged = [...new Set([...(cur ? cur.split(/[\s,;]+/) : []), ...out.words])]
        $('subWords').value = merged.join(', ')
        flash('AI（' + out.model + '）已补充 ' + out.words.length + ' 个子域前缀')
    })

    function renderSubResult(res) {
        lastSubResult = res
        const box = $('subResult')
        if (!box || !res) return
        const warnBox = (res.wildcard_detected ? '<p class="tag orange">检测到泛解析（' + esc(res.wildcard_ips.join(', ')) + '），已自动过滤</p>' : '') +
            (res.crtsh_error ? '<p class="sub">crt.sh 提示：' + esc(res.crtsh_error) + '</p>' : '')
        const rows = (res.subdomains || []).map(s => {
            const firstIp = (s.a && s.a[0]) || (s.aaaa && s.aaaa[0]) || ''
            const ops = s.asset_id
                ? '<button class="link" onclick="detail(' + s.asset_id + ')">' + esc(s.asset_no) + '</button>' +
                  ' <button class="link" onclick="submitSubDns(' + s.asset_id + ',\'' + esc(s.subdomain) + '\',\'' + esc(firstIp) + '\')">登记DNS</button>'
                : (firstIp ? '<button class="link" onclick="quickAddAsset(\'' + esc(firstIp) + '\',\'' + esc(s.subdomain) + '\')">＋ 入库</button>' : '—')
            return [
                '<button class="link" onclick="go(\'webfp\',\'' + esc(s.subdomain) + '\')">' + esc(s.subdomain) + '</button>',
                esc((s.a || []).join(', ') || '—'),
                esc((s.cname || []).join(', ') || '—'),
                badge(s.source),
                ops
            ]
        })
        box.innerHTML = '<div class="scan-meta">' + badge('发现 ' + res.found_count + ' / 探测 ' + res.tested_count) +
            '<span class="sub">耗时 ' + esc(res.elapsed_ms) + ' ms</span></div>' + warnBox +
            (rows.length ? grid(['子域名（点击做 Web 识别）', 'A 记录', 'CNAME', '来源', '操作'], rows) : '<p class="empty">未发现有效子域名</p>')
    }

    bindForm('subForm', async data => {
        const res = await api('scan/subdomains', {
            domain: data.domain.trim(),
            nameserver: data.nameserver.trim(),
            custom_words: data.custom_words,
            use_builtin: !!data.use_builtin,
            use_crtsh: !!data.use_crtsh
        })
        renderSubResult(res)
        flash(res.summary)
        loadScanHistory('subdomain', 'subHistory', renderSubResult)
    })

    loadScanHistory('subdomain', 'subHistory', renderSubResult)
}

async function submitSubDns(assetId, fqdn, ip) {
    if (!ip) return warn(Error('没有可登记的 IP 记录'))
    try {
        const rr = ip.includes(':') ? 'AAAA' : 'A'
        const res = await api('assets/' + assetId + '/dns', {
            domain: fqdn, type: rr, values: [ip], source: '子域名发现'
        })
        await refresh()
        flash(res.state === '无变化' ? '记录无变化' : '已提交 DNS 变更，待审核')
    } catch (e) {
        warn(e)
    }
}

// ===== 4. Web 指纹识别 =====
function webFpPage(presetUrl = '') {
    page.innerHTML = split(
        card('Web 指纹识别',
            '<form id="webFpForm">' +
            '<div class="fields">' +
            '<label>目标 URL 或域名<input name="url" required value="' + esc(presetUrl) + '" placeholder="如 http://127.0.0.1:5000 或 example.com"></label>' +
            '<label>关联台账资产（可选）<select name="asset_id" id="webAssetSel">' + assetOptions() + '</select></label>' +
            '</div>' +
            '<div class="strip">' +
            '<label class="check-inline"><input type="checkbox" name="verify_tls" checked> 校验 TLS 证书</label>' +
            '<label class="check-inline"><input type="checkbox" name="save_to_asset"> 自动写入所选资产识别历史</label>' +
            '<label class="check-inline"><input type="checkbox" name="use_ai"> 同时启用 AI 深度分析</label>' +
            '</div>' +
            submitBtn('开始识别') + '</form>' +
            '<div id="webResult"></div>'
        ),
        card('最近识别记录', '<div id="webHistory"></div>')
    )

    function renderWebResult(res) {
        lastWebResult = res
        const box = $('webResult')
        if (!box || !res) return
        const fpCards = (res.fingerprints || []).map(f =>
            '<div class="fp-item"><div><b>' + esc(f.name) + (f.version ? ' ' + esc(f.version) : '') + '</b>' +
            ' <span class="tag">' + esc(f.category) + '</span></div><small class="sub">' + esc(f.evidence) + '</small></div>'
        ).join('') || '<p class="sub">规则引擎暂未命中已知组件</p>'

        const secRows = (res.security_headers || []).map(s => [
            esc(s.label),
            s.present ? badge('在线') : '<span class="tag bad">缺失</span>',
            '<span class="mono-sm">' + esc(s.value || '—') + '</span>'
        ])
        const hdrRows = Object.entries(res.headers || {}).map(([k, v]) => [esc(k), '<span class="mono-sm">' + esc(v) + '</span>'])
        const fav = res.favicon ? info([['Favicon URL', res.favicon.url], ['MD5', res.favicon.md5], ['MMH3 Hash', String(res.favicon.mmh3)]]) : '<p class="sub">未获取到 Favicon</p>'
        const tls = res.tls ? (res.tls.error ? '<p class="sub">TLS 信息获取失败：' + esc(res.tls.error) + '</p>' :
            info([['协议版本', res.tls.tls_version], ['主题 CN', res.tls.subject_cn], ['签发机构', res.tls.issuer_cn], ['有效期至', res.tls.not_after]])) : ''

        let aiHtml = ''
        if (res.ai_analysis) {
            aiHtml = res.ai_analysis.error
                ? '<div class="ai-box"><p class="problem">AI 分析失败：' + esc(res.ai_analysis.error) + '</p></div>'
                : '<div class="ai-box"><h3>AI 深度指纹分析（' + esc(res.ai_analysis.model) + '）</h3><div class="md-body">' + renderMarkdown(res.ai_analysis.analysis) + '</div></div>'
        }

        box.innerHTML = '<div class="scan-meta">' +
            badge(String(res.status_code)) +
            '<span class="sub">' + esc(res.final_url) + ' · ' + esc(res.elapsed_ms) + ' ms</span>' +
            '<button class="btn" type="button" id="aiWebBtn">AI 深度识别</button>' +
            '</div>' +
            info([['页面标题', res.title || '—'], ['Meta Generator', res.generator || '—'], ['Cookie 名（已脱敏）', (res.cookie_names || []).join(', ') || '无']]) +
            '<h3>命中组件（' + (res.fingerprints || []).length + '）</h3><div class="fp-grid">' + fpCards + '</div>' +
            '<div id="webAiBox">' + aiHtml + '</div>' +
            '<details><summary>安全响应头检查</summary>' + grid(['检查项', '状态', '当前值'], secRows) + '</details>' +
            (tls ? '<details><summary>TLS 证书信息</summary>' + tls + '</details>' : '') +
            '<details><summary>Favicon 指纹哈希</summary>' + fav + '</details>' +
            '<details><summary>完整脱敏响应头</summary>' + grid(['Header', '值'], hdrRows) + '</details>'

        $('aiWebBtn').onclick = () => perform($('aiWebBtn'), async () => {
            $('webAiBox').innerHTML = '<p class="sub">AI 正在深度分析站点特征…</p>'
            const out = await api('ai/fingerprint', { telemetry: res })
            $('webAiBox').innerHTML = '<div class="ai-box"><h3>AI 深度指纹分析（' + esc(out.model) + '）</h3><div class="md-body">' + renderMarkdown(out.analysis) + '</div></div>'
        })
    }

    bindForm('webFpForm', async data => {
        const res = await api('scan/web', {
            url: data.url.trim(),
            asset_id: data.asset_id ? Number(data.asset_id) : null,
            verify_tls: !!data.verify_tls,
            save_to_asset: !!data.save_to_asset,
            use_ai: !!data.use_ai
        })
        renderWebResult(res)
        flash(res.summary)
        loadScanHistory('web', 'webHistory', renderWebResult)
    })

    loadScanHistory('web', 'webHistory', renderWebResult)
}
