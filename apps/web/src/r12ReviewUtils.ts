import type { R12ReviewEvent } from './api'

export function currentReviewCandidates(event: R12ReviewEvent | null) {
  if (!event || event.candidates.length === 0) return []
  const generation = Math.max(...event.candidates.map((candidate) => candidate.generation))
  return event.candidates
    .filter((candidate) => candidate.generation === generation)
    .sort((left, right) => left.display_order - right.display_order)
}

export function reviewStatusLabel(status: string) {
  const labels: Record<string, string> = {
    pending: '等待生成',
    generating: '生成中',
    review_pending: '待审核',
    training_only: '仅训练数据',
    generation_failed: '生成失败',
    decided: '已决定',
    expired: '已过期',
    ignored: '已忽略',
  }
  return labels[status] ?? status
}
