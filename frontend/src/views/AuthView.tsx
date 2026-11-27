import { useState, type FormEvent } from 'react'
import { Layers, Sparkles } from 'lucide-react'
import {
  confirmForgotPassword,
  confirmSignUp,
  forgotPassword,
  isCognitoConfigured,
  signIn,
  signUp,
  type CognitoSession,
} from '../lib/cognito'

interface AuthViewProps {
  onAuthenticated: (session: CognitoSession) => void
  onEnterDemo: () => void
}

type AuthMode = 'signin' | 'signup' | 'confirm' | 'forgot' | 'reset'

export function AuthView({ onAuthenticated, onEnterDemo }: AuthViewProps) {
  const [mode, setMode] = useState<AuthMode>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [info, setInfo] = useState<string | null>(null)

  const cognitoReady = isCognitoConfigured()

  const switchMode = (next: AuthMode) => {
    setError(null)
    setInfo(null)
    setMode(next)
  }

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    setInfo(null)
    setLoading(true)
    try {
      const trimmedEmail = email.trim()
      if (mode === 'signup') {
        await signUp(trimmedEmail, password)
        setInfo('Check your email for a 6-digit verification code.')
        setMode('confirm')
      } else if (mode === 'confirm') {
        await confirmSignUp(trimmedEmail, code)
        const session = await signIn(trimmedEmail, password)
        onAuthenticated(session)
      } else if (mode === 'forgot') {
        await forgotPassword(trimmedEmail)
        setInfo('Reset code sent! Check your email and choose a new password.')
        setPassword('')
        setCode('')
        setMode('reset')
      } else if (mode === 'reset') {
        await confirmForgotPassword(trimmedEmail, code, password)
        const session = await signIn(trimmedEmail, password)
        onAuthenticated(session)
      } else {
        const session = await signIn(trimmedEmail, password)
        onAuthenticated(session)
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Authentication failed')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex min-h-dvh items-center justify-center bg-[#090b0e] px-4 py-8 text-[#f3f5f7]">
      <div className="w-full max-w-sm rounded-2xl border border-[#1f2733] bg-[#11151b] p-6">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#22c58b]/15 text-[#22c58b] ring-1 ring-[#22c58b]/30">
            <Layers className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight">Arca</h1>
            <p className="text-xs text-[#687588]">Daily Automations &amp; Wealth OS</p>
          </div>
        </div>

        {cognitoReady ? (
          <form onSubmit={handleSubmit} className="mt-6 space-y-4">
            <div>
              <label htmlFor="auth-email" className="block text-xs font-medium text-[#98a4b5]">
                Email
              </label>
              <input
                id="auth-email"
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="mt-1.5 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
              />
            </div>

            {(mode === 'confirm' || mode === 'reset') && (
              <div>
                <label htmlFor="auth-code" className="block text-xs font-medium text-[#98a4b5]">
                  6-Digit Email Code
                </label>
                <input
                  id="auth-code"
                  type="text"
                  inputMode="numeric"
                  required
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm tracking-widest text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>
            )}

            {(mode === 'signin' || mode === 'signup' || mode === 'reset') && (
              <div>
                <div className="flex items-center justify-between">
                  <label htmlFor="auth-pass" className="block text-xs font-medium text-[#98a4b5]">
                    {mode === 'reset' ? 'New Password' : 'Password'}
                  </label>
                  {mode === 'signin' && (
                    <button
                      type="button"
                      onClick={() => switchMode('forgot')}
                      className="text-xs font-medium text-[#22c58b] hover:underline"
                    >
                      Forgot password?
                    </button>
                  )}
                </div>
                <input
                  id="auth-pass"
                  type="password"
                  required
                  minLength={8}
                  autoComplete={mode === 'signin' ? 'current-password' : 'new-password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3.5 py-2.5 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>
            )}

            {error && (
              <p role="alert" className="rounded-lg bg-[#f06464]/15 px-3 py-2 text-xs text-[#f06464]">
                {error}
              </p>
            )}
            {info && (
              <p role="status" className="rounded-lg bg-[#22c58b]/15 px-3 py-2 text-xs text-[#22c58b]">
                {info}
              </p>
            )}

            <button
              type="submit"
              disabled={loading}
              className="w-full rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] transition hover:bg-[#1eb37d] disabled:opacity-60"
            >
              {loading
                ? 'Please wait...'
                : mode === 'signup'
                  ? 'Create Account'
                  : mode === 'confirm'
                    ? 'Verify & Sign In'
                    : mode === 'forgot'
                      ? 'Send Reset Code'
                      : mode === 'reset'
                        ? 'Reset Password & Sign In'
                        : 'Sign In'}
            </button>

            <div className="flex justify-center pt-1 text-xs text-[#98a4b5]">
              {mode === 'signin' ? (
                <button
                  type="button"
                  onClick={() => switchMode('signup')}
                  className="hover:text-[#f3f5f7]"
                >
                  Need an account? Sign up
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => switchMode('signin')}
                  className="hover:text-[#f3f5f7]"
                >
                  Back to Sign In
                </button>
              )}
            </div>
          </form>
        ) : (
          <p className="mt-5 text-xs text-[#98a4b5]">
            Running in local preview without AWS Cognito keys configured.
          </p>
        )}

        <div className="mt-5 border-t border-[#1f2733] pt-4">
          <button
            type="button"
            onClick={onEnterDemo}
            className="flex w-full items-center justify-center gap-2 rounded-xl border border-[#1f2733] bg-[#090b0e] py-2.5 text-xs font-medium text-[#f3f5f7] transition hover:border-[#2d3848]"
          >
            <Sparkles className="h-3.5 w-3.5 text-[#e5a54b]" />
            Explore Interactive Demo
          </button>
        </div>
      </div>
    </div>
  )
}
