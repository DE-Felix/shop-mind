// 默认访问本机的开发后端。部署到同一站点时可用 VITE_API_URL 指定代理前缀，如 /api。
const base = import.meta.env?.VITE_API_URL || 'http://127.0.0.1:8010'

export async function call(path, body, {signal, onEvent, timeoutMs = onEvent ? 240000 : 30000} = {}) {
  const headers = {Authorization: 'Bearer ' + sessionStorage.getItem('token')}
  if (body) headers['Content-Type'] = 'application/json'
  // 同一个时限覆盖连接、响应头和整个正文，包括流式读取。
  const timeout = AbortSignal.timeout(timeoutMs)
  // 手动停止与总时限共用 fetch 的信号。捕获异常时检查触发原因，界面据此区分撤回输入和提示超时。
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout
  try {
    const response = await fetch(base + '/conversations' + path, {
      headers, method: body ? 'POST' : 'GET', body: JSON.stringify(body), signal: combined
    })
    if (!response.ok) {
      const detail = (await response.json().catch(() => ({}))).detail
      throw new Error(typeof detail === 'string' ? detail : '请求失败，请检查输入并刷新记录。')
    }
    return await (onEvent ? readEvents(response, onEvent) : response.json())
  } catch (e) {
    if (combined.reason?.name === 'TimeoutError') throw new Error('请求超时，请稍后重试。')
    throw e
  }
}

export async function readEvents(response, receive) {
  // 一个网络分片可能只包含半个汉字，也可能包含多个事件，按空行切分完整 SSE 帧。
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = '', failure = ''
  try {
    while (true) {
      const {value, done} = await reader.read()
      buffer += decoder.decode(value, {stream: !done})
      const frames = buffer.split(/\r?\n\r?\n/)
      // 末尾片段可能还缺少事件终止空行，留到下一次读取后继续解析。
      buffer = frames.pop()
      for (const frame of frames) {
        const lines = frame.split(/\r?\n/)
        const type = lines.find(s => s.startsWith('event:'))?.slice(6).trim()
        if (!type) continue
        const data = JSON.parse(lines.filter(s => s.startsWith('data:')).map(s => s.slice(5)).join('\n'))
        // 先记住服务端给出的错误详情，等最终状态或连接关闭时将原因交给调用方。
        if (type === 'error') failure = data.message
        receive(type, data)
        // done 是服务端的最终回执，可以立即结束读取；若提前断流，循环末尾会报告失败。
        if (type === 'done') {
          if (data.status !== 'ok') throw new Error(failure || '请求未完成，请重试。')
          return
        }
      }
      if (done) break
    }
    throw new Error(failure || '连接中断，可重试上条消息。')
  } finally {
    reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}
