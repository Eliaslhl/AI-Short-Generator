import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { authApi } from '../api'
import { useSeoTags } from '../hooks/useSeoTags'
import { type AxiosError } from 'axios'
import { Film, Mail, Lock, User, Chrome } from 'lucide-react'

// Email verification required on registration
export default function RegisterPage() {
  const navigate = useNavigate()
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [showConfirmationPrompt, setShowConfirmationPrompt] = useState(false)

  useSeoTags({
    title: 'Sign Up - AI Shorts Generator',
    description: 'Create your account and get 2 free video generations. No credit card required.',
    keywords: 'sign up, register, free trial, AI video generator',
    ogTitle: 'Start Creating Viral Shorts for Free',
    ogDescription: 'Join thousands of creators using AI to generate short-form video content.',
    ogUrl: 'https://aishortsgenerators.com/register',
  })

  const handleSubmit = async (e: FormEvent<HTMLFormElement>): Promise<void> => {
    e.preventDefault()
    setError('')
    if (password.length < 8) {
      setError('Le mot de passe doit faire au moins 8 caractères.')
      return
    }
    setLoading(true)
    try {
      // Direct API call to handle email verification response
      const res = await authApi.register(email, password, fullName)
      
      // Check if requires email confirmation
      if ((res.data as any).requires_email_confirmation) {
        setShowConfirmationPrompt(true)
        setFullName('')
        setPassword('')
      } else {
        throw new Error('Registration did not require email confirmation.')
      }
    } catch (err) {
      const axiosErr = err as AxiosError<{ detail: string }>
      const detail = axiosErr.response?.data?.detail ?? "Erreur lors de l'inscription."
      // An unconfirmed account also lands here: point to the login page, which
      // offers to resend the confirmation email.
      setError(
        /already registered/i.test(detail)
          ? 'Un compte existe déjà avec cet e-mail. Connectez-vous — si vous ne l’avez jamais confirmé, la page de connexion vous proposera de renvoyer l’e-mail de confirmation.'
          : detail,
      )
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-[calc(100vh-64px)] flex items-center justify-center px-4">
      <div className="w-full max-w-md">
        {/* Email Confirmation Prompt */}
        {showConfirmationPrompt && (
          <div className="fixed inset-0 bg-black/70 flex items-center justify-center px-4 z-50">
            <div className="bg-slate-900 border border-purple-500/30 rounded-2xl p-8 max-w-md w-full text-center shadow-2xl">
              <div className="inline-flex items-center justify-center w-16 h-16 rounded-full bg-green-500/20 mb-4">
                <Mail className="w-8 h-8 text-green-400" />
              </div>
              <h2 className="text-2xl font-bold text-white mb-2">Check Your Email</h2>
              <p className="text-gray-200 mb-6">
                We've sent a confirmation link to <strong className="text-purple-400">{email}</strong>. Click the link to verify your email and activate your account.
              </p>
              <p className="text-sm text-gray-400 mb-6">
                The link will expire in 24 hours. Don't see the email? Check your spam folder.
              </p>
              <button
                onClick={() => navigate('/login')}
                className="w-full py-2.5 bg-purple-600 hover:bg-purple-500 text-white font-semibold rounded-lg transition"
              >
                Go to Login
              </button>
            </div>
          </div>
        )}

        {/* Header */}
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-purple-600/20 mb-4">
            <Film className="w-7 h-7 text-purple-400" />
          </div>
          <h1 className="text-2xl font-bold text-white">Create Account</h1>
          <p className="text-gray-400 mt-1">2 free generations included</p>
        </div>

        {/* Card */}
        <div className="bg-white/5 border border-white/10 rounded-2xl p-8 space-y-4">
          {error && (
            <div className="bg-red-500/10 border border-red-500/30 text-red-400 rounded-lg px-4 py-3 text-sm">
              {error}
            </div>
          )}

          {/* Google */}
          <button
            onClick={() => authApi.googleLogin()}
            className="w-full flex items-center justify-center gap-3 px-4 py-2.5 border border-white/20 rounded-lg text-white hover:bg-white/10 transition text-sm font-medium"
          >
            <Chrome className="w-4 h-4" />
            Continue with Google
          </button>

          <div className="flex items-center gap-3">
            <div className="flex-1 h-px bg-white/10" />
            <span className="text-gray-500 text-xs">or</span>
            <div className="flex-1 h-px bg-white/10" />
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {/* Full name */}
            <div>
              <label className="block text-sm text-gray-400 mb-1.5">Full Name</label>
              <div className="relative">
                <User className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-500" />
                <input
                  type="text"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="John Doe"
                  className="w-full pl-10 pr-4 py-2.5 bg-white/5 border border-white/10 rounded-lg text-white placeholder-gray-500 focus:outline-none focus:border-purple-500 transition text-sm"
                />
              </div>
            </div>

            {/* Email */}
            <div>
              <label className="block text-sm text-gray-400 mb-1.5">Email</label>
              <div className="relative">
                <Mail className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-500" />
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="john@example.com"
                  required
                  className="w-full pl-10 pr-4 py-2.5 bg-white/5 border border-white/10 rounded-lg text-white placeholder-gray-500 focus:outline-none focus:border-purple-500 transition text-sm"
                />
              </div>
            </div>

            {/* Password */}
            <div>
              <label className="block text-sm text-gray-400 mb-1.5">Password</label>
              <div className="relative">
                <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-500" />
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="At least 8 characters"
                  required
                  className="w-full pl-10 pr-4 py-2.5 bg-white/5 border border-white/10 rounded-lg text-white placeholder-gray-500 focus:outline-none focus:border-purple-500 transition text-sm"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 bg-purple-600 hover:bg-purple-500 disabled:opacity-50 disabled:cursor-not-allowed text-white font-semibold rounded-lg transition text-sm"
            >
              {loading ? 'Creating...' : 'Create Account'}
            </button>
          </form>

          <p className="text-center text-sm text-gray-400">
            Already have an account?{' '}
            <Link to="/login" className="text-purple-400 hover:text-purple-300 transition">
              Sign in
            </Link>
          </p>
        </div>
      </div>
    </div>
  )
}
