export async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    credentials: 'include',
    ...init,
  });
  let body: unknown = null;
  if (typeof response.text === 'function') {
    const rawText = await response.text();
    if (rawText) {
      try {
        body = JSON.parse(rawText);
      } catch {
        if (!response.ok) {
          throw new Error(`Request failed with HTTP ${response.status}. Please try again.`);
        }
        throw new Error('The server returned an unexpected non-JSON response.');
      }
    }
  } else {
    try {
      body = await response.json();
    } catch {
      if (!response.ok) {
        throw new Error(`Request failed with HTTP ${response.status}. Please try again.`);
      }
      throw new Error('The server returned an unexpected non-JSON response.');
    }
  }

  if (!response.ok) {
    const message = typeof body === 'object'
      && body !== null
      && 'error' in body
      && typeof body.error === 'string'
      ? body.error
      : undefined;
    throw new Error(message || 'The request could not be completed.');
  }

  return body as T;
}
