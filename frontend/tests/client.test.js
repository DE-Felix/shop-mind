import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createServer} from 'node:http'
import {once} from 'node:events'
import {call} from '../src/api/client.js'

// 用本地 HTTP 流验证响应头到达后，取消和超时仍能中止正文读取。
async function serve(t, respond) {
  const server = createServer((req, res) => respond(res))
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  t.after(() => {
    server.closeAllConnections()
    server.close()
    delete globalThis.sessionStorage
  })
  globalThis.sessionStorage = {getItem: () => 'demo'}
  const fetch = globalThis.fetch
  // 将客户端原本访问的地址改到本次测试分配的端口，保留请求路径与取消信号，从而经过真实的响应流。
  t.mock.method(globalThis, 'fetch', (url, options) =>
    fetch('http://127.0.0.1:' + server.address().port + new URL(url).pathname, options))
}

// 这个片段是一条完整的文本增量事件。各用例通过延迟、断开或补发 done 模拟不同的流结束方式。
const partial = 'event: delta\ndata: {"text":"正在生成"}\n\n'

test('普通请求收到部分 JSON 后仍会超时', {timeout: 2000}, async t => {
  await serve(t, res => res.write('{'))
  await assert.rejects(call('', undefined, {timeoutMs: 150}), /超时/)
})

test('SSE 收到部分内容后超时', {timeout: 2000}, async t => {
  await serve(t, res => res.write(partial))
  const seen = []
  await assert.rejects(call('/chat', {}, {timeoutMs: 200, onEvent: type => seen.push(type)}), /超时/)
  assert.deepEqual(seen, ['delta'])
})

test('手动停止后可以继续发请求', {timeout: 2000}, async t => {
  const controller = new AbortController()
  await serve(t, res => controller.signal.aborted ? res.end('[]') : res.write(partial))
  await assert.rejects(call('/chat', {}, {
    signal: controller.signal,
    onEvent: () => controller.abort()
  }), {name: 'AbortError'})
  assert.deepEqual(await call(''), [])
})

test('连接关闭但未收到 done 时不能当作成功', async t => {
  await serve(t, res => res.end(partial))
  await assert.rejects(call('/chat', {}, {onEvent: () => {}}), /连接中断/)
})

test('收到 done 后不再等服务器关闭连接', {timeout: 2000}, async t => {
  await serve(t, res => res.write(partial + 'event: done\ndata: {"status":"ok"}\n\n'))
  const seen = []
  await call('/chat', {}, {timeoutMs: 300, onEvent: type => seen.push(type)})
  assert.deepEqual(seen, ['delta', 'done'])
})
