#!/usr/bin/env node

import { readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { isAbsolute, join } from 'node:path'
import { startLocalProxy } from './local-proxy.mjs'

const config = process.env.SKYDIVE_BRIDGE_CONFIG ?? join(homedir(), '.config/miniskydive/bridge.json')
const { port, upstream_port, gpt, deepseek, token_file } = JSON.parse(readFileSync(config, 'utf8'))
if (!Number.isInteger(port) || port < 1024 || port > 65535) {
  throw new Error('Expected a fixed loopback port.')
}
if (!isAbsolute(token_file)) throw new Error('Expected an absolute bridge token path.')

const proxy = await startLocalProxy({
  port,
  upstreamPort: upstream_port,
  models: [gpt, deepseek],
  expectedToken: readFileSync(token_file, 'utf8').trimEnd(),
})
console.log(`Valen bridge listening on ${proxy.baseUrl}; upstream ${proxy.upstream}`)

let stopping = false
async function stop(exitCode) {
  if (stopping) return
  stopping = true
  try {
    await proxy.close()
  } finally {
    process.exit(exitCode)
  }
}
for (const signal of ['SIGTERM', 'SIGINT']) process.once(signal, () => void stop(0))
process.once('uncaughtException', () => {
  console.error('Valen bridge stopped after an unexpected error.')
  void stop(1)
})
