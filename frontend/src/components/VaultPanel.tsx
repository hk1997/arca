import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import {
  Check,
  Copy,
  Download,
  ExternalLink,
  Eye,
  EyeOff,
  KeyRound,
  Lock,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  ShieldAlert,
  Sparkles,
  Trash2,
  Unlock,
  X,
} from 'lucide-react'
import { apiFetch } from '../lib/api'
import {
  type DecryptedVaultItem,
  type RawVaultItem,
  type UnlockedVaultKeys,
  type VaultMetaResponse,
  createVaultSetupPayload,
  decryptVaultEntry,
  encryptVaultEntry,
  generateStrongPassword,
  newVaultItemId,
  unlockVaultKeys,
} from '../lib/vaultCrypto'
import { useArca } from '../state/arcaStore'

const AUTO_LOCK_MS = 5 * 60 * 1000 // 5 minutes of inactivity
const VAULT_CATEGORIES = ['Login', 'Finance', 'Travel', 'Work', 'Streaming', 'Wi-Fi', 'Card']

function safeExternalUrl(raw: string): string | null {
  const trimmed = raw.trim()
  if (!trimmed) return null
  try {
    const candidate = /^https?:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`
    const parsed = new URL(candidate)
    return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.toString() : null
  } catch {
    return null
  }
}

export function VaultPanel() {
  const { mode, userId } = useArca()
  const effectiveUserId = userId || 'demo-user'

  const [meta, setMeta] = useState<VaultMetaResponse | null>(null)
  const [loadingMeta, setLoadingMeta] = useState(true)
  const [keys, setKeys] = useState<UnlockedVaultKeys | null>(null)
  const [rawItems, setRawItems] = useState<RawVaultItem[]>([])
  const [items, setItems] = useState<DecryptedVaultItem[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // Setup & Unlock form state
  const [passphrase, setPassphrase] = useState('')
  const [confirmPassphrase, setConfirmPassphrase] = useState('')
  const [showPassInput, setShowPassInput] = useState(false)

  // Unlocked UI state
  const [search, setSearch] = useState('')
  const [catFilter, setCatFilter] = useState<string>('All')
  const [revealedIds, setRevealedIds] = useState<Record<string, boolean>>({})
  const [copiedKey, setCopiedKey] = useState<string | null>(null)

  // Create / Edit modal state
  const [modalOpen, setModalOpen] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [fTitle, setFTitle] = useState('')
  const [fUsername, setFUsername] = useState('')
  const [fPassword, setFPassword] = useState('')
  const [fUrl, setFUrl] = useState('')
  const [fCategory, setFCategory] = useState('Login')
  const [fNotes, setFNotes] = useState('')
  const [genLength, setGenLength] = useState(20)
  const [genSymbols, setGenSymbols] = useState(true)

  const lockTimerRef = useRef<number | null>(null)

  const lockVault = useCallback(() => {
    setKeys(null)
    setItems([])
    setRevealedIds({})
    setPassphrase('')
    setConfirmPassphrase('')
    setModalOpen(false)
    if (lockTimerRef.current !== null) {
      window.clearTimeout(lockTimerRef.current)
      lockTimerRef.current = null
    }
  }, [])

  const bumpAutoLock = useCallback(() => {
    if (!keys) return
    if (lockTimerRef.current !== null) {
      window.clearTimeout(lockTimerRef.current)
    }
    lockTimerRef.current = window.setTimeout(() => {
      lockVault()
    }, AUTO_LOCK_MS)
  }, [keys, lockVault])

  useEffect(() => {
    if (!keys) return
    bumpAutoLock()
    return () => {
      if (lockTimerRef.current !== null) {
        window.clearTimeout(lockTimerRef.current)
      }
    }
  }, [keys, bumpAutoLock])

  // Wipe keys cleanly if component unmounts (e.g. user leaves Brain tab)
  useEffect(() => {
    return () => {
      if (lockTimerRef.current !== null) {
        window.clearTimeout(lockTimerRef.current)
      }
    }
  }, [])

  // Load vault metadata on mount
  useEffect(() => {
    let active = true
    if (mode !== 'live') {
      setMeta((prev) => prev ?? { initialized: false })
      setLoadingMeta(false)
      return
    }
    setLoadingMeta(true)
    apiFetch<VaultMetaResponse>('/api/v1/vault/meta')
      .then((res) => {
        if (active) setMeta(res)
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : 'Failed to load vault status')
      })
      .finally(() => {
        if (active) setLoadingMeta(false)
      })
    return () => {
      active = false
    }
  }, [mode])

  const loadAndDecryptItems = useCallback(
    async (unlockedKeys: UnlockedVaultKeys) => {
      let encryptedList: RawVaultItem[] = rawItems
      if (mode === 'live') {
        encryptedList = await apiFetch<RawVaultItem[]>('/api/v1/vault/items')
        setRawItems(encryptedList)
      }
      const decrypted: DecryptedVaultItem[] = []
      for (const raw of encryptedList) {
        try {
          decrypted.push(await decryptVaultEntry(effectiveUserId, raw, unlockedKeys))
        } catch {
          // Keep entry visible as unreadable rather than crashing entire vault
          decrypted.push({
            id: raw.id,
            title: raw.label || 'Encrypted Entry',
            username: '',
            password: '',
            url: '',
            category: raw.category || 'Login',
            notes: 'Could not decrypt this entry.',
            encryptionMode: raw.encryption_mode,
            source: raw.source,
            createdAt: raw.created_at,
            updatedAt: raw.updated_at,
          })
        }
      }
      decrypted.sort((a, b) => a.title.localeCompare(b.title))
      setItems(decrypted)
    },
    [effectiveUserId, mode, rawItems],
  )

  const handleSetup = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    if (passphrase.length < 10) {
      setError('Use at least 10 characters for your Master Vault Passphrase.')
      return
    }
    if (passphrase !== confirmPassphrase) {
      setError('Passphrases do not match.')
      return
    }
    setBusy(true)
    try {
      const { payload, keys: derivedKeys } = await createVaultSetupPayload(
        effectiveUserId,
        passphrase,
      )
      if (mode === 'live') {
        await apiFetch('/api/v1/vault/setup', {
          method: 'POST',
          body: JSON.stringify(payload),
        })
      }
      setMeta({ initialized: true, ...payload, created_at: new Date().toISOString() })
      setKeys(derivedKeys)
      setPassphrase('')
      setConfirmPassphrase('')
      setItems([])
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Vault setup failed')
    } finally {
      setBusy(false)
    }
  }

  const handleUnlock = async (e: FormEvent) => {
    e.preventDefault()
    if (!meta || !passphrase) return
    setError(null)
    setBusy(true)
    try {
      const derivedKeys = await unlockVaultKeys(effectiveUserId, passphrase, meta)
      setKeys(derivedKeys)
      setPassphrase('')
      await loadAndDecryptItems(derivedKeys)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Incorrect Master Passphrase')
    } finally {
      setBusy(false)
    }
  }

  const openCreate = () => {
    bumpAutoLock()
    setEditingId(null)
    setFTitle('')
    setFUsername('')
    setFPassword(generateStrongPassword(genLength, genSymbols))
    setFUrl('')
    setFCategory('Login')
    setFNotes('')
    setModalOpen(true)
  }

  const openEdit = (item: DecryptedVaultItem) => {
    bumpAutoLock()
    setEditingId(item.id)
    setFTitle(item.title)
    setFUsername(item.username)
    setFPassword(item.password)
    setFUrl(item.url)
    setFCategory(item.category || 'Login')
    setFNotes(item.notes)
    setModalOpen(true)
  }

  const handleSaveItem = async (e: FormEvent) => {
    e.preventDefault()
    if (!keys || !fTitle.trim() || !fPassword) return
    bumpAutoLock()
    setBusy(true)
    setError(null)
    try {
      const itemId = editingId || newVaultItemId()
      const secret = {
        title: fTitle.trim(),
        username: fUsername.trim(),
        password: fPassword,
        url: fUrl.trim(),
        category: fCategory.trim() || 'Login',
        notes: fNotes.trim(),
      }
      const { iv_b64, ciphertext_b64 } = await encryptVaultEntry(
        effectiveUserId,
        itemId,
        secret,
        keys.masterKey,
      )
      const nowIso = new Date().toISOString()
      let savedRaw: RawVaultItem = {
        id: itemId,
        label: secret.title,
        category: secret.category,
        encryption_mode: 'master',
        iv_b64,
        ciphertext_b64,
        source: 'web',
        created_at: nowIso,
        updated_at: nowIso,
      }
      if (mode === 'live') {
        savedRaw = await apiFetch<RawVaultItem>('/api/v1/vault/items', {
          method: 'POST',
          body: JSON.stringify({
            id: itemId,
            label: secret.title,
            category: secret.category,
            iv_b64,
            ciphertext_b64,
          }),
        })
      }
      setRawItems((prev) => {
        const exists = prev.some((r) => r.id === savedRaw.id)
        return exists ? prev.map((r) => (r.id === savedRaw.id ? savedRaw : r)) : [savedRaw, ...prev]
      })
      const decryptedItem: DecryptedVaultItem = {
        id: savedRaw.id,
        ...secret,
        encryptionMode: 'master',
        source: 'web',
        createdAt: savedRaw.created_at,
        updatedAt: savedRaw.updated_at,
      }
      setItems((prev) => {
        const exists = prev.some((i) => i.id === decryptedItem.id)
        const next = exists
          ? prev.map((i) => (i.id === decryptedItem.id ? decryptedItem : i))
          : [decryptedItem, ...prev]
        return next.sort((a, b) => a.title.localeCompare(b.title))
      })
      setModalOpen(false)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to encrypt & save password')
    } finally {
      setBusy(false)
    }
  }

  const handleDelete = async (itemId: string) => {
    bumpAutoLock()
    if (mode === 'live') {
      await apiFetch(`/api/v1/vault/items/${itemId}`, { method: 'DELETE' })
    }
    setRawItems((prev) => prev.filter((r) => r.id !== itemId))
    setItems((prev) => prev.filter((i) => i.id !== itemId))
  }

  const handleCopy = (key: string, value: string, autoClear = false) => {
    bumpAutoLock()
    void navigator.clipboard?.writeText(value)
    setCopiedKey(key)
    window.setTimeout(() => setCopiedKey((curr) => (curr === key ? null : curr)), 2000)
    if (autoClear) {
      window.setTimeout(() => {
        if (document.hasFocus()) {
          void navigator.clipboard?.writeText('').catch(() => {})
        }
      }, 30_000)
    }
  }

  const handleExportEncryptedBackup = () => {
    bumpAutoLock()
    const bundle = {
      format: 'arca-vault-encrypted-v1',
      exported_at: new Date().toISOString(),
      meta,
      items: rawItems,
    }
    const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `arca-vault-backup-${new Date().toISOString().slice(0, 10)}.json`
    a.click()
    URL.revokeObjectURL(url)
  }

  const filteredItems = useMemo(() => {
    const q = search.trim().toLowerCase()
    return items.filter((item) => {
      if (catFilter !== 'All' && item.category !== catFilter) return false
      if (!q) return true
      return (
        item.title.toLowerCase().includes(q) ||
        item.username.toLowerCase().includes(q) ||
        item.url.toLowerCase().includes(q) ||
        item.category.toLowerCase().includes(q) ||
        item.notes.toLowerCase().includes(q)
      )
    })
  }, [items, search, catFilter])

  if (loadingMeta) {
    return (
      <div className="rounded-xl border border-[#1f2733] bg-[#11151b] p-8 text-center text-xs text-[#687588]">
        Checking vault status...
      </div>
    )
  }

  // ── 1. First-Time Setup Screen ──────────────────────────────────────────────
  if (!meta?.initialized) {
    return (
      <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-5">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#22c58b]/15 text-[#22c58b]">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-[#f3f5f7]">
              Set Up Zero-Knowledge Password Vault
            </h2>
            <p className="text-xs text-[#687588]">
              AES-256-GCM + RSA-OAEP-256 · Encrypted in your browser
            </p>
          </div>
        </div>

        <div className="mt-4 space-y-2 rounded-lg border border-[#e5a54b]/30 bg-[#e5a54b]/10 p-3 text-xs text-[#f3f5f7]">
          <p className="flex items-center gap-1.5 font-semibold text-[#e5a54b]">
            <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
            Zero-Knowledge Notice
          </p>
          <p className="text-[11px] leading-relaxed text-[#cbd5e1]">
            Your Master Vault Passphrase <strong>never leaves this device</strong>. Arca stores
            encrypted blobs + your RSA public key so <strong>Gemini MCP can add or update</strong>{' '}
            passwords write-only without ever being able to read them back. If you forget this
            passphrase, entries cannot be recovered.
          </p>
        </div>

        <form onSubmit={(e) => void handleSetup(e)} className="mt-4 space-y-3">
          <div>
            <label htmlFor="vlt-setup-pass" className="block text-xs font-medium text-[#98a4b5]">
              Master Vault Passphrase (min 10 characters)
            </label>
            <div className="mt-1 flex items-center rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 focus-within:border-[#22c58b]">
              <input
                id="vlt-setup-pass"
                type={showPassInput ? 'text' : 'password'}
                required
                minLength={10}
                autoComplete="new-password"
                value={passphrase}
                onChange={(e) => setPassphrase(e.target.value)}
                placeholder="Choose a strong memorable passphrase..."
                className="w-full bg-transparent text-sm text-[#f3f5f7] outline-none"
              />
              <button
                type="button"
                onClick={() => setShowPassInput((v) => !v)}
                aria-label="Toggle passphrase visibility"
                className="text-[#687588] hover:text-[#f3f5f7]"
              >
                {showPassInput ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>

          <div>
            <label htmlFor="vlt-setup-confirm" className="block text-xs font-medium text-[#98a4b5]">
              Confirm Master Passphrase
            </label>
            <input
              id="vlt-setup-confirm"
              type={showPassInput ? 'text' : 'password'}
              required
              minLength={10}
              autoComplete="new-password"
              value={confirmPassphrase}
              onChange={(e) => setConfirmPassphrase(e.target.value)}
              placeholder="Re-enter your passphrase..."
              className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
            />
          </div>

          {error && <p className="text-xs text-[#f06464]">{error}</p>}

          <button
            type="submit"
            disabled={busy}
            className="w-full rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] transition hover:bg-[#1eb37d] disabled:opacity-40"
          >
            {busy ? 'Generating 2048-bit Keys & Initializing...' : 'Create Encrypted Vault'}
          </button>
        </form>
      </section>
    )
  }

  // ── 2. Locked Vault Screen ──────────────────────────────────────────────────
  if (!keys) {
    return (
      <section className="rounded-xl border border-[#1f2733] bg-[#11151b] p-5">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#38bdf8]/15 text-[#38bdf8]">
            <Lock className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-[#f3f5f7]">Password Vault Locked</h2>
            <p className="text-xs text-[#687588]">
              Enter your Master Passphrase to decrypt locally in memory
            </p>
          </div>
        </div>

        <form onSubmit={(e) => void handleUnlock(e)} className="mt-4 space-y-3">
          <div className="flex items-center rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 focus-within:border-[#38bdf8]">
            <KeyRound className="mr-2 h-4 w-4 shrink-0 text-[#687588]" />
            <input
              type={showPassInput ? 'text' : 'password'}
              required
              autoComplete="current-password"
              aria-label="Master Vault Passphrase"
              value={passphrase}
              onChange={(e) => setPassphrase(e.target.value)}
              placeholder="Master Vault Passphrase"
              className="w-full bg-transparent text-sm text-[#f3f5f7] outline-none"
            />
            <button
              type="button"
              onClick={() => setShowPassInput((v) => !v)}
              aria-label="Toggle passphrase visibility"
              className="text-[#687588] hover:text-[#f3f5f7]"
            >
              {showPassInput ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </button>
          </div>

          {error && <p className="text-xs text-[#f06464]">{error}</p>}

          <button
            type="submit"
            disabled={busy}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#38bdf8] py-2.5 text-sm font-semibold text-[#04131d] transition hover:bg-[#0ea5e9] disabled:opacity-40"
          >
            <Unlock className="h-4 w-4" />
            {busy ? 'Deriving Key & Decrypting...' : 'Unlock Vault'}
          </button>
        </form>
      </section>
    )
  }

  // ── 3. Unlocked Vault View ──────────────────────────────────────────────────
  return (
    <div className="space-y-3.5" onClick={bumpAutoLock}>
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#22c58b]/30 bg-[#11151b] p-3">
        <div className="flex items-center gap-2 text-xs">
          <ShieldCheck className="h-4 w-4 text-[#22c58b]" />
          <span className="font-semibold text-[#f3f5f7]">Vault Unlocked</span>
          <span className="text-[11px] text-[#687588]">· Auto-locks in 5m · Solo E2EE</span>
        </div>
        <div className="flex items-center gap-1.5">
          {mode === 'live' && (
            <button
              type="button"
              onClick={() => void loadAndDecryptItems(keys)}
              title="Sync sealed entries added via Gemini MCP"
              className="rounded-lg border border-[#1f2733] bg-[#090b0e] p-1.5 text-[#98a4b5] hover:text-[#f3f5f7]"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          )}
          <button
            type="button"
            onClick={handleExportEncryptedBackup}
            title="Download Encrypted JSON Backup"
            className="inline-flex items-center gap-1 rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-[11px] font-medium text-[#98a4b5] hover:text-[#f3f5f7]"
          >
            <Download className="h-3 w-3" />
            Backup
          </button>
          <button
            type="button"
            onClick={lockVault}
            className="inline-flex items-center gap-1 rounded-lg border border-[#f06464]/35 bg-[#f06464]/10 px-2.5 py-1.5 text-[11px] font-medium text-[#f06464] hover:bg-[#f06464]/20"
          >
            <Lock className="h-3 w-3" />
            Lock
          </button>
          <button
            type="button"
            onClick={openCreate}
            className="inline-flex items-center gap-1 rounded-lg bg-[#22c58b] px-2.5 py-1.5 text-[11px] font-semibold text-[#06130e] hover:bg-[#1eb37d]"
          >
            <Plus className="h-3.5 w-3.5" />
            Add Password
          </button>
        </div>
      </div>

      {/* Search & Category Filter */}
      <div className="space-y-2">
        <div className="flex items-center gap-2 rounded-xl border border-[#1f2733] bg-[#11151b] px-3 py-2 focus-within:border-[#22c58b]">
          <Search className="h-4 w-4 text-[#687588]" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search decrypted titles, usernames, URLs, or notes..."
            aria-label="Search Password Vault"
            className="w-full bg-transparent text-sm text-[#f3f5f7] outline-none placeholder:text-[#687588]"
          />
        </div>
        <div className="flex flex-wrap gap-1.5">
          {['All', ...VAULT_CATEGORIES].map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setCatFilter(cat)}
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium transition ${
                catFilter === cat
                  ? 'bg-[#22c58b]/20 text-[#22c58b] ring-1 ring-[#22c58b]/40'
                  : 'bg-[#11151b] text-[#687588] ring-1 ring-[#1f2733] hover:text-[#f3f5f7]'
              }`}
            >
              {cat}
            </button>
          ))}
        </div>
      </div>

      {error && <p className="text-xs text-[#f06464]">{error}</p>}

      {/* Decrypted Entries */}
      {filteredItems.length === 0 ? (
        <div className="rounded-xl border border-dashed border-[#2d3848] bg-[#11151b] p-8 text-center">
          <p className="text-sm font-medium text-[#f3f5f7]">
            {items.length === 0 ? 'Your Vault is empty' : 'No matching credentials'}
          </p>
          <p className="mt-1 text-xs text-[#687588]">
            {items.length === 0
              ? 'Click "Add Password" above, or ask Gemini MCP to seal a login with vault_upsert.'
              : 'Try another search term or category.'}
          </p>
        </div>
      ) : (
        <div className="space-y-2.5">
          {filteredItems.map((item) => {
            const revealed = Boolean(revealedIds[item.id])
            const safeUrl = safeExternalUrl(item.url)
            return (
              <article
                key={item.id}
                className="rounded-xl border border-[#1f2733] bg-[#11151b] p-3.5 transition hover:border-[#2d3848]"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <h3 className="text-sm font-semibold text-[#f3f5f7]">{item.title}</h3>
                      <span className="rounded-full bg-[#171d26] px-2 py-0.5 text-[10px] font-medium text-[#98a4b5]">
                        {item.category}
                      </span>
                      {item.encryptionMode === 'sealed' && (
                        <span className="inline-flex items-center gap-0.5 rounded-full bg-[#38bdf8]/15 px-1.5 py-0.5 text-[10px] font-medium text-[#38bdf8]">
                          <Sparkles className="h-2.5 w-2.5" />
                          Sealed via MCP
                        </span>
                      )}
                    </div>
                    {safeUrl && (
                      <a
                        href={safeUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="mt-0.5 inline-flex items-center gap-1 text-[11px] text-[#38bdf8] hover:underline"
                      >
                        <span className="truncate max-w-[240px]">{item.url}</span>
                        <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                      </a>
                    )}
                  </div>

                  <div className="flex shrink-0 items-center gap-1">
                    <button
                      type="button"
                      onClick={() => openEdit(item)}
                      aria-label={`Edit ${item.title}`}
                      className="rounded-lg p-1.5 text-[#687588] hover:bg-[#171d26] hover:text-[#f3f5f7]"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDelete(item.id)}
                      aria-label={`Delete ${item.title}`}
                      className="rounded-lg p-1.5 text-[#687588] hover:bg-[#f06464]/15 hover:text-[#f06464]"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {item.username && (
                    <div className="flex items-center justify-between rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs">
                      <div className="min-w-0">
                        <span className="block text-[10px] text-[#687588]">Username</span>
                        <span className="block truncate font-mono text-[#f3f5f7]">
                          {item.username}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => handleCopy(`${item.id}:u`, item.username)}
                        aria-label={`Copy username for ${item.title}`}
                        className="ml-2 shrink-0 rounded p-1 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#22c58b]"
                      >
                        {copiedKey === `${item.id}:u` ? (
                          <Check className="h-3.5 w-3.5 text-[#22c58b]" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )}
                      </button>
                    </div>
                  )}

                  <div className="flex items-center justify-between rounded-lg border border-[#1f2733] bg-[#090b0e] px-2.5 py-1.5 text-xs">
                    <div className="min-w-0">
                      <span className="block text-[10px] text-[#687588]">Password</span>
                      <span className="block truncate font-mono text-[#f3f5f7]">
                        {revealed ? item.password : '••••••••••••'}
                      </span>
                    </div>
                    <div className="ml-2 flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        onClick={() =>
                          setRevealedIds((prev) => ({ ...prev, [item.id]: !prev[item.id] }))
                        }
                        aria-label={
                          revealed ? `Hide password for ${item.title}` : `Reveal password for ${item.title}`
                        }
                        className="rounded p-1 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#f3f5f7]"
                      >
                        {revealed ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleCopy(`${item.id}:p`, item.password, true)}
                        aria-label={`Copy password for ${item.title}`}
                        className="rounded p-1 text-[#98a4b5] hover:bg-[#171d26] hover:text-[#22c58b]"
                      >
                        {copiedKey === `${item.id}:p` ? (
                          <Check className="h-3.5 w-3.5 text-[#22c58b]" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )}
                      </button>
                    </div>
                  </div>
                </div>

                {item.notes && (
                  <p className="mt-2 whitespace-pre-wrap text-[11px] text-[#98a4b5]">{item.notes}</p>
                )}
              </article>
            )
          })}
        </div>
      )}

      {/* Add / Edit Password Modal */}
      {modalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={editingId ? 'Edit Password' : 'Add Password'}
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 backdrop-blur-xs sm:items-center sm:p-4"
        >
          <div className="max-h-[90dvh] w-full max-w-md overflow-y-auto rounded-t-2xl border border-[#1f2733] bg-[#11151b] p-5 sm:rounded-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-[#f3f5f7]">
                {editingId ? 'Edit Credential' : 'Add Encrypted Credential'}
              </h2>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                aria-label="Close Vault modal"
                className="rounded-lg p-1.5 text-[#98a4b5] hover:bg-[#171d26]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={(e) => void handleSaveItem(e)} className="mt-4 space-y-3">
              <div className="grid grid-cols-3 gap-2">
                <div className="col-span-2">
                  <label htmlFor="vlt-title" className="block text-xs font-medium text-[#98a4b5]">
                    Service / Title
                  </label>
                  <input
                    id="vlt-title"
                    type="text"
                    required
                    value={fTitle}
                    onChange={(e) => setFTitle(e.target.value)}
                    placeholder="e.g. Netflix, HMRC, GitHub"
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                  />
                </div>
                <div>
                  <label htmlFor="vlt-cat" className="block text-xs font-medium text-[#98a4b5]">
                    Category
                  </label>
                  <select
                    id="vlt-cat"
                    value={fCategory}
                    onChange={(e) => setFCategory(e.target.value)}
                    className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-2.5 py-2 text-sm text-[#f3f5f7]"
                  >
                    {VAULT_CATEGORIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <label htmlFor="vlt-user" className="block text-xs font-medium text-[#98a4b5]">
                  Username / Email
                </label>
                <input
                  id="vlt-user"
                  type="text"
                  value={fUsername}
                  onChange={(e) => setFUsername(e.target.value)}
                  placeholder="you@example.com"
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>

              <div>
                <div className="flex items-center justify-between">
                  <label htmlFor="vlt-pass" className="text-xs font-medium text-[#98a4b5]">
                    Password
                  </label>
                  <button
                    type="button"
                    onClick={() => setFPassword(generateStrongPassword(genLength, genSymbols))}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-[#22c58b] hover:underline"
                  >
                    <RefreshCw className="h-3 w-3" />
                    Generate ({genLength})
                  </button>
                </div>
                <input
                  id="vlt-pass"
                  type="text"
                  required
                  value={fPassword}
                  onChange={(e) => setFPassword(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 font-mono text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
                <div className="mt-1.5 flex items-center justify-between gap-3 text-[11px] text-[#687588]">
                  <label className="flex items-center gap-2">
                    <span>Length: {genLength}</span>
                    <input
                      type="range"
                      min={12}
                      max={32}
                      value={genLength}
                      onChange={(e) => {
                        const len = Number(e.target.value)
                        setGenLength(len)
                        setFPassword(generateStrongPassword(len, genSymbols))
                      }}
                      className="w-24 accent-[#22c58b]"
                    />
                  </label>
                  <label className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={genSymbols}
                      onChange={(e) => {
                        setGenSymbols(e.target.checked)
                        setFPassword(generateStrongPassword(genLength, e.target.checked))
                      }}
                      className="accent-[#22c58b]"
                    />
                    Symbols
                  </label>
                </div>
              </div>

              <div>
                <label htmlFor="vlt-url" className="block text-xs font-medium text-[#98a4b5]">
                  Website URL (optional)
                </label>
                <input
                  id="vlt-url"
                  type="text"
                  value={fUrl}
                  onChange={(e) => setFUrl(e.target.value)}
                  placeholder="https://..."
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>

              <div>
                <label htmlFor="vlt-notes" className="block text-xs font-medium text-[#98a4b5]">
                  Encrypted Notes (optional)
                </label>
                <textarea
                  id="vlt-notes"
                  rows={2}
                  value={fNotes}
                  onChange={(e) => setFNotes(e.target.value)}
                  placeholder="Backup codes, PIN hints, account number..."
                  className="mt-1 w-full rounded-xl border border-[#1f2733] bg-[#090b0e] px-3 py-2 text-sm text-[#f3f5f7] outline-none focus:border-[#22c58b]"
                />
              </div>

              <button
                type="submit"
                disabled={busy}
                className="w-full rounded-xl bg-[#22c58b] py-2.5 text-sm font-semibold text-[#06130e] transition hover:bg-[#1eb37d] disabled:opacity-40"
              >
                {busy ? 'Encrypting...' : editingId ? 'Update Encrypted Entry' : 'Encrypt & Save'}
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
