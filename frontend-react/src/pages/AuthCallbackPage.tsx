import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useSeoTags } from '../hooks/useSeoTags'

// The backend has already set the HttpOnly session cookie before this route loads.
//
// This page must NOT start its own session check: AuthProvider runs one on every
// page load, and its operation-versioning marks any older concurrent check as
// "superseded" (which rejects). Starting a second check here raced the provider's,
// so the user was signed in (navbar showed the account) while this page reported
// "Unable to complete Google sign-in". We wait for the provider's result instead.
export default function AuthCallbackPage() {
  const navigate = useNavigate()
  const { user, authChecked, loading } = useAuth()
  const { showToast } = useToast()
  const done = useRef(false)

  useSeoTags({
    title: 'Auth Callback - AI Shorts Generator',
    description: 'Processing authentication...',
  })

  // Add noindex meta tag
  useEffect(() => {
    let robotsMeta = document.querySelector('meta[name="robots"]')
    if (!robotsMeta) {
      robotsMeta = document.createElement('meta')
      robotsMeta.setAttribute('name', 'robots')
      document.head.appendChild(robotsMeta)
    }
    robotsMeta.setAttribute('content', 'noindex, nofollow')
  }, [])

  // Legacy callbacks may still contain a JWT query parameter. Never read it;
  // remove all callback query data before anything else.
  useEffect(() => {
    if (window.location.search) {
      window.history.replaceState({}, document.title, window.location.pathname)
    }
  }, [])

  const settled = authChecked && !loading
  const failed = settled && user === null

  useEffect(() => {
    if (!settled || user === null || done.current) return
    done.current = true
    showToast('Google sign-in successful 👋', 'success')
    navigate('/dashboard', { replace: true })
  }, [settled, user, navigate, showToast])

  return (
    <div className="min-h-screen bg-gray-950 flex items-center justify-center">
      <div className="text-center">
        {failed ? (
          <>
            <p className="text-gray-400">Unable to complete Google sign-in.</p>
            <button
              type="button"
              onClick={() => navigate('/login', { replace: true })}
              className="mt-4 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-500"
            >
              Back to sign in
            </button>
          </>
        ) : (
          <>
            <div className="w-10 h-10 border-2 border-purple-500 border-t-transparent rounded-full animate-spin mx-auto mb-4" />
            <p className="text-gray-400">Signing in...</p>
          </>
        )}
      </div>
    </div>
  )
}
