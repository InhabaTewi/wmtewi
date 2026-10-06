import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { CharacterLibrary } from './CharacterLibrary'

describe('CharacterLibrary', () => {
  it('renders admin library controls without prompt content', () => {
    const api = { listCards: async () => [], listCardBindings: async () => [] }
    const markup = renderToStaticMarkup(<CharacterLibrary api={api as never} />)
    expect(markup).toContain('Character / Persona Library')
    expect(markup).toContain('Import CCv3')
    expect(markup).not.toContain('system_prompt')
    expect(markup).not.toContain('api_key')
  })
})