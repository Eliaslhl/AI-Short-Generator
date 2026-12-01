import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AxiosError, AxiosHeaders } from 'axios'
import LoginPage from './LoginPage'

const mocks = vi.hoisted(() => ({
  login: vi.fn(),
  resendConfirmationEmail: vi.fn(),
}))

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ login: mocks.login }),
}))

vi.mock('../api', () => ({
  authApi: {
    googleLogin: vi.fn(),
    resendConfirmationEmail: mocks.resendConfirmationEmail,
  },
}))

vi.mock('../hooks/useSeoTags', () => ({ useSeoTags: vi.fn() }))

function httpError(status: number, detail: string) {
  const headers = new AxiosHeaders()
  return new AxiosError(detail, 'ERR_BAD_REQUEST', { headers }, null, {
    status,
    statusText: '',
    headers: {},
    config: { headers },
    data: { detail },
  })
}

function submit(email = 'user@example.test') {
  fireEvent.change(screen.getByPlaceholderText('john@example.com'), { target: { value: email } })
  fireEvent.change(screen.getByPlaceholderText('••••••••'), { target: { value: 'secret-password' } })
  fireEvent.submit(screen.getByRole('button', { name: 'Sign in' }).closest('form')!)
}

describe('LoginPage — unconfirmed email', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.clearAllMocks()
  })

  it('offers to resend the confirmation email and sends it', async () => {
    mocks.login.mockRejectedValue(
      httpError(403, 'Email not confirmed. Please check your inbox and confirm your email address.'),
    )
    mocks.resendConfirmationEmail.mockResolvedValue({ data: { message: 'ok' } })
    render(<MemoryRouter><LoginPage /></MemoryRouter>)

    submit()
    fireEvent.click(await screen.findByRole('button', { name: 'Resend confirmation email' }))

    await screen.findByText(/Confirmation email sent/)
    expect(mocks.resendConfirmationEmail).toHaveBeenCalledWith('user@example.test')
  })

  it('does not offer a resend for a wrong password', async () => {
    mocks.login.mockRejectedValue(httpError(401, 'Incorrect email or password'))
    render(<MemoryRouter><LoginPage /></MemoryRouter>)

    submit()

    await screen.findByText('Incorrect email or password')
    expect(screen.queryByRole('button', { name: 'Resend confirmation email' })).toBeNull()
  })

  it('shows a retry message when resending fails', async () => {
    mocks.login.mockRejectedValue(httpError(403, 'Email not confirmed.'))
    mocks.resendConfirmationEmail.mockRejectedValue(httpError(500, 'boom'))
    render(<MemoryRouter><LoginPage /></MemoryRouter>)

    submit()
    fireEvent.click(await screen.findByRole('button', { name: 'Resend confirmation email' }))

    await waitFor(() => expect(screen.getByText(/Could not send the email/)).toBeTruthy())
  })
})
