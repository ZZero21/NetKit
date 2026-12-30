// AI 大模型助手模块：OpenAI 兼容配置、报告生成、台账问答与智能提取、资产发现辅助

// 先做 HTML 转义，再进行轻量 Markdown 渲染，杜绝 XSS。
function renderMarkdown(md) {
    let text = esc(String(md ?? ''))
    const blocks = []
    text = text.replace(/```[\w-]*\n([\s\S]*?)```/g, (_, code) => {
        const id = blocks.length
        blocks.push('<pre><code>' + code + '</code></pre>')
        return '@@CODEBLOCK' + id + '@@'
    })
    const lines = text.split('\n')
    let html = ''
    let inUl = false
    let inTable = false
    const closeLists = () => {
        if (inUl) { html += '</ul>'; inUl = false }
        if (inTable) { html += '</tbody></table></div>'; inTable = false }
    }
    const inline = s => s
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')

    for (let i = 0; i < lines.length; i++) {
        const raw = lines[i]
        const trimmed = raw.trim()
        if (!trimmed) { closeLists(); continue }
        if (trimmed.startsWith('@@CODEBLOCK') && trimmed.endsWith('@@')) {
            closeLists()
            const idx = Number(trimmed.replace(/[^0-9]/g, ''))
            html += blocks[idx] || ''
            continue
        }
        if (/^\|.+\|$/.test(trimmed)) {
            if (/^\|[\s\-:|]+\|$/.test(trimmed)) continue
            const cells = trimmed.slice(1, -1).split('|').map(c => inline(c.trim()))
            if (!inTable) {
                closeLists()
                const isHead = i + 1 < lines.length && /^\|[\s\-:|]+\|$/.test(lines[i + 1].trim())
                html += '<div class="scroll"><table>'
                if (isHead) {
                    html += '<thead><tr>' + cells.map(c => '<th>' + c + '</th>').join('') + '</tr></thead><tbody>'
                } else {
                    html += '<tbody><tr>' + cells.map(c => '<td>' + c + '</td>').join('') + '</tr>'
                }
                inTable = true
            } else {
                html += '<tr>' + cells.map(c => '<td>' + c + '</td>').join('') + '</tr>'
            }
            continue
        }
        if (inTable) { html += '</tbody></table></div>'; inTable = false }
        const hm = trimmed.match(/^(#{1,4})\s+(.+)$/)
        if (hm) {
            closeLists()
            const lvl = Math.min(4, hm[1].length + 1)
            html += '<h' + lvl + '>' + inline(hm[2]) + '</h' + lvl + '>'
            continue
        }
        if (/^[-*]\s+/.test(trimmed)) {
            if (!inUl) { html += '<ul>'; inUl = true }
            html += '<li>' + inline(trimmed.replace(/^[-*]\s+/, '')) + '</li>'
            continue
        }
        if (/^\d+\.\s+/.test(trimmed)) {
            if (!inUl) { html += '<ul>'; inUl = true }
            html += '<li>' + inline(trimmed.replace(/^\d+\.\s+/, '')) + '</li>'
            continue
        }
        if (trimmed.startsWith('&gt;')) {
            closeLists()
            html += '<blockquote>' + inline(trimmed.replace(/^&gt;\s?/, '')) + '</blockquote>'
            continue
        }
        closeLists()
        html += '<p>' + inline(trimmed) + '</p>'
    }
    closeLists()
    return html
}

const LLM_PRESETS = [
    ['OpenAI', 'https://api.openai.com/v1', 'gpt-4o-mini'],
    ['DeepSeek', 'https://api.deepseek.com/v1', 'deepseek-chat'],
    ['SiliconFlow', 'https://api.siliconflow.cn/v1', 'Qwen/Qwen2.5-7B-Instruct'],
    ['Ollama 本地', 'http://127.0.0.1:11434/v1', 'qwen2.5:7b']
]

function aiPage(tab = 'config') {
    const activeTab = ['config', 'reports', 'ledger', 'discover'].includes(tab) ? tab : 'config'
    const tabs = [
        ['config', '模型配置'],
        ['reports', 'AI 报告生成'],
        ['ledger', 'AI 台账助手'],
        ['discover', 'AI 资产发现']
    ].map(([k, label]) => button(label, "go('ai','" + k + "')", k === activeTab)).join('')

    page.innerHTML = strip(tabs) + '<div id="aiTabBody"></div>'
    if (activeTab === 'config') aiConfigTab()
    if (activeTab === 'reports') aiReportsTab()
    if (activeTab === 'ledger') aiLedgerTab()
    if (activeTab === 'discover') aiDiscoverTab()
}

async function aiConfigTab() {
    const view = screenId
    const body = $('aiTabBody')
    body.innerHTML = card('OpenAI 兼容大模型配置', '<p class="sub">正在读取当前配置…</p>')
    try {
        const cfg = await api('ai/config')
        if (view !== screenId || !user) return
        const presetBtns = LLM_PRESETS.map(([name, url, model]) =>
            '<button class="btn" type="button" data-url="' + esc(url) + '" data-model="' + esc(model) + '">' + esc(name) + '</button>'
        ).join('')

        body.innerHTML = split(
            card('OpenAI 兼容接口设置',
                '<p class="sub">支持任意 OpenAI 兼容服务（OpenAI / DeepSeek / SiliconFlow / OneAPI / vLLM / Ollama 等），可自由填写地址与模型名。</p>' +
                '<div class="strip preset-bar"><span class="sub">常用预设：</span>' + presetBtns + '</div>' +
                '<form id="aiCfgForm">' +
                '<label>API 地址（Base URL）<input name="base_url" id="aiBaseUrl" value="' + esc(cfg.base_url) + '" placeholder="例如 https://api.openai.com/v1 或 http://127.0.0.1:11434/v1"></label>' +
                '<label>API Key（留空表示保留已保存密钥；本地 Ollama 可留空）<input name="api_key" id="aiApiKey" type="password" autocomplete="new-password" placeholder="' + (cfg.has_api_key ? '已保存：' + esc(cfg.api_key_masked) : 'sk-...') + '"></label>' +
                '<label class="check-inline" style="margin-top:8px"><input type="checkbox" name="clear_api_key" id="aiClearKey"> 清空已保存的 API Key</label>' +
                '<label>模型名称（可手动输入任意模型名，也可点击下方获取列表）<input name="model" id="aiModel" value="' + esc(cfg.model) + '" placeholder="例如 gpt-4o-mini、deepseek-chat、qwen2.5:7b"></label>' +
                '<div class="strip"><button class="btn" type="button" id="fetchModelsBtn">获取模型列表</button><select id="modelPick" hidden style="max-width:300px"></select></div>' +
                '<div class="fields">' +
                '<label>温度（0–2）<input name="temperature" id="aiTemp" type="number" step="0.1" min="0" max="2" value="' + esc(cfg.temperature) + '"></label>' +
                '<label>超时时间（秒）<input name="timeout_sec" id="aiTimeout" type="number" min="5" max="180" value="' + esc(cfg.timeout_sec) + '"></label>' +
                '</div>' +
                '<div class="strip"><button class="btn primary" type="submit">保存配置</button><button class="btn" type="button" id="testAiBtn">测试连接</button></div>' +
                '<p class="problem" role="alert"></p></form>' +
                '<div id="aiTestResult"></div>'
            ),
            card('当前状态',
                info([
                    ['配置状态', cfg.configured ? '已就绪' : '未完成'],
                    ['配置来源', cfg.source === 'db' ? '数据库（网页设置）' : '环境变量'],
                    ['当前模型', cfg.model || '未设置'],
                    ['密钥状态', cfg.has_api_key ? cfg.api_key_masked : '未设置'],
                    ['最近更新', cfg.updated_at ? stamp(cfg.updated_at) : '—']
                ])
            )
        )

        body.querySelectorAll('.preset-bar button').forEach(btn => {
            btn.onclick = () => {
                $('aiBaseUrl').value = btn.dataset.url
                $('aiModel').value = btn.dataset.model
                flash('已填入 ' + btn.textContent + ' 预设，可按需修改后保存')
            }
        })

        const draftPayload = () => ({
            base_url: $('aiBaseUrl').value.trim(),
            api_key: $('aiApiKey').value.trim(),
            model: $('aiModel').value.trim(),
            temperature: Number($('aiTemp').value),
            timeout_sec: Number($('aiTimeout').value)
        })

        $('fetchModelsBtn').onclick = () => perform($('fetchModelsBtn'), async () => {
            const res = await api('ai/models', draftPayload())
            const pick = $('modelPick')
            if (!res.models.length) {
                pick.hidden = true
                return flash('接口未返回模型列表，请手动输入模型名')
            }
            pick.innerHTML = '<option value="">选择获取到的模型（' + res.models.length + '）</option>' +
                res.models.map(m => '<option value="' + esc(m) + '">' + esc(m) + '</option>').join('')
            pick.hidden = false
            pick.onchange = () => { if (pick.value) $('aiModel').value = pick.value }
            flash('成功获取 ' + res.models.length + ' 个模型（' + res.latency_ms + ' ms）')
        })

        $('testAiBtn').onclick = () => perform($('testAiBtn'), async () => {
            $('aiTestResult').innerHTML = '<p class="sub">正在测试大模型连通性…</p>'
            const res = await api('ai/test', draftPayload())
            $('aiTestResult').innerHTML = '<div class="ai-box"><p>' + badge('在线') + ' <b>' + esc(res.model) + '</b> · ' +
                esc(res.latency_ms) + ' ms</p><p class="sub">模型回复：' + esc(res.reply) + '</p></div>'
        })

        bindForm('aiCfgForm', async () => {
            await api('ai/config', {
                ...draftPayload(),
                clear_api_key: $('aiClearKey').checked
            })
            flash('大模型配置已保存（API Key 已加密存储）')
            aiConfigTab()
        })
    } catch (e) {
        if (view === screenId && user) body.innerHTML = card('配置读取失败', '<p class="problem">' + esc(e.message) + '</p>')
    }
}

async function aiReportsTab() {
    const view = screenId
    const body = $('aiTabBody')
    body.innerHTML = split(
        card('生成与预览评估报告',
            '<form id="aiReportForm"><div class="fields">' +
            '<label>统计周期<select name="days"><option value="7">最近 7 天</option><option value="30" selected>最近 30 天</option><option value="90">最近 90 天</option></select></label>' +
            '<label>补充关注点（可选）<input name="focus" placeholder="例如：重点关注高危端口与离线核心设备"></label>' +
            '</div>' + submitBtn('生成 AI 安全评估报告') + '</form>' +
            '<div id="aiReportPreview" style="margin-top:18px"><p class="sub">点击上方按钮生成报告，或在右侧选择历史报告查看。</p></div>'
        ),
        card('历史报告', '<div id="aiReportList"><p class="sub">正在读取…</p></div>')
    )

    function showReport(r) {
        const box = $('aiReportPreview')
        if (!box || !r) return
        box.innerHTML = '<div class="between"><h3>' + esc(r.title) + '</h3>' +
            '<div class="ops"><button class="btn" id="dlReportBtn">下载 .md</button><button class="btn" id="delReportBtn">删除</button></div></div>' +
            '<p class="sub">模型：' + esc(r.model || '—') + ' · 生成于 ' + esc(stamp(r.created_at)) + '</p>' +
            '<div class="ai-box md-body">' + renderMarkdown(r.content) + '</div>'
        $('dlReportBtn').onclick = () => {
            const a = document.createElement('a')
            a.href = URL.createObjectURL(new Blob([r.content], { type: 'text/markdown;charset=utf-8' }))
            a.download = 'netkit-ai-report-' + r.id + '.md'
            a.click()
            setTimeout(() => URL.revokeObjectURL(a.href), 2000)
        }
        $('delReportBtn').onclick = () => perform($('delReportBtn'), async () => {
            if (!confirm('确认删除这份报告？')) return
            await api('ai/reports/' + r.id, {}, 'DELETE')
            box.innerHTML = '<p class="sub">已删除报告</p>'
            loadReports()
        })
    }

    async function loadReports() {
        try {
            const rows = await api('ai/reports')
            if (view !== screenId || !user || !$('aiReportList')) return
            if (!rows.length) {
                $('aiReportList').innerHTML = '<p class="sub">暂无历史报告</p>'
                return
            }
            $('aiReportList').innerHTML = rows.map(r =>
                '<div class="record"><div><b>' + esc(r.title) + '</b><p class="sub">' + esc(r.model) + ' · ' + esc(stamp(r.created_at)) + '</p></div>' +
                '<div class="ops"><button class="btn" data-rid="' + r.id + '">查看</button></div></div>'
            ).join('')
            $('aiReportList').querySelectorAll('button[data-rid]').forEach(btn => {
                btn.onclick = () => perform(btn, async () => {
                    showReport(await api('ai/reports/' + btn.dataset.rid))
                })
            })
        } catch (e) {
            if ($('aiReportList')) $('aiReportList').textContent = e.message
        }
    }

    bindForm('aiReportForm', async data => {
        $('aiReportPreview').innerHTML = '<p class="sub">正在汇总实时数据并调用大模型生成报告，请稍候…</p>'
        const report = await api('ai/reports', { days: data.days, focus: data.focus })
        showReport(report)
        loadReports()
        flash('AI 安全评估报告已生成')
    })

    loadReports()
}

function aiLedgerTab() {
    const body = $('aiTabBody')
    body.innerHTML = split(
        card('台账智能问答（已脱敏）',
            '<p class="sub">AI 仅读取脱敏后的设备、端口、告警和 DNS 统计快照，不会发送联系人隐私。</p>' +
            '<div class="strip">' +
            button('当前最需优先处理的风险是什么？', "askQuickLedger('当前最需优先处理的风险是什么？')") +
            button('总结机房在线情况与资产结构', "askQuickLedger('请总结当前机房在线情况与资产结构，并提出盘点建议')") +
            button('给出开放端口加固建议', "askQuickLedger('请结合当前开放端口和 Web 指纹情况给出安全加固建议')") +
            '</div>' +
            '<form id="aiChatForm"><label>向 AI 提问<textarea name="question" id="aiQuestion" required style="height:88px" placeholder="例如：哪些核心设备存在未处理告警？"></textarea></label>' +
            submitBtn('发送提问') + '</form>' +
            '<div id="aiChatAnswer"></div>'
        ),
        card('文本智能提取资产',
            '<p class="sub">粘贴非结构化文本或表格记录，AI 自动抽取为标准资产台账条目，确认后可一键批量入库。</p>' +
            '<form id="aiExtractForm"><label>原始文本<textarea name="text" required style="height:140px" placeholder="例：博北408 3号位 新增教学服务器 IP 192.168.10.20 核心设备 编号 SRV-02 联系人张老师13800138000"></textarea></label>' +
            submitBtn('智能提取') + '</form>' +
            '<div id="aiExtractBox"></div>'
        )
    )

    bindForm('aiChatForm', async data => {
        $('aiChatAnswer').innerHTML = '<p class="sub">AI 正在分析台账数据…</p>'
        const res = await api('ai/ledger', { mode: 'chat', question: data.question })
        $('aiChatAnswer').innerHTML = '<div class="ai-box"><h3>AI 回答（' + esc(res.model) + ' · ' + esc(res.latency_ms) + ' ms）</h3><div class="md-body">' + renderMarkdown(res.answer) + '</div></div>'
    })

    bindForm('aiExtractForm', async data => {
        $('aiExtractBox').innerHTML = '<p class="sub">AI 正在提取结构化资产…</p>'
        const res = await api('ai/ledger', { mode: 'extract_assets', text: data.text })
        const items = res.assets || []
        if (!items.length) {
            $('aiExtractBox').innerHTML = '<p class="sub">未能识别出有效资产</p>'
            return
        }
        const rows = items.map((a, i) => [
            '<input type="checkbox" class="ext-chk" data-idx="' + i + '" checked>',
            esc(a.asset_no), esc(a.name), esc(a.kind), esc(a.ip || '—'), esc(a.room || '—'), esc(a.importance)
        ])
        $('aiExtractBox').innerHTML = '<div class="ai-box">' +
            '<p class="sub">共提取 ' + items.length + ' 条资产（' + esc(res.model) + '）</p>' +
            grid(['选择', '编号', '名称', '类型', 'IP', '机房', '等级'], rows) +
            '<div class="strip"><button class="btn primary" type="button" id="batchAddExtBtn">批量导入勾选资产</button></div></div>'

        $('batchAddExtBtn').onclick = () => perform($('batchAddExtBtn'), async () => {
            const picked = [...$('aiExtractBox').querySelectorAll('.ext-chk:checked')].map(c => items[Number(c.dataset.idx)])
            if (!picked.length) throw Error('请至少勾选一条资产')
            let ok = 0
            const errs = []
            for (const item of picked) {
                try {
                    await api('assets', item)
                    ok++
                } catch (e) {
                    errs.push(item.asset_no + '：' + e.message)
                }
            }
            await refresh()
            flash('成功导入 ' + ok + ' 台' + (errs.length ? '，失败 ' + errs.length + ' 台：' + errs[0] : ''))
        })
    })
}

function askQuickLedger(q) {
    const el = $('aiQuestion')
    if (!el) return
    el.value = q
    $('aiChatForm').requestSubmit()
}

async function aiDiscoverTab() {
    const view = screenId
    const body = $('aiTabBody')
    body.innerHTML = split(
        card('AI 子域字典生成',
            '<form id="aiWordForm">' +
            '<label>目标根域名<input name="domain" required placeholder="例如 campus.edu.cn"></label>' +
            '<label>业务/场景描述<input name="scene" value="高校校园网、教务系统与实验室服务"></label>' +
            submitBtn('生成推荐前缀') + '</form>' +
            '<div id="aiWordResult"></div>'
        ),
        card('扫描结果 AI 解读',
            '<p class="sub">选择最近一次信息收集记录，让 AI 分析暴露面与资产重要程度。</p>' +
            '<div id="aiScanList"><p class="sub">正在读取扫描记录…</p></div>' +
            '<div id="aiScanAnalysis"></div>'
        )
    )

    bindForm('aiWordForm', async data => {
        $('aiWordResult').innerHTML = '<p class="sub">正在生成子域字典…</p>'
        const res = await api('ai/discover', { mode: 'subdomain_wordlist', domain: data.domain, scene: data.scene })
        $('aiWordResult').innerHTML = '<div class="ai-box">' +
            '<p class="sub">共生成 ' + res.words.length + ' 个前缀（' + esc(res.model) + '）</p>' +
            '<pre>' + esc(res.words.join(', ')) + '</pre>' +
            '<button class="btn primary" type="button" id="jumpSubBtn">携带此字典前往子域名发现</button></div>'
        $('jumpSubBtn').onclick = () => {
            pendingSubWords = res.words.join(', ')
            go('subdomain', data.domain)
        }
    })

    try {
        const scans = await api('scans?limit=15')
        if (view !== screenId || !user || !$('aiScanList')) return
        if (!scans.length) {
            $('aiScanList').innerHTML = '<p class="sub">暂无扫描记录，请先执行主机/端口/子域名/Web 探测</p>'
            return
        }
        $('aiScanList').innerHTML = scans.map(s =>
            '<div class="record"><div><b>[' + esc(s.task_type) + '] ' + esc(s.target) + '</b><p class="sub">' + esc(s.summary) + '</p></div>' +
            '<div class="ops"><button class="btn" data-sid="' + s.id + '">AI 解读</button></div></div>'
        ).join('')
        $('aiScanList').querySelectorAll('button[data-sid]').forEach(btn => {
            btn.onclick = () => perform(btn, async () => {
                $('aiScanAnalysis').innerHTML = '<p class="sub">AI 正在解读扫描结果…</p>'
                const out = await api('ai/discover', { mode: 'analyze_scan', task_id: Number(btn.dataset.sid) })
                $('aiScanAnalysis').innerHTML = '<div class="ai-box"><h3>AI 分析结果（' + esc(out.model) + '）</h3><div class="md-body">' + renderMarkdown(out.analysis) + '</div></div>'
            })
        })
    } catch (e) {
        if ($('aiScanList')) $('aiScanList').textContent = e.message
    }
}
