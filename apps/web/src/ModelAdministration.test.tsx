import { describe, expect, it } from 'vitest'
import { adminCallFailureLabel } from './modelAdministrationUtils'

describe('admin call failure details', () => {
  it('shows the safe diagnostic code for failed calls', () => {
    expect(adminCallFailureLabel('failed', 'upstream_429')).toBe('失败原因：upstream_429')
  })

  it('does not label successful or missing diagnostics as failures', () => {
    expect(adminCallFailureLabel('succeeded', null)).toBeNull()
    expect(adminCallFailureLabel('failed', null)).toBeNull()
  })
})
