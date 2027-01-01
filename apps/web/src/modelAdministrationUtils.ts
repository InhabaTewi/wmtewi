export function adminCallFailureLabel(status: string, error: string | null): string | null {
  return status === 'failed' && error ? `失败原因：${error}` : null
}
