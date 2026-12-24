import assert from 'node:assert/strict'
import { once } from 'node:events'
import http from 'node:http'
import { test } from 'node:test'
import { startLocalProxy } from '../local-proxy.mjs'

const TOKEN = 'local-only-test-token-0123456789abcdef'
const MODELS = ['vision-a', 'vision-b']
const TINY_PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='

async function fixture(t, reply = (_record, response) => response.end()) {
  const seen = []
  const adapter = http.createServer(async (request, response) => {
    const chunks = []
    for await (const chunk of request) chunks.push(chunk)
    const record = {
      method: request.method,
      url: request.url,
      headers: request.headers,
      body: Buffer.concat(chunks).toString('utf8'),
    }
    seen.push(record)
    await reply(record, response)
  })
  adapter.listen(0, '127.0.0.1')
  await once(adapter, 'listening')
  t.after(() => {
    adapter.close()
    adapter.closeAllConnections()
  })
  const upstreamPort = adapter.address().port
  const bridge = await startLocalProxy({ expectedToken: TOKEN, upstreamPort, models: MODELS })
  t.after(() => bridge.close())
  function post(body, headers = {}, path = '/v1/responses') {
    return fetch(bridge.baseUrl + path, {
      method: 'POST',
      body,
      headers: { authorization: 'Bearer ' + TOKEN, 'content-type': 'application/json', ...headers },
      signal: AbortSignal.timeout(5000),
    })
  }
  return { baseUrl: bridge.baseUrl, upstreamPort, post, seen }
}

test('health identifies a loopback-only bridge and its allowed models', async (t) => {
  const { baseUrl, upstreamPort, seen } = await fixture(t)
  assert.equal(new URL(baseUrl).hostname, '127.0.0.1')
  const result = await fetch(baseUrl + '/health')
  assert.equal(result.status, 200)
  const health = await result.json()
  assert.equal(health.ok, true)
  assert.deepEqual(health.models, MODELS)
  assert.equal(health.upstream, 'http://127.0.0.1:' + upstreamPort + '/responses')
  assert.equal(seen.length, 0)
})

test('missing, malformed or incorrect authorization never reaches the adapter', async (t) => {
  const { baseUrl, post, seen } = await fixture(t)
  const body = JSON.stringify({ model: MODELS[0] })
  const missing = await fetch(baseUrl + '/v1/responses', { method: 'POST', body })
  assert.equal(missing.status, 401)
  for (const authorization of ['Bearer wrong-token', TOKEN]) {
    const result = await post(body, { authorization })
    assert.equal(result.status, 401)
    assert.equal((await result.text()).includes(TOKEN), false)
  }
  assert.equal(seen.length, 0)
})

test('preserves both models’ image requests and strips client credentials', async (t) => {
  const { post, seen } = await fixture(t, (record, response) => {
    response.writeHead(200, { 'content-type': 'application/json', 'x-request-id': 'upstream-test' })
    response.end(JSON.stringify({ model: JSON.parse(record.body).model }))
  })
  for (const model of MODELS) {
    const body = JSON.stringify({
      model,
      store: false,
      input: [{ role: 'user', content: [
        { type: 'input_text', text: '描述图像。' },
        { type: 'input_image', image_url: TINY_PNG, detail: 'high' },
      ] }],
    })
    const result = await post(body, { 'x-api-key': 'must-not-forward', cookie: 'must-not-forward=1' })
    assert.equal(result.status, 200)
    assert.equal(result.headers.get('x-request-id'), 'upstream-test')
    assert.equal((await result.json()).model, model)
    const record = seen.at(-1)
    assert.equal(record.method, 'POST')
    assert.equal(record.url, '/responses')
    assert.equal(record.headers.authorization, undefined)
    assert.equal(record.headers.cookie, undefined)
    assert.equal(record.headers['x-api-key'], undefined)
    assert.equal(record.headers['content-type'], 'application/json')
    assert.equal(record.body, body)
  }
  assert.equal(seen.length, MODELS.length)
})

test('delivers the first SSE event before the adapter releases the tail', async (t) => {
  let release
  const gate = new Promise((resolve) => { release = resolve })
  const head = 'event: response.created\ndata: {"type":"response.created"}\n\n'
  const tail = 'event: response.completed\ndata: {"type":"response.completed"}\n\n'
  const { post, seen } = await fixture(t, async (_record, response) => {
    response.writeHead(200, { 'content-type': 'text/event-stream; charset=utf-8' })
    response.write(head)
    await gate
    response.end(tail)
  })
  try {
    const response = await post(JSON.stringify({ model: MODELS[1], stream: true }), { accept: 'text/event-stream' })
    assert.equal(response.status, 200)
    assert.match(response.headers.get('content-type'), /^text\/event-stream\b/)
    assert.equal(seen[0].headers.accept, 'text/event-stream')
    const chunks = response.body.pipeThrough(new TextDecoderStream())
    let stream = ''
    for await (const chunk of chunks) {
      stream += chunk
      if (stream === head) release()
    }
    assert.equal(stream, head + tail)
  } finally {
    release()
  }
})

test('rejects unsupported models, routes and malformed input before forwarding', async (t) => {
  const { post, seen } = await fixture(t)
  const unsupported = await post(JSON.stringify({ model: 'unknown' }))
  assert.equal(unsupported.status, 400)
  assert.equal((await unsupported.json()).error.code, 'unsupported_model')
  assert.equal((await post('{}', {}, '/v1/chat/completions')).status, 404)
  assert.equal((await post('{}', { 'content-type': 'application/jsonp' })).status, 415)
  for (const invalid of ['{', '[]', 'null']) assert.equal((await post(invalid)).status, 400)
  assert.equal(seen.length, 0)
})

test('invalid model mappings and self-forwarding fail before binding', async () => {
  const options = { expectedToken: TOKEN, upstreamPort: 8000, models: MODELS }
  for (const models of [[], ['a', 'a'], ['a', 'bad id'], ['a', null]]) {
    await assert.rejects(startLocalProxy({ ...options, models }), /distinct/)
  }
  await assert.rejects(startLocalProxy({ ...options, port: options.upstreamPort }), /itself/)
})
