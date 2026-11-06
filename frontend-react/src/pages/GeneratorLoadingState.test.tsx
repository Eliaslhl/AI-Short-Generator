import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import YouTubeGeneratorPage from './YouTubeGeneratorPage'
import TwitchGeneratorPage from './TwitchGeneratorPage'

const mocks = vi.hoisted(() => ({
  refreshUser: vi.fn(),
  generate: vi.fn(),
  status: vi.fn(),
}))

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: { plan: 'free' }, refreshUser: mocks.refreshUser }),
}))

vi.mock('../hooks/useSeoTags', () => ({ useSeoTags: vi.fn() }))

vi.mock('../api', () => ({
  generatorApi: {
    generate: mocks.generate,
    status: mocks.status,
    preview: vi.fn(),
    twitchVods: vi.fn(),
  },
}))

const terminalStatus = (status: 'done' | 'error') => ({
  data: { job_id: 'j1', status, progress: status === 'done' ? 100 : 5, step: 'x', clips: [] },
})

describe.each([
  ['YouTube', YouTubeGeneratorPage, 'https://www.youtube.com/watch?v=abc'],
  ['Twitch', TwitchGeneratorPage, 'https://www.twitch.tv/videos/123'],
])('%s generator page submit button', (_name, Page, url) => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.refreshUser.mockResolvedValue(undefined)
    mocks.generate.mockResolvedValue({ data: { job_id: 'j1', message: 'Job started.' } })
  })

  function submit() {
    const { container } = render(
      <MemoryRouter>
        <Page />
      </MemoryRouter>,
    )
    const input = container.querySelector('input[type="url"]') as HTMLInputElement
    fireEvent.change(input, { target: { value: url } })
    fireEvent.click(screen.getByRole('button', { name: /generate shorts/i }))
  }

  it('is usable again after a failed job', async () => {
    mocks.status.mockResolvedValue(terminalStatus('error'))
    submit()

    const button = await screen.findByRole('button', { name: /generate shorts/i })
    await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(false))
  })

  it('is usable again after a completed job', async () => {
    mocks.status.mockResolvedValue(terminalStatus('done'))
    submit()

    const button = await screen.findByRole('button', { name: /generate shorts/i })
    await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(false))
  })

  it('is usable again, with the server message shown, when the request is rejected', async () => {
    mocks.generate.mockRejectedValue({ response: { data: { detail: 'Quota exceeded' } } })
    submit()

    expect(await screen.findByText('Quota exceeded')).toBeTruthy()
    const button = await screen.findByRole('button', { name: /generate shorts/i })
    await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(false))
  })

  it('stops polling once the first poll is already terminal', async () => {
    mocks.status.mockResolvedValue(terminalStatus('error'))
    submit()

    await waitFor(() => expect(mocks.status).toHaveBeenCalledTimes(1))
    await new Promise((resolve) => setTimeout(resolve, 1300))
    expect(mocks.status).toHaveBeenCalledTimes(1)
  })
})
