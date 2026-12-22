#!/usr/bin/env node

import { readFileSync } from 'node:fs'
import { startLocalProxy } from './local-proxy.mjs'

const port = Number(process.env.VALEN_BRIDGE_PORT)
const tokenFile = process.env.VALEN_BRIDGE_TOKEN_FILE

if (!Number.isInteger(port) || port < 1024 || port > 65535) {
  throw new Error('VALEN_BRIDGE_PORT must be a fixed loopback port.')
}
if (!tokenFile) throw new Error('VALEN_BRIDGE_TOKEN_FILE is required.')

const proxy = await startLocalProxy({ port, expectedToken: readFileSync(tokenFile, 'utf8').trim() })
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
