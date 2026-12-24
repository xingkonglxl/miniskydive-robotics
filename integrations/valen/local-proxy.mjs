import http from 'node:http'
import { createHash, timingSafeEqual } from 'node:crypto'

const UPSTREAM_PATH = '/responses'
const MAX_REQUEST_BYTES = 32 * 1024 * 1024

const HOP_BY_HOP_HEADERS = new Set([
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'te',
  'trailer',
  'transfer-encoding',
  'upgrade',
])

function sendJson(response, status, value) {
  const body = Buffer.from(JSON.stringify(value))
  response.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'content-length': String(body.length),
    'cache-control': 'no-store',
  })
  response.end(body)
}

function readBody(request) {
  return new Promise((resolve, reject) => {
    const chunks = []
    let bytes = 0
    let settled = false

    const fail = (error) => {
      if (settled) return
      settled = true
      reject(error)
    }

    request.on('data', (chunk) => {
      if (settled) return
      bytes += chunk.length
      if (bytes > MAX_REQUEST_BYTES) {
        fail(Object.assign(new Error('request body is too large'), { code: 'BODY_TOO_LARGE' }))
        return
      }
      chunks.push(chunk)
    })
    request.on('end', () => {
      if (settled) return
      settled = true
      resolve(Buffer.concat(chunks))
    })
    request.on('aborted', () => fail(new Error('request aborted')))
    request.on('error', fail)
  })
}

function responseHeaders(headers) {
  const result = {}
  for (const [name, value] of Object.entries(headers)) {
    if (value == null || HOP_BY_HOP_HEADERS.has(name.toLowerCase())) continue
    result[name] = value
  }
  return result
}

function digest(value) {
  return createHash('sha256').update(value).digest()
}

function authorized(request, expectedDigest) {
  const header = request.headers.authorization
  if (typeof header !== 'string' || !header.startsWith('Bearer ')) return false
  // A fixed-length digest also allows comparison when token lengths differ.
  return timingSafeEqual(digest(header.slice(7)), expectedDigest)
}

function validateRequest(request, rawBody, models) {
  const contentType = String(request.headers['content-type'] || '').toLowerCase()
  if (contentType.split(';', 1)[0].trim() !== 'application/json') {
    return { status: 415, error: 'Content-Type must be application/json.' }
  }
  let payload
  try {
    payload = JSON.parse(rawBody.toString('utf8'))
  } catch {
    return { status: 400, error: 'Request body must be valid JSON.' }
  }
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    return { status: 400, error: 'Request body must be a JSON object.' }
  }
  if (!models.includes(payload.model)) {
    return {
      status: 400,
      error: `Model must be one of: ${models.join(', ')}.`,
      code: 'unsupported_model',
    }
  }
  return null
}

/**
 * Start the MiniSkydive loopback bridge. Client Authorization is dropped,
 * and the loopback adapter supplies its own local credential.
 */
export async function startLocalProxy({
  port = 0,
  expectedToken,
  upstreamPort,
  models,
}) {
  if (!Number.isInteger(port) || port < 0 || port > 65535) throw new Error('Invalid local proxy port.')
  if (typeof expectedToken !== 'string' || !/^[!-~]{32,4096}$/.test(expectedToken)) {
    throw new Error('A local bridge token of 32–4096 visible ASCII characters is required.')
  }
  if (!Number.isInteger(upstreamPort) || upstreamPort < 1 || upstreamPort > 65535) {
    throw new Error('Invalid upstream port.')
  }
  if (port === upstreamPort) throw new Error('Bridge cannot forward to itself.')
  if (!Array.isArray(models) || models.length !== 2 || models[0] === models[1] ||
      models.some(id => typeof id !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,95}$/.test(id))) {
    throw new Error('Expected distinct GPT and DeepSeek model IDs.')
  }
  const upstream = `http://127.0.0.1:${upstreamPort}${UPSTREAM_PATH}`
  const expectedDigest = digest(expectedToken)

  const server = http.createServer(async (request, response) => {
    if (request.method === 'GET' && request.url === '/health') {
      sendJson(response, 200, {
        ok: true,
        service: 'open-skydive-local-proxy',
        endpoint: '/v1/responses',
        upstream,
        models,
      })
      return
    }

    if (request.method !== 'POST' || request.url !== '/v1/responses') {
      sendJson(response, 404, { error: { message: 'Only POST /v1/responses is supported.' } })
      return
    }
    if (!authorized(request, expectedDigest)) {
      sendJson(response, 401, { error: { message: 'Unauthorized.' } })
      return
    }

    let rawBody
    try {
      rawBody = await readBody(request)
    } catch (error) {
      if (error?.code === 'BODY_TOO_LARGE') {
        sendJson(response, 413, { error: { message: 'Request body is too large.' } })
      } else if (!response.destroyed) {
        sendJson(response, 400, { error: { message: 'Could not read request body.' } })
      }
      return
    }

    const checked = validateRequest(request, rawBody, models)
    if (checked) {
      sendJson(response, checked.status, {
        error: { message: checked.error, ...(checked.code ? { code: checked.code } : {}) },
      })
      return
    }

    // Only protocol headers are forwarded. Authorization, cookies, API-key
    // headers and all other client headers are intentionally dropped.
    const accept = String(request.headers.accept || '*/*')
    const upstreamRequest = http.request(upstream, {
      method: 'POST',
      agent: false,
      headers: {
        'content-type': 'application/json',
        'content-length': String(rawBody.length),
        accept: accept.includes('text/event-stream') ? 'text/event-stream' : '*/*',
      },
    })

    let responded = false
    const failUpstream = () => {
      if (responded) {
        if (!response.writableEnded) response.destroy()
        return
      }
      responded = true
      if (!response.destroyed) {
        sendJson(response, 502, { error: { message: 'Local model adapter is unavailable.' } })
      }
    }

    upstreamRequest.on('error', failUpstream)
    upstreamRequest.on('response', (upstreamResponse) => {
      responded = true
      if (response.destroyed) {
        upstreamResponse.destroy()
        return
      }
      const headers = responseHeaders(upstreamResponse.headers)
      response.writeHead(upstreamResponse.statusCode || 502, headers)
      if (/^text\/event-stream\b/i.test(String(headers['content-type'] || ''))) {
        response.flushHeaders()
      }
      response.on('close', () => {
        if (!response.writableEnded) upstreamResponse.destroy()
      })
      upstreamResponse.on('error', () => response.destroy())
      upstreamResponse.pipe(response)
    })
    response.on('close', () => {
      if (!responded) upstreamRequest.destroy()
    })
    upstreamRequest.end(rawBody)
  })

  server.headersTimeout = 30_000
  server.requestTimeout = 120_000
  server.keepAliveTimeout = 5_000
  server.on('clientError', (_error, socket) => {
    if (socket.writable) socket.end('HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n')
  })

  await new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(port, '127.0.0.1', resolve)
  })
  const address = server.address()
  if (!address || typeof address === 'string') {
    throw new Error('Local proxy did not bind to a TCP port.')
  }

  return {
    baseUrl: `http://${address.address}:${address.port}`,
    upstream,
    async close() {
      const closed = new Promise((resolve) => server.close(resolve))
      server.closeAllConnections?.()
      await closed
    },
  }
}
