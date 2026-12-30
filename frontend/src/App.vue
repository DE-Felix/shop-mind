<script setup>
import { ref, nextTick, onMounted } from 'vue'
import { AudioLines, Headphones, Truck, PackageOpen, ArrowUp, Plus, UserRound, X, Square,
  MessageCircle, History, LogOut, Menu, ArrowUpRight, BookOpen, Headset, RefreshCw } from 'lucide-vue-next'
import {call, readEvents} from './api/client'
import ReturnForm from './components/ReturnForm.vue'
import Earbuds from './Earbuds.vue'

const token = ref(''), signed = ref(false), threads = ref([]), cid = ref('')
const rows = ref([]), question = ref(''), error = ref(''), busy = ref(false), status = ref('')
const generation = ref(null)
const feed = ref(null), input = ref(null), menu = ref(false), login = ref(false)
const choices = [
  [Headphones, '帮我选耳机', '500元以内推荐耳机'],
  [Truck, '查订单物流', '帮我查一下我的全部订单'],
  [PackageOpen, '退货与售后', '耳机能退吗']
]
const actions = {search_knowledge:'查阅商品资料',search_products:'查询在售商品',get_orders:'核对订单',
  compare_products:'对比商品',check_inventory:'查询库存',get_logistics:'查询包裹'}
// retry 保存当前错误对应的恢复操作；queued 暂存登录前提交的问题，验证成功后才发送。
let retry = null, queued = ''

async function refresh() { threads.value = await call('') }
async function scroll(force = false) {
  const el = feed.value
  // 只在用户靠近底部时跟随流式回复，避免新片段打断向上翻阅。切换会话时可强制定位到底部。
  if (!el || (!force && el.scrollHeight-el.scrollTop-el.clientHeight > 130)) return
  await nextTick()
  el.scrollTop = el.scrollHeight
}
function clear() {
  cid.value = ''
  sessionStorage.removeItem('chat')
  rows.value = []
  menu.value = false
  question.value = error.value = ''
  retry = null
}
function logout() {
  sessionStorage.removeItem('token')
  clear()
  token.value = queued = ''
  signed.value = false
  threads.value = []
}
async function restore(id) {
  // 按游标取完整历史，只有最后一轮的操作卡可以继续使用。
  let cursor = 0, all = []
  while (true) {
    const page = await call('/'+id+'/messages?limit=100&after='+cursor)
    all.push(...page.messages)
    if (page.messages.length < 100) break
    cursor = page.next_after
  }
  clear()
  cid.value = id
  rows.value = all
  sessionStorage.setItem('chat', id)
  await scroll(true)
}
function failure(e) {
  error.value = e instanceof TypeError ? '连接失败，请检查本机客服服务是否启动。' : e.message
}
async function openChat(id) {
  if (busy.value) return
  busy.value = true
  try { await restore(id) } catch(e) { failure(e) } finally { busy.value = false }
}
async function connect() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  // 仅在当前标签页存放本地演示凭证，不写入源码、网址或日志。
  if (token.value) sessionStorage.setItem('token',token.value.trim())
  try {
    await refresh()
    signed.value = true
    login.value = false
    token.value = ''
    // 先确认旧会话仍在当前账号的列表中，再用标签页保存的 ID 读取历史。
    const saved = sessionStorage.getItem('chat')
    if (saved && threads.value.some(t=>t.id===saved)) await restore(saved)
  } catch(e) {
    sessionStorage.removeItem('token')
    signed.value = false
    login.value = true
    failure(e)
  } finally { busy.value = false }
  if (signed.value && queued) {
    const q = queued
    queued = ''
    await send(q)
  }
}

async function send(text, requestId = crypto.randomUUID()) {
  const message = text.trim()
  if (!message || busy.value) return
  if (!signed.value) { queued = message; login.value = true; return }
  busy.value = true
  error.value = question.value = ''
  retry = null
  status.value = '正在处理'
  const controller = new AbortController()
  generation.value = controller
  const {signal} = controller
  // 先显示本轮问答占位。记下起点，断流时可只撤下这一轮，保留之前的消息。
  const before = rows.value.length
  rows.value.push({role:'user',content:message}, {role:'assistant',content:'',events:[]})
  const reply = rows.value.at(-1)
  scroll(true)
  try {
    if (!cid.value) {
      cid.value = (await call('',{}, {signal})).conversation_id
      sessionStorage.setItem('chat',cid.value)
    }
    // 文本增量拼入当前气泡，工具状态只在生成期间展示，引用和操作卡则随消息保存到 events。
    function onEvent(type, data) {
      if (type === 'delta') reply.content += data.text
      else if (type === 'status') status.value = actions[data.tool] || '正在查询'
      else if (type === 'done') generation.value = null
      else if (!['start','error'].includes(type)) reply.events.push([type,data])
      scroll()
    }
    await call('/'+cid.value+'/chat', {message, request_id:requestId}, {signal, onEvent})
    await refresh().catch(failure)
  } catch(e) {
    // 半条回复不能当成成功消息。重试沿用 UUID，服务端会回放已提交的结果。
    rows.value.splice(before)
    if (signal.aborted) {
      // 用户可能已在等待时输入下一条消息，仅在输入框为空时恢复原问题。
      if (!question.value) question.value = message
      input.value?.focus()
      return
    }
    failure(e)
    retry = () => send(message,requestId)
  } finally { generation.value = null; busy.value = false; status.value = '' }
}
async function apply(path, body) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  retry = null
  try {
    await call('/'+cid.value+path,body)
    await restore(cid.value)
  } catch(e) {
    failure(e)
    // 提交后的网络错误先读历史，避免引导用户重新建单。
    retry = () => openChat(cid.value)
  } finally { busy.value = false }
}
function decide(action_id,confirm) { return apply('/actions',{action_id,confirm}) }
function dismiss() { login.value=false; error.value=queued=token.value='' }
// 中文输入法用回车确认候选词，Shift+Enter 用于换行；这两种情况交回输入框处理。
function enter(e) {
  if (!e.isComposing && !e.shiftKey) {e.preventDefault(); send(question.value)}
}
onMounted(()=>{ if (sessionStorage.getItem('token')) connect() })
</script>

<template>
  <div class="layout">
    <div v-if="menu" class="shade" @click="menu=false"></div>
    <aside :class="{shown:menu}">
      <div class="brand"><AudioLines :size="33" stroke-width="2.7"/>听澜 <small>TINGLAN</small></div>
      <button class="new" @click="clear" :disabled="busy"><Plus :size="18"/>新对话</button>
      <h4><History :size="15"/>最近对话</h4>
      <nav>
        <button v-for="t in threads" :key="t.id" @click="openChat(t.id)" :class="{active:t.id===cid}" :disabled="busy">
          <MessageCircle :size="15"/><span>{{t.title}}</span>
        </button>
        <p v-if="!threads.length">{{signed ? '还没有对话记录' : '登录后可查看历史对话'}}</p>
      </nav>
      <button class="profile" :disabled="busy" @click="signed ? logout() : (login=true)">
        <UserRound :size="18"/>{{signed ? '退出当前账号' : '登录演示账号'}}<LogOut v-if="signed" :size="16"/>
      </button>
    </aside>
    <main>
      <header>
        <button class="mobile" aria-label="历史对话" @click="menu=true"><Menu/></button>
        <strong>听澜耳机服务中心</strong>
        <button v-if="signed" :disabled="busy" @click="send('转人工')"><Headset :size="17"/>转人工</button>
        <button v-else @click="login=true"><UserRound :size="17"/>登录</button>
      </header>
      <section ref="feed" class="feed" aria-label="聊天记录">
        <div v-if="!rows.length" class="welcome wrap">
          <div class="hero">
            <div class="wave"><i v-for="i in 58" :key="i" :style="{height: (14+65*Math.sin(i/8)**2)+'%'}"></i></div>
            <Earbuds/>
            <div class="eyebrow"><AudioLines :size="19"/>听澜智能客服</div>
            <h1>你好，想了解什么？</h1>
            <p>从挑选耳机到售后，我都能帮你。</p>
          </div>
          <div class="options">
            <button v-for="[icon,title,q] in choices" :key="title" @click="send(q)" :disabled="busy">
              <component :is="icon" :size="25"/><ArrowUpRight class="jump" :size="17"/><b>{{title}}</b>
            </button>
          </div>
          <h3>大家常问</h3>
          <div class="suggestions">
            <button v-for="q in ['Air S 和 Air Lite 有什么区别？','耳机连接后没有声音怎么办？','怎样申请电子发票？']"
              :key="q" :disabled="busy" @click="send(q)">{{q}}<ArrowUpRight :size="16"/></button>
          </div>
        </div>

        <div v-else class="wrap thread">
          <article v-for="(row,i) in rows" :key="row.message_id || i" :class="row.role">
            <span v-if="row.role==='assistant'" class="avatar"><AudioLines :size="18"/></span>
            <div class="body">
              <!-- 只渲染文本，不把模型或用户输出交给浏览器执行。 -->
              <div class="text">{{row.role==='assistant' ? (row.content || status).replace(/\*\*/g,'') : row.content}}</div>
              <template v-for="([type,d],j) in row.events || []" :key="j">
                <div class="source" v-if="type==='source'"><BookOpen :size="15"/>{{d.title}} · {{d.source}}</div>
                <div class="grid" v-if="type==='products'">
                  <div v-for="(p,k) in d" :key="p.product_id" class="panel product">
                    <Headphones/><strong>{{p.name}}</strong><b>¥{{p.price_fen/100}}</b>
                    <p>{{p.noise_mode}} · 单次 {{p.battery_hours}} 小时</p>
                    <button :disabled="busy" @click="send(p.name+' 续航多久？')">了解续航 <ArrowUpRight :size="15"/></button>
                  </div>
                </div>
                <div v-if="type==='orders'" class="grid">
                  <button class="panel" v-for="o in d" :key="o.order_id" @click="send('查订单 '+o.order_id+' 的物流')" :disabled="busy">
                    <Truck :size="19"/>{{o.order_id}} · {{o.status}}<ArrowUpRight :size="15"/>
                  </button>
                </div>
                <div v-if="type==='logistics'" class="panel">
                  <strong>{{d.order_id}} · {{d.status}}</strong><p v-for="p in d.packages" :key="p.tracking_no">{{p.tracking_no}}　{{p.progress}}</p>
                </div>
                <ReturnForm v-if="type==='return_options'" :options="d" :enabled="i===rows.length-1 && !busy"
                  @preview="apply('/returns/preview',$event)"/>
                <div v-if="type==='confirmation'" class="panel">
                  <h3>{{d.kind==='return'?'退货申请':'人工工单'}}</h3>
                  <template v-if="d.kind==='return'">
                    <p>{{d.details.order_id}} · {{d.details.name}} {{d.details.color}} × {{d.details.quantity}}</p>
                    <p>商品完好，配件齐全 · 退货原因 {{d.details.reason}}</p>
                  </template>
                  <template v-else><p>{{d.details.summary}}</p><p>{{d.details.steps.join(' · ')}}</p></template>
                  <div v-if="i===rows.length-1" class="decisions">
                    <button class="primary" :disabled="busy" @click="decide(d.action_id,true)">确认提交</button>
                    <button :disabled="busy" @click="decide(d.action_id,false)">取消</button>
                    <small>有效期 15 分钟</small>
                  </div>
                </div>
              </template>
            </div>
          </article>
        </div>
      </section>
      <footer class="wrap">
        <div v-if="error && !login" role="alert">{{error}}
          <button v-if="retry" @click="retry()" :disabled="busy"><RefreshCw :size="15"/>重试</button>
        </div>
        <div class="composer">
          <textarea ref="input" v-model="question" maxlength="1000" rows="2" aria-label="输入问题"
            placeholder="输入你的问题…" @keydown.enter="enter"></textarea>
          <button v-if="generation" aria-label="停止生成" title="停止生成" class="primary"
            @click="generation.abort()"><Square :size="21" fill="currentColor"/></button>
          <button v-else aria-label="发送" class="primary" :disabled="busy || !question.trim()" @click="send(question)"><ArrowUp :size="21"/></button>
        </div>
        <small>AI 生成的回答仅供参考，订单信息以实际查询为准</small>
      </footer>
    </main>
    <div class="overlay" v-if="login" @click.self="dismiss">
      <form class="login" role="dialog" aria-label="登录演示账号" @submit.prevent="connect" @keydown.esc="dismiss">
        <button type="button" class="close" @click="dismiss" aria-label="关闭"><X :size="18"/></button>
        <AudioLines :size="32"/><h2>登录听澜客服</h2>
        <p>填写本机项目 .env 中的 SHOP_TOKEN_A，或使用其他演示账号令牌。</p>
        <input type="password" required autocomplete="off" placeholder="访问令牌" v-model="token" aria-label="访问令牌"/>
        <div role="alert" v-if="error">{{error}}</div>
        <button class="primary" :disabled="busy || !token.trim()">登录并继续</button>
      </form>
    </div>
  </div>
</template>
