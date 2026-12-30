import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { R12ReviewEvent } from './api'
import { R12ReviewView } from './R12ReviewView'
import { currentReviewCandidates, reviewStatusLabel } from './r12ReviewUtils'

describe('R12 review console', () => {
  it('renders review modes, reviewer access, and candidate controls', () => {
    const markup = renderToStaticMarkup(<R12ReviewView api={{} as never} userId="synthetic-admin" />)

    for (const label of ['四候选审核台', '审核模式', 'QQ 审核者', '创建主动发言审核', '审核任务', '正在加载任务…']) {
      expect(markup).toContain(label)
    }
    expect(markup).not.toContain('真实 QQ 已连接')
  })

  it('shows only the latest candidate generation and labels expired tasks', () => {
    const event = {
      candidates: [
        { id: 'old-1', generation: 1, display_order: 1, source_order: 1 },
        { id: 'new-2', generation: 2, display_order: 2, source_order: 2 },
        { id: 'new-1', generation: 2, display_order: 1, source_order: 1 },
      ],
    } as R12ReviewEvent

    expect(currentReviewCandidates(event).map((candidate) => candidate.id)).toEqual(['new-1', 'new-2'])
    expect(reviewStatusLabel('expired')).toBe('已过期')
  })
})
