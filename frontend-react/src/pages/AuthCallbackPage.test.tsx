import { StrictMode } from 'react'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AxiosError, AxiosHeaders } from 'axios'
import AuthCallbackPage from './AuthCallbackPage'
import { AuthProvider } from '../context/AuthContext'

// These tests use the REAL AuthProvider: the production bug (signed in, yet
// "Unable to complete Google sign-in") was a race between this page and the
// provider's own session check, which mocking the context entirely hid.

const mocks = vi.hoisted(() => ({
  me: vi.fn(),
  showToast: vi.fn(),
}))

vi.mock('../api', () => ({
  authApi: {
    me: mocks.me,
    login: vi.fn(),
    confirmEmail: vi.fn(),
    logout: vi.fn(),
  },
}))

vi.mock('../context/ToastContext', () => ({
  useToast: () => ({ showToast: mocks.showToast }),
}))

vi.mock('../hooks/useSeoTags', () => ({ useSeoTags: vi.fn() }))

const user = {
  id: 1,
  email: 'user@example.test',
  full_name: null,
  avatar_url: null,
  plan: 'free' as const,
  generations_this_month: 0,
  free_generations_left: 2,
}

function unauthorized() {
  const headers = new AxiosHeaders()
  return new AxiosError('Unauthorized', 'ERR_BAD_REQUEST', { headers }, null, {
    status: 401,
    statusText: 'Unauthorized',
    headers: {},
    config: { headers },
    data: {},
  })
}

function app(path = '/auth/callback') {
  return (
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <Routes>
          <Route path="/auth/callback" element={<AuthCallbackPage />} />
          <Route path="/dashboard" element={<p>dashboard</p>} />
          <Route path="/login" element={<p>login</p>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>
  )
}

describe('AuthCallbackPage', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.clearAllMocks()
  })

  it('lands on the dashboard when the cookie session is valid (no race with AuthProvider)', async () => {
    mocks.me.mockResolvedValue({ data: user })

    render(app())

    await screen.findByText('dashboard')
    expect(screen.queryByText('Unable to complete Google sign-in.')).toBeNull()
    expect(mocks.showToast).toHaveBeenCalledWith('Google sign-in successful 👋', 'success')
    expect(mocks.showToast).toHaveBeenCalledTimes(1)
  })

  it('does not start a second session check of its own', async () => {
    mocks.me.mockResolvedValue({ data: user })

    render(app())

    await screen.findByText('dashboard')
    expect(mocks.me).toHaveBeenCalledTimes(1)
  })

  it('removes a legacy query token without ever storing it', async () => {
    mocks.me.mockResolvedValue({ data: user })
    window.history.replaceState({}, document.title, '/auth/callback?token=legacy-jwt')
    const replaceState = vi.spyOn(window.history, 'replaceState')

    render(app('/auth/callback?token=legacy-jwt'))

    await screen.findByText('dashboard')
    expect(localStorage.getItem('token')).toBeNull()
    expect(replaceState).toHaveBeenCalledWith({}, document.title, window.location.pathname)
    replaceState.mockRestore()
    window.history.replaceState({}, document.title, '/')
  })

  it('shows a generic failure without redirecting in a loop when there is no session', async () => {
    mocks.me.mockRejectedValue(unauthorized())

    render(app())

    await screen.findByText('Unable to complete Google sign-in.')
    expect(screen.queryByText('dashboard')).toBeNull()
    expect(screen.queryByText('Unauthorized')).toBeNull()
  })

  it('navigates and toasts only once under StrictMode effect replay', async () => {
    mocks.me.mockResolvedValue({ data: user })

    render(<StrictMode>{app()}</StrictMode>)

    await screen.findByText('dashboard')
    await waitFor(() => expect(mocks.showToast).toHaveBeenCalledTimes(1))
  })
})
