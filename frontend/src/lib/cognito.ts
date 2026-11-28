const CLIENT_ID = import.meta.env.VITE_COGNITO_CLIENT_ID || ''
const REGION = import.meta.env.VITE_AWS_REGION || 'eu-north-1'
const ENDPOINT = `https://cognito-idp.${REGION}.amazonaws.com/`
const STORAGE_KEY = 'arca.auth.session'

export interface CognitoSession {
  email: string
  idToken: string
  accessToken: string
  refreshToken: string
  expiresAt: number
}

export function isCognitoConfigured(): boolean {
  return Boolean(CLIENT_ID)
}

async function cognitoRequest<T>(target: string, body: Record<string, unknown>): Promise<T> {
  const res = await fetch(ENDPOINT, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/x-amz-json-1.1',
      'X-Amz-Target': `AWSCognitoIdentityProviderService.${target}`,
    },
    body: JSON.stringify(body),
  })
  const data = (await res.json()) as Record<string, unknown>
  if (!res.ok) {
    const msg =
      typeof data.message === 'string'
        ? data.message
        : typeof data.__type === 'string'
          ? data.__type
          : 'Authentication request failed'
    throw new Error(msg)
  }
  return data as T
}

export function loadSession(): CognitoSession | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as CognitoSession
    if (!parsed.idToken) return null
    return parsed
  } catch {
    return null
  }
}

export function saveSession(session: CognitoSession): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(session))
}

export function clearSession(): void {
  localStorage.removeItem(STORAGE_KEY)
}

export async function signUp(email: string, password: string): Promise<void> {
  await cognitoRequest('SignUp', {
    ClientId: CLIENT_ID,
    Username: email,
    Password: password,
    UserAttributes: [{ Name: 'email', Value: email }],
  })
}

export async function confirmSignUp(email: string, code: string): Promise<void> {
  await cognitoRequest('ConfirmSignUp', {
    ClientId: CLIENT_ID,
    Username: email,
    ConfirmationCode: code.trim(),
  })
}

export async function forgotPassword(email: string): Promise<void> {
  await cognitoRequest('ForgotPassword', {
    ClientId: CLIENT_ID,
    Username: email,
  })
}

export async function confirmForgotPassword(
  email: string,
  code: string,
  newPassword: string,
): Promise<void> {
  await cognitoRequest('ConfirmForgotPassword', {
    ClientId: CLIENT_ID,
    Username: email,
    ConfirmationCode: code.trim(),
    Password: newPassword,
  })
}

export interface EmailOtpChallenge {
  email: string
  username: string
  session: string
}

export async function startEmailOtpSignIn(email: string): Promise<EmailOtpChallenge> {
  const resp = await cognitoRequest<{
    ChallengeName?: string
    Session?: string
    ChallengeParameters?: Record<string, string>
  }>('InitiateAuth', {
    AuthFlow: 'USER_AUTH',
    ClientId: CLIENT_ID,
    AuthParameters: {
      USERNAME: email,
      PREFERRED_CHALLENGE: 'EMAIL_OTP',
    },
  })

  if (!resp.Session) {
    throw new Error('Could not start Email OTP sign-in. Make sure your account exists.')
  }

  return {
    email,
    username: resp.ChallengeParameters?.USERNAME || email,
    session: resp.Session,
  }
}

export async function verifyEmailOtpSignIn(
  challenge: EmailOtpChallenge,
  code: string,
): Promise<CognitoSession> {
  const resp = await cognitoRequest<{
    AuthenticationResult?: {
      IdToken: string
      AccessToken: string
      RefreshToken: string
      ExpiresIn: number
    }
  }>('RespondToAuthChallenge', {
    ClientId: CLIENT_ID,
    ChallengeName: 'EMAIL_OTP',
    Session: challenge.session,
    ChallengeResponses: {
      USERNAME: challenge.username,
      EMAIL_OTP_CODE: code.trim(),
    },
  })

  const auth = resp.AuthenticationResult
  if (!auth?.IdToken) {
    throw new Error('Invalid or expired OTP code')
  }

  const session: CognitoSession = {
    email: challenge.email,
    idToken: auth.IdToken,
    accessToken: auth.AccessToken,
    refreshToken: auth.RefreshToken,
    expiresAt: Date.now() + auth.ExpiresIn * 1000 - 60_000,
  }
  saveSession(session)
  return session
}

export async function signIn(email: string, password: string): Promise<CognitoSession> {
  const resp = await cognitoRequest<{
    AuthenticationResult?: {
      IdToken: string
      AccessToken: string
      RefreshToken: string
      ExpiresIn: number
    }
  }>('InitiateAuth', {
    AuthFlow: 'USER_PASSWORD_AUTH',
    ClientId: CLIENT_ID,
    AuthParameters: {
      USERNAME: email,
      PASSWORD: password,
    },
  })

  const auth = resp.AuthenticationResult
  if (!auth?.IdToken) {
    throw new Error('Sign in did not return a valid session token')
  }

  const session: CognitoSession = {
    email,
    idToken: auth.IdToken,
    accessToken: auth.AccessToken,
    refreshToken: auth.RefreshToken,
    expiresAt: Date.now() + auth.ExpiresIn * 1000 - 60_000,
  }
  saveSession(session)
  return session
}

let inflightRefresh: Promise<string | null> | null = null

export async function getValidToken(): Promise<string | null> {
  const session = loadSession()
  if (!session) return null
  if (Date.now() < session.expiresAt) return session.idToken
  if (!session.refreshToken || !CLIENT_ID) return null

  if (!inflightRefresh) {
    inflightRefresh = (async () => {
      try {
        const resp = await cognitoRequest<{
          AuthenticationResult?: {
            IdToken: string
            AccessToken: string
            ExpiresIn: number
          }
        }>('InitiateAuth', {
          AuthFlow: 'REFRESH_TOKEN_AUTH',
          ClientId: CLIENT_ID,
          AuthParameters: {
            REFRESH_TOKEN: session.refreshToken,
          },
        })
        const auth = resp.AuthenticationResult
        if (!auth?.IdToken) return null
        const updated: CognitoSession = {
          ...session,
          idToken: auth.IdToken,
          accessToken: auth.AccessToken,
          expiresAt: Date.now() + auth.ExpiresIn * 1000 - 60_000,
        }
        saveSession(updated)
        return updated.idToken
      } catch {
        clearSession()
        return null
      } finally {
        inflightRefresh = null
      }
    })()
  }
  return inflightRefresh
}
