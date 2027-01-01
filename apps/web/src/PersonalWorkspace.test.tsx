import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { PersonalWorkspace } from './PersonalWorkspace'

describe('PersonalWorkspace', () => {
  it('renders the explicit personal-memory creation controls', () => {
    const markup = renderToStaticMarkup(<PersonalWorkspace api={{} as never} />)

    expect(markup).toContain('手动添加记忆')
    expect(markup).toContain('记忆类型')
    expect(markup).toContain('添加记忆')
    expect(markup).toContain('稳定事实')
  })
})
