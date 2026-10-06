import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { DialogueLabCapabilityCard } from './DialogueLabView'

describe('DialogueLabCapabilityCard', () => {
  it('renders capability status and a disabled staged action without sensitive details', () => {
    const markup = renderToStaticMarkup(
      <DialogueLabCapabilityCard
        capability={{
          id: 'memory_delete',
          title: 'Memory deletion',
          domain: 'Memory',
          legacy_baseline: 'Delete assets',
          new_enhancement: 'Confirmation and audit',
          status: 'unsafe-to-enable-yet',
          target_stage: 'T09-11D',
          risk_level: 'critical',
          enabled: false,
          requires_admin: true,
          destructive: true,
          redaction_required: true,
        }}
      />,
    )

    expect(markup).toContain('unsafe-to-enable-yet')
    expect(markup).toContain('planned in T09-11D')
    expect(markup).toContain('disabled')
    expect(markup).not.toContain('system_prompt')
    expect(markup).not.toContain('api_key')
  })
})