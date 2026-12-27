// 只连接本机后端。生产同源部署可将 VITE_API_URL 配为 /api。
const base = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8010'

export async function call(path, body, stream = false) {
  const headers = {Authorization: 'Bearer ' + sessionStorage.getItem('token')}
  if (body) headers['Content-Type'] = 'application/json'
  const response = await fetch(base + '/conversations' + path, {
    headers, method: body ? 'POST' : 'GET', body: JSON.stringify(body)
  })
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))).detail
    throw new Error(typeof detail === 'string' ? detail : '请求失败，请检查输入并刷新记录。')
  }
  return stream ? response : response.json()
}

export async function readEvents(response, receive) {
  // 一个网络分片可能只包含半个汉字，也可能包含多个事件，按空行切分完整 SSE 帧。
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = '', complete = false, failure = ''
  try {
    while (true) {
      const {value, done} = await reader.read()
      buffer += decoder.decode(value, {stream: !done})
      const frames = buffer.split(/\r?\n\r?\n/)
      buffer = frames.pop()
      for (const frame of frames) {
        const lines = frame.split(/\r?\n/)
        const type = lines.find(s => s.startsWith('event:'))?.slice(6).trim()
        if (!type) continue
        const data = JSON.parse(lines.filter(s => s.startsWith('data:')).map(s => s.slice(5)).join('\n'))
        if (type === 'error') failure = data.message
        if (type === 'done') complete = data.status === 'ok'
        receive(type, data)
      }
      if (done) break
    }
    if (!complete) throw new Error(failure || '连接中断，可重试上条消息。')
  } finally {
    reader.releaseLock()
  }
}
