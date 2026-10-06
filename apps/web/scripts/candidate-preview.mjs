import { createReadStream, existsSync, statSync } from 'node:fs'
import { createServer, request as requestUpstream } from 'node:http'
import { resolve, relative, extname } from 'node:path'

const apiRoots = new Set(['admin', 'api', 'auth', 'channels', 'health', 'me', 'user'])
const contentTypes = {
  '.css': 'text/css; charset=utf-8',
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.map': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.woff2': 'font/woff2',
}

export function createCandidatePreviewServer({ distDir, coreOrigin = 'http://127.0.0.1:1517' }) {
  const distRoot = resolve(distDir)
  const upstream = new URL(coreOrigin)

  return createServer((clientRequest, clientResponse) => {
    const requestUrl = new URL(clientRequest.url ?? '/', 'http://127.0.0.1')
    const requestPath = requestUrl.pathname
    if (requestPath !== '/tewi' && !requestPath.startsWith('/tewi/')) {
      clientResponse.writeHead(404).end()
      return
    }

    const targetPath = requestPath.slice('/tewi'.length) || '/'
    const firstPathSegment = targetPath.split('/').filter(Boolean)[0]
    if (firstPathSegment && apiRoots.has(firstPathSegment)) {
      proxyToCore(clientRequest, clientResponse, upstream, targetPath, requestUrl.search)
      return
    }

    serveCandidateFile(clientRequest, clientResponse, distRoot, targetPath)
  })
}

function serveCandidateFile(request, response, distRoot, targetPath) {
  if (!['GET', 'HEAD'].includes(request.method ?? 'GET')) {
    response.writeHead(405, { Allow: 'GET, HEAD' }).end()
    return
  }

  let decodedPath
  try {
    decodedPath = decodeURIComponent(targetPath)
  } catch {
    response.writeHead(400).end()
    return
  }
  const requested = resolve(distRoot, `.${decodedPath}`)
  const isInsideDist = relative(distRoot, requested) && !relative(distRoot, requested).startsWith('..')
  const candidate = isInsideDist && existsSync(requested) && statSync(requested).isFile() ? requested : null
  if (candidate) {
    response.writeHead(200, { 'Content-Type': contentTypes[extname(candidate)] ?? 'application/octet-stream' })
    if (request.method === 'HEAD') {
      response.end()
      return
    }
    createReadStream(candidate).pipe(response)
    return
  }
  if (extname(decodedPath)) {
    response.writeHead(404).end()
    return
  }
  const fallback = resolve(distRoot, 'index.html')
  if (!existsSync(fallback)) {
    response.writeHead(503).end()
    return
  }
  response.writeHead(200, { 'Content-Type': contentTypes['.html'] })
  if (request.method === 'HEAD') {
    response.end()
    return
  }
  createReadStream(fallback).pipe(response)
}

function proxyToCore(clientRequest, clientResponse, coreOrigin, targetPath, search) {
  const upstreamRequest = requestUpstream({
    protocol: coreOrigin.protocol,
    hostname: coreOrigin.hostname,
    port: coreOrigin.port,
    method: clientRequest.method,
    path: `${targetPath}${search}`,
    headers: { ...clientRequest.headers, host: coreOrigin.host },
  }, (upstreamResponse) => {
    clientResponse.writeHead(upstreamResponse.statusCode ?? 502, upstreamResponse.headers)
    upstreamResponse.pipe(clientResponse)
  })
  upstreamRequest.on('error', () => {
    if (!clientResponse.headersSent) {
      clientResponse.writeHead(502, { 'Content-Type': 'application/json; charset=utf-8' })
    }
    clientResponse.end('{"detail":"candidate preview cannot reach Core"}')
  })
  clientRequest.pipe(upstreamRequest)
}

function readPort(value) {
  const port = Number(value)
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('CANDIDATE_PREVIEW_PORT must be a valid TCP port')
  return port
}

if (import.meta.main) {
  const host = process.env.CANDIDATE_PREVIEW_HOST ?? '127.0.0.1'
  if (host !== '127.0.0.1') throw new Error('candidate preview must bind to 127.0.0.1 only')
  const port = readPort(process.env.CANDIDATE_PREVIEW_PORT ?? '18088')
  const distDir = process.env.CANDIDATE_DIST_DIR ?? resolve(process.cwd(), 'dist')
  const server = createCandidatePreviewServer({ distDir, coreOrigin: process.env.CANDIDATE_CORE_ORIGIN })
  server.listen(port, host, () => console.log(`candidate preview listening on http://${host}:${port}/tewi/`))
}