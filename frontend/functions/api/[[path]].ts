interface Env {
  BACKEND_ORIGIN?: string;
}

interface PagesContext {
  request: Request;
  env: Env;
}

const HOP_BY_HOP_HEADERS = new Set([
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'te',
  'trailers',
  'transfer-encoding',
  'upgrade',
  'host',
  'content-length',
]);

export async function onRequest(context: PagesContext): Promise<Response> {
  const origin = (context.env.BACKEND_ORIGIN || '').trim().replace(/\/+$/, '');
  if (!origin) {
    return new Response(
      JSON.stringify({
        error: 'BACKEND_ORIGIN is not configured on Cloudflare Pages.',
      }),
      {
        status: 503,
        headers: { 'content-type': 'application/json; charset=utf-8' },
      },
    );
  }

  const incomingUrl = new URL(context.request.url);
  const targetUrl = `${origin}${incomingUrl.pathname}${incomingUrl.search}`;

  const headers = new Headers();
  context.request.headers.forEach((value, key) => {
    const lower = key.toLowerCase();
    if (!HOP_BY_HOP_HEADERS.has(lower) && !lower.startsWith('cf-')) {
      headers.set(key, value);
    }
  });
  headers.set('X-Forwarded-Proto', incomingUrl.protocol.replace(':', ''));
  headers.set('X-Forwarded-Host', incomingUrl.host);

  const method = context.request.method.toUpperCase();
  const hasBody = method !== 'GET' && method !== 'HEAD';

  let upstreamResponse: Response;
  try {
    upstreamResponse = await fetch(targetUrl, {
      method,
      headers,
      body: hasBody ? context.request.body : undefined,
      redirect: 'manual',
    });
  } catch (error) {
    const detail = error instanceof Error ? error.message : 'Upstream backend unreachable.';
    return new Response(
      JSON.stringify({
        error: `Backend proxy request failed: ${detail}`,
      }),
      {
        status: 502,
        headers: { 'content-type': 'application/json; charset=utf-8' },
      },
    );
  }

  const responseHeaders = new Headers(upstreamResponse.headers);
  responseHeaders.delete('transfer-encoding');

  return new Response(upstreamResponse.body, {
    status: upstreamResponse.status,
    statusText: upstreamResponse.statusText,
    headers: responseHeaders,
  });
}
