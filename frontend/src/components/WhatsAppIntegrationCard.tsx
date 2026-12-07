import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  Check,
  Copy,
  MessageSquare,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
} from 'lucide-react'
import { apiFetch } from '../lib/api'

interface AllowedSender {
  phone: string
  name: string
  user_id: string
  visibility?: 'solo' | 'household'
}

interface WhatsAppConfig {
  webhook_url: string
  verify_token: string
  phone_number_id: string
  display_phone: string
  has_access_token: boolean
  access_token_hint: string
  has_app_secret: boolean
  allowed_senders: AllowedSender[]
  default_visibility: 'solo' | 'household'
  reply_confirmations: boolean
  ready: boolean
  stats: {
    total_captured: number
    last_captured_at: string
    last_ignored_sender: string
    last_ignored_at: string
  }
  updated_at: string
}

interface HouseholdMemberOption {
  user_id: string
  name?: string
  email: string
}

export function WhatsAppIntegrationCard({
  mode,
  householdMembers,
}: {
  mode: string
  householdMembers: HouseholdMemberOption[]
}) {
  const [cfg, setCfg] = useState<WhatsAppConfig | null>(null)
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [savedMsg, setSavedMsg] = useState('')
  const [copiedField, setCopiedField] = useState<'url' | 'token' | null>(null)

  const [phoneNumberId, setPhoneNumberId] = useState('')
  const [displayPhone, setDisplayPhone] = useState('')
  const [accessToken, setAccessToken] = useState('')
  const [appSecret, setAppSecret] = useState('')
  const [defaultVisibility, setDefaultVisibility] = useState<'solo' | 'household'>('solo')
  const [replyConfirmations, setReplyConfirmations] = useState(true)
  const [senders, setSenders] = useState<AllowedSender[]>([])
  const [newPhone, setNewPhone] = useState('')
  const [newName, setNewName] = useState('')
  const [newUserId, setNewUserId] = useState('')

  const hydrate = useCallback((data: WhatsAppConfig) => {
    setCfg(data)
    setPhoneNumberId(data.phone_number_id || '')
    setDisplayPhone(data.display_phone || '')
    setDefaultVisibility(data.default_visibility === 'household' ? 'household' : 'solo')
    setReplyConfirmations(Boolean(data.reply_confirmations))
    setSenders(data.allowed_senders || [])
    setAccessToken('')
    setAppSecret('')
  }, [])

  const loadConfig = useCallback(async () => {
    if (mode !== 'live') return
    setLoading(true)
    setError('')
    try {
      const data = await apiFetch<WhatsAppConfig>('/api/v1/integrations/whatsapp')
      hydrate(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load WhatsApp settings')
    } finally {
      setLoading(false)
    }
  }, [hydrate, mode])

  useEffect(() => {
    void loadConfig()
  }, [loadConfig])

  useEffect(() => {
    if (!newUserId && householdMembers.length > 0) {
      setNewUserId(householdMembers[0].user_id)
    }
  }, [householdMembers, newUserId])

  const copyText = (val: string, field: 'url' | 'token') => {
    void navigator.clipboard?.writeText(val)
    setCopiedField(field)
    window.setTimeout(() => setCopiedField(null), 1800)
  }

  const addSenderRow = (phoneRaw?: string, nameRaw?: string) => {
    const digits = (phoneRaw ?? newPhone).replace(/\D+/g, '')
    if (digits.length < 7) return
    if (senders.some((s) => s.phone === digits)) return
    const selectedMember = householdMembers.find((m) => m.user_id === newUserId)
    const label =
      (nameRaw ?? newName).trim() ||
      selectedMember?.name ||
      selectedMember?.email?.split('@')[0] ||
      digits
    setSenders((prev) => [
      ...prev,
      {
        phone: digits,
        name: label,
        user_id: newUserId || householdMembers[0]?.user_id || '',
      },
    ])
    if (!phoneRaw) {
      setNewPhone('')
      setNewName('')
    }
  }

  const removeSender = (phone: string) => {
    setSenders((prev) => prev.filter((s) => s.phone !== phone))
  }

  const handleSave = async (e: FormEvent, regenerateVerifyToken = false) => {
    e.preventDefault()
    if (mode !== 'live') return
    setSaving(true)
    setError('')
    setSavedMsg('')
    try {
      // Auto-include any typed phone number even if the user didn't click "+ Add" first
      let effectiveSenders = senders
      const pendingDigits = newPhone.replace(/\D+/g, '')
      if (pendingDigits.length >= 7 && !senders.some((s) => s.phone === pendingDigits)) {
        const selectedMember = householdMembers.find((m) => m.user_id === newUserId)
        const label =
          newName.trim() ||
          selectedMember?.name ||
          selectedMember?.email?.split('@')[0] ||
          pendingDigits
        effectiveSenders = [
          ...senders,
          {
            phone: pendingDigits,
            name: label,
            user_id: newUserId || householdMembers[0]?.user_id || '',
          },
        ]
        setSenders(effectiveSenders)
        setNewPhone('')
        setNewName('')
      }

      const payload: Record<string, unknown> = {
        phone_number_id: phoneNumberId.trim(),
        display_phone: displayPhone.trim(),
        allowed_senders: effectiveSenders,
        default_visibility: defaultVisibility,
        reply_confirmations: replyConfirmations,
        regenerate_verify_token: regenerateVerifyToken,
      }
      if (accessToken.trim()) payload.access_token = accessToken.trim()
      if (appSecret.trim()) payload.app_secret = appSecret.trim()

      const updated = await apiFetch<WhatsAppConfig>('/api/v1/integrations/whatsapp', {
        method: 'PUT',
        body: JSON.stringify(payload),
      })
      hydrate(updated)
      setSavedMsg(regenerateVerifyToken ? 'Verify token rotated.' : 'WhatsApp settings saved.')
      window.setTimeout(() => setSavedMsg(''), 3000)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Save failed')
    } finally {
      setSaving(false)
    }
  }

  const resolvedWebhookUrl =
    cfg?.webhook_url && cfg.webhook_url.startsWith('http')
      ? cfg.webhook_url
      : `${window.location.origin}/webhooks/whatsapp`

  return (
    <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <MessageSquare className="h-4 w-4 text-[#22c58b]" />
          WhatsApp Selective Capture (Cloud API)
        </div>
        <div className="flex items-center gap-2">
          {cfg && (
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                cfg.ready
                  ? 'bg-[#22c58b]/15 text-[#22c58b]'
                  : 'bg-[#e5a54b]/15 text-[#e5a54b]'
              }`}
            >
              <ShieldCheck className="h-3 w-3" />
              {cfg.ready ? `Active · ${cfg.stats.total_captured} saved` : 'Finish Setup'}
            </span>
          )}
          {mode === 'live' && (
            <button
              type="button"
              onClick={() => void loadConfig()}
              disabled={loading}
              aria-label="Refresh WhatsApp settings"
              className="rounded-md border border-[#1f2733] bg-[#090b0e] p-1 text-[#98a4b5] hover:text-[#f3f5f7]"
            >
              <RefreshCw className={`h-3 w-3 ${loading ? 'animate-spin' : ''}`} />
            </button>
          )}
        </div>
      </div>

      <p className="mt-1.5 text-xs text-[#98a4b5]">
        Forward any message or photo on WhatsApp to your Cloud API number to save it privately into
        Arca Second Brain (photos stored encrypted in private S3).
      </p>

      {mode !== 'live' ? (
        <p className="mt-3 rounded-lg border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-xs text-[#687588]">
          Sign in to configure WhatsApp webhook credentials.
        </p>
      ) : (
        <>
          {/* Meta Webhook Callback URL & Verify Token */}
          <div className="mt-3 space-y-2 rounded-lg border border-[#22c58b]/25 bg-[#22c58b]/5 p-3 text-xs">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-[#a7f3d0]">Meta Webhook Callback URL</span>
              <button
                type="button"
                onClick={() => copyText(resolvedWebhookUrl, 'url')}
                className="inline-flex items-center gap-1 rounded-md border border-[#22c58b]/35 bg-[#090b0e] px-2 py-0.5 text-[11px] font-medium text-[#22c58b] hover:bg-[#171d26]"
              >
                {copiedField === 'url' ? (
                  <>
                    <Check className="h-3 w-3" /> Copied
                  </>
                ) : (
                  <>
                    <Copy className="h-3 w-3" /> Copy
                  </>
                )}
              </button>
            </div>
            <code className="block break-all rounded bg-[#090b0e] px-2.5 py-1.5 font-mono text-[11px] text-[#f3f5f7]">
              {resolvedWebhookUrl}
            </code>

            <div className="flex items-center justify-between gap-2 pt-1">
              <span className="font-medium text-[#a7f3d0]">Verify Token</span>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => cfg?.verify_token && copyText(cfg.verify_token, 'token')}
                  className="inline-flex items-center gap-1 rounded-md border border-[#22c58b]/35 bg-[#090b0e] px-2 py-0.5 text-[11px] font-medium text-[#22c58b] hover:bg-[#171d26]"
                >
                  {copiedField === 'token' ? (
                    <>
                      <Check className="h-3 w-3" /> Copied
                    </>
                  ) : (
                    <>
                      <Copy className="h-3 w-3" /> Copy
                    </>
                  )}
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={(e) => void handleSave(e, true)}
                  className="rounded-md border border-[#1f2733] bg-[#090b0e] px-2 py-0.5 text-[11px] text-[#98a4b5] hover:text-[#f3f5f7]"
                >
                  Rotate
                </button>
              </div>
            </div>
            <code className="block break-all rounded bg-[#090b0e] px-2.5 py-1.5 font-mono text-[11px] text-[#f3f5f7]">
              {cfg?.verify_token || 'Loading…'}
            </code>
          </div>

          <form onSubmit={(e) => void handleSave(e)} className="mt-3 space-y-3 text-xs">
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <label className="space-y-1">
                <span className="text-[11px] text-[#98a4b5]">
                  Meta App Secret{' '}
                  {cfg?.has_app_secret ? (
                    <span className="text-[#22c58b]">(stored)</span>
                  ) : (
                    <span className="text-[#e5a54b]">(required for HMAC)</span>
                  )}
                </span>
                <input
                  type="password"
                  autoComplete="off"
                  value={appSecret}
                  onChange={(e) => setAppSecret(e.target.value)}
                  placeholder={
                    cfg?.has_app_secret
                      ? 'Leave blank to keep existing secret'
                      : 'App Settings → Basic → App Secret'
                  }
                  className="w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 font-mono text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </label>

              <label className="space-y-1">
                <span className="text-[11px] text-[#98a4b5]">
                  Access Token{' '}
                  {cfg?.has_access_token ? (
                    <span className="text-[#22c58b]">({cfg.access_token_hint})</span>
                  ) : (
                    <span className="text-[#e5a54b]">(required for images/replies)</span>
                  )}
                </span>
                <input
                  type="password"
                  autoComplete="off"
                  value={accessToken}
                  onChange={(e) => setAccessToken(e.target.value)}
                  placeholder={
                    cfg?.has_access_token
                      ? 'Leave blank to keep existing token'
                      : 'Paste Meta permanent System User token'
                  }
                  className="w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 font-mono text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </label>

              <label className="space-y-1">
                <span className="text-[11px] text-[#98a4b5]">Phone Number ID</span>
                <input
                  type="text"
                  value={phoneNumberId}
                  onChange={(e) => setPhoneNumberId(e.target.value)}
                  placeholder="From WhatsApp → API Setup"
                  className="w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 font-mono text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </label>

              <label className="space-y-1">
                <span className="text-[11px] text-[#98a4b5]">Bot Phone Number (reference)</span>
                <input
                  type="text"
                  value={displayPhone}
                  onChange={(e) => setDisplayPhone(e.target.value)}
                  placeholder="+1 (555) 628-6234"
                  className="w-full rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 font-mono text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </label>
            </div>

            {/* Allowed Senders Allowlist */}
            <div className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-3">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-[#f3f5f7]">
                  Allowed WhatsApp Senders (E.164 digits)
                </span>
                <span className="text-[11px] text-[#687588]">{senders.length} allowed</span>
              </div>
              <p className="mt-0.5 text-[11px] text-[#687588]">
                Only messages from these personal phone numbers (with country code, e.g.
                447700900123) will be saved. Everyone else is ignored.
              </p>

              {cfg?.stats.last_ignored_sender &&
                !senders.some((s) => s.phone === cfg.stats.last_ignored_sender) && (
                  <div className="mt-2 flex items-center justify-between rounded-md border border-[#e5a54b]/30 bg-[#e5a54b]/10 px-2.5 py-1.5 text-[11px] text-[#e5a54b]">
                    <span>
                      Last ignored sender: <strong className="font-mono">{cfg.stats.last_ignored_sender}</strong>
                    </span>
                    <button
                      type="button"
                      onClick={() => addSenderRow(cfg.stats.last_ignored_sender)}
                      className="rounded bg-[#e5a54b] px-2 py-0.5 font-semibold text-[#090b0e]"
                    >
                      Allow
                    </button>
                  </div>
                )}

              {senders.length > 0 && (
                <ul className="mt-2 space-y-1.5">
                  {senders.map((s) => (
                    <li
                      key={s.phone}
                      className="flex items-center justify-between rounded-md border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5"
                    >
                      <div className="min-w-0">
                        <span className="font-medium text-[#f3f5f7]">{s.name}</span>
                        <span className="ml-2 font-mono text-[11px] text-[#98a4b5]">
                          +{s.phone}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => removeSender(s.phone)}
                        aria-label={`Remove ${s.phone}`}
                        className="rounded p-1 text-[#687588] hover:text-[#f06464]"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}

              <div className="mt-2.5 grid grid-cols-1 gap-1.5 sm:grid-cols-12">
                <input
                  type="text"
                  value={newPhone}
                  onChange={(e) => setNewPhone(e.target.value)}
                  placeholder="+44 7... (with country code)"
                  className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 font-mono text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b] sm:col-span-5"
                />
                <input
                  type="text"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="Label (e.g. Hardik)"
                  className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2.5 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b] sm:col-span-3"
                />
                {householdMembers.length > 0 && (
                  <select
                    value={newUserId}
                    onChange={(e) => setNewUserId(e.target.value)}
                    className="rounded-lg border border-[#1f2733] bg-[#11151b] px-2 py-1.5 text-xs text-[#f3f5f7] outline-none focus:border-[#22c58b] sm:col-span-2"
                  >
                    {householdMembers.map((m) => (
                      <option key={m.user_id} value={m.user_id}>
                        {m.name || m.email.split('@')[0]}
                      </option>
                    ))}
                  </select>
                )}
                <button
                  type="button"
                  onClick={() => addSenderRow()}
                  className="inline-flex items-center justify-center gap-1 rounded-lg border border-[#22c58b]/40 bg-[#22c58b]/15 px-2.5 py-1.5 font-medium text-[#22c58b] hover:bg-[#22c58b]/25 sm:col-span-2"
                >
                  <Plus className="h-3.5 w-3.5" /> Add
                </button>
              </div>
            </div>

            {/* Defaults & Replies */}
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <span className="text-[11px] text-[#98a4b5]">Default visibility:</span>
                <button
                  type="button"
                  onClick={() => setDefaultVisibility('solo')}
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                    defaultVisibility === 'solo'
                      ? 'bg-[#22c58b] text-[#06130e]'
                      : 'bg-[#171d26] text-[#98a4b5]'
                  }`}
                >
                  Solo
                </button>
                <button
                  type="button"
                  onClick={() => setDefaultVisibility('household')}
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                    defaultVisibility === 'household'
                      ? 'bg-[#22c58b] text-[#06130e]'
                      : 'bg-[#171d26] text-[#98a4b5]'
                  }`}
                >
                  Shared
                </button>
              </div>

              <label className="flex items-center gap-1.5 text-[11px] text-[#98a4b5]">
                <input
                  type="checkbox"
                  checked={replyConfirmations}
                  onChange={(e) => setReplyConfirmations(e.target.checked)}
                  className="h-3.5 w-3.5 accent-[#22c58b]"
                />
                Reply &ldquo;Saved ✓&rdquo; on WhatsApp
              </label>
            </div>

            {error && <p className="text-[11px] text-[#f06464]">{error}</p>}
            {savedMsg && <p className="text-[11px] text-[#22c58b]">{savedMsg}</p>}

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <p className="text-[11px] text-[#687588]">
                Prefixes: <code className="text-[#98a4b5]">todo:</code>{' '}
                <code className="text-[#98a4b5]">note:</code> · Tags:{' '}
                <code className="text-[#98a4b5]">#shared</code>{' '}
                <code className="text-[#98a4b5]">#private</code>
              </p>
              <button
                type="submit"
                disabled={saving}
                className="rounded-lg bg-[#22c58b] px-4 py-1.5 text-xs font-semibold text-[#06130e] transition hover:bg-[#1eb37d] disabled:opacity-50"
              >
                {saving ? 'Saving…' : 'Save WhatsApp Settings'}
              </button>
            </div>
          </form>
        </>
      )}
    </section>
  )
}
