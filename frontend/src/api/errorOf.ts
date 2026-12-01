/** The `{code, message}` of a refusal, whether the server put it under `detail` or at the top. */
export function errorOf(body: Record<string, unknown>): { code?: string; message?: string } {
  const detail = body.detail;
  if (detail && typeof detail === "object") return detail as { code?: string; message?: string };
  return body as { code?: string; message?: string };
}
