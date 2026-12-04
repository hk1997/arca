/**
 * Zero-Knowledge Client-Side Cryptography for Arca Password Vault.
 *
 * Uses built-in Web Crypto API (zero external crypto dependencies):
 * - PBKDF2-SHA256 (600,000 iterations) -> non-extractable AES-256-GCM Master Key
 * - RSA-OAEP (2048-bit, SHA-256) keypair for write-only MCP Sealed Boxes
 * - AES-256-GCM with fresh 12-byte IV + AAD (`{userId}:{itemId}`) per item
 */

const VERIFIER_SENTINEL = 'ARCA_VAULT_V1'
const DEFAULT_ITERATIONS = 600_000

const te = new TextEncoder()
const td = new TextDecoder()

export interface VaultMetaResponse {
  initialized: boolean
  salt_b64?: string
  kdf?: string
  iterations?: number
  verifier_iv_b64?: string
  verifier_ct_b64?: string
  public_key_spki_b64?: string
  enc_priv_iv_b64?: string
  enc_priv_ct_b64?: string
  created_at?: string
}

export interface RawVaultItem {
  id: string
  label: string
  category: string
  encryption_mode: 'master' | 'sealed'
  iv_b64: string
  ciphertext_b64: string
  wrapped_key_b64?: string | null
  source: string
  created_at?: string
  updated_at?: string
}

export interface VaultSecretPayload {
  title: string
  username: string
  password: string
  url: string
  category: string
  notes: string
}

export interface DecryptedVaultItem extends VaultSecretPayload {
  id: string
  encryptionMode: 'master' | 'sealed'
  source: string
  createdAt?: string
  updatedAt?: string
}

export interface UnlockedVaultKeys {
  masterKey: CryptoKey
  privateKey: CryptoKey
}

function bytesToB64(bytes: Uint8Array): string {
  let bin = ''
  const chunk = 0x8000
  for (let i = 0; i < bytes.length; i += chunk) {
    bin += String.fromCharCode(...bytes.subarray(i, i + chunk))
  }
  return btoa(bin)
}

function b64ToBytes(b64: string): Uint8Array<ArrayBuffer> {
  const bin = atob(b64)
  const buf = new ArrayBuffer(bin.length)
  const out = new Uint8Array(buf)
  for (let i = 0; i < bin.length; i += 1) {
    out[i] = bin.charCodeAt(i)
  }
  return out
}

function randomBytes(length: number): Uint8Array<ArrayBuffer> {
  const buf = new ArrayBuffer(length)
  const out = new Uint8Array(buf)
  crypto.getRandomValues(out)
  return out
}

async function deriveMasterKey(
  passphrase: string,
  salt: Uint8Array<ArrayBuffer>,
  iterations = DEFAULT_ITERATIONS,
): Promise<CryptoKey> {
  const baseKey = await crypto.subtle.importKey(
    'raw',
    te.encode(passphrase),
    'PBKDF2',
    false,
    ['deriveKey'],
  )
  return crypto.subtle.deriveKey(
    { name: 'PBKDF2', salt, iterations, hash: 'SHA-256' },
    baseKey,
    { name: 'AES-GCM', length: 256 },
    false,
    ['encrypt', 'decrypt'],
  )
}

async function aesGcmEncrypt(
  key: CryptoKey,
  plaintext: Uint8Array<ArrayBuffer>,
  aadText: string,
): Promise<{ iv_b64: string; ct_b64: string }> {
  const iv = randomBytes(12)
  const ctBuf = await crypto.subtle.encrypt(
    { name: 'AES-GCM', iv, additionalData: te.encode(aadText) },
    key,
    plaintext,
  )
  return {
    iv_b64: bytesToB64(iv),
    ct_b64: bytesToB64(new Uint8Array(ctBuf)),
  }
}

async function aesGcmDecrypt(
  key: CryptoKey,
  ivB64: string,
  ctB64: string,
  aadText: string,
): Promise<Uint8Array<ArrayBuffer>> {
  const iv = b64ToBytes(ivB64)
  const ct = b64ToBytes(ctB64)
  const plainBuf = await crypto.subtle.decrypt(
    { name: 'AES-GCM', iv, additionalData: te.encode(aadText) },
    key,
    ct,
  )
  return new Uint8Array(plainBuf)
}

export async function createVaultSetupPayload(
  userId: string,
  passphrase: string,
): Promise<{
  payload: {
    salt_b64: string
    kdf: 'PBKDF2-SHA256'
    iterations: number
    verifier_iv_b64: string
    verifier_ct_b64: string
    public_key_spki_b64: string
    enc_priv_iv_b64: string
    enc_priv_ct_b64: string
  }
  keys: UnlockedVaultKeys
}> {
  const salt = randomBytes(16)
  const masterKey = await deriveMasterKey(passphrase, salt, DEFAULT_ITERATIONS)

  const verifier = await aesGcmEncrypt(
    masterKey,
    new Uint8Array(te.encode(VERIFIER_SENTINEL)),
    `${userId}:verifier`,
  )

  // Generate RSA-OAEP-256 (2048-bit) keypair for write-only MCP Sealed Boxes
  const pair = await crypto.subtle.generateKey(
    {
      name: 'RSA-OAEP',
      modulusLength: 2048,
      publicExponent: new Uint8Array([1, 0, 1]),
      hash: 'SHA-256',
    },
    true,
    ['encrypt', 'decrypt'],
  )

  const spkiBuf = await crypto.subtle.exportKey('spki', pair.publicKey)
  const pkcs8Buf = await crypto.subtle.exportKey('pkcs8', pair.privateKey)
  const encPriv = await aesGcmEncrypt(
    masterKey,
    new Uint8Array(pkcs8Buf),
    `${userId}:privkey`,
  )

  // Re-import private key as non-extractable for in-memory session use
  const nonExtractablePriv = await crypto.subtle.importKey(
    'pkcs8',
    pkcs8Buf,
    { name: 'RSA-OAEP', hash: 'SHA-256' },
    false,
    ['decrypt'],
  )

  return {
    payload: {
      salt_b64: bytesToB64(salt),
      kdf: 'PBKDF2-SHA256',
      iterations: DEFAULT_ITERATIONS,
      verifier_iv_b64: verifier.iv_b64,
      verifier_ct_b64: verifier.ct_b64,
      public_key_spki_b64: bytesToB64(new Uint8Array(spkiBuf)),
      enc_priv_iv_b64: encPriv.iv_b64,
      enc_priv_ct_b64: encPriv.ct_b64,
    },
    keys: { masterKey, privateKey: nonExtractablePriv },
  }
}

export async function unlockVaultKeys(
  userId: string,
  passphrase: string,
  meta: VaultMetaResponse,
): Promise<UnlockedVaultKeys> {
  if (
    !meta.salt_b64 ||
    !meta.verifier_iv_b64 ||
    !meta.verifier_ct_b64 ||
    !meta.enc_priv_iv_b64 ||
    !meta.enc_priv_ct_b64
  ) {
    throw new Error('Vault metadata is incomplete.')
  }

  const salt = b64ToBytes(meta.salt_b64)
  const iterations = meta.iterations || DEFAULT_ITERATIONS
  const masterKey = await deriveMasterKey(passphrase, salt, iterations)

  try {
    const checkBytes = await aesGcmDecrypt(
      masterKey,
      meta.verifier_iv_b64,
      meta.verifier_ct_b64,
      `${userId}:verifier`,
    )
    if (td.decode(checkBytes) !== VERIFIER_SENTINEL) {
      throw new Error('Incorrect Master Passphrase')
    }
  } catch {
    throw new Error('Incorrect Master Passphrase')
  }

  const privBytes = await aesGcmDecrypt(
    masterKey,
    meta.enc_priv_iv_b64,
    meta.enc_priv_ct_b64,
    `${userId}:privkey`,
  )
  const privateKey = await crypto.subtle.importKey(
    'pkcs8',
    privBytes,
    { name: 'RSA-OAEP', hash: 'SHA-256' },
    false,
    ['decrypt'],
  )

  return { masterKey, privateKey }
}

export async function encryptVaultEntry(
  userId: string,
  itemId: string,
  secret: VaultSecretPayload,
  masterKey: CryptoKey,
): Promise<{ iv_b64: string; ciphertext_b64: string }> {
  const bytes = new Uint8Array(te.encode(JSON.stringify(secret)))
  const enc = await aesGcmEncrypt(masterKey, bytes, `${userId}:${itemId}`)
  return { iv_b64: enc.iv_b64, ciphertext_b64: enc.ct_b64 }
}

export async function decryptVaultEntry(
  userId: string,
  raw: RawVaultItem,
  keys: UnlockedVaultKeys,
): Promise<DecryptedVaultItem> {
  const aad = `${userId}:${raw.id}`
  let plainBytes: Uint8Array<ArrayBuffer>

  if (raw.encryption_mode === 'sealed') {
    if (!raw.wrapped_key_b64) {
      throw new Error('Missing wrapped key on sealed vault entry')
    }
    const rawAesBuf = await crypto.subtle.decrypt(
      { name: 'RSA-OAEP' },
      keys.privateKey,
      b64ToBytes(raw.wrapped_key_b64),
    )
    const ephemeralKey = await crypto.subtle.importKey(
      'raw',
      rawAesBuf,
      { name: 'AES-GCM' },
      false,
      ['decrypt'],
    )
    plainBytes = await aesGcmDecrypt(ephemeralKey, raw.iv_b64, raw.ciphertext_b64, aad)
  } else {
    plainBytes = await aesGcmDecrypt(keys.masterKey, raw.iv_b64, raw.ciphertext_b64, aad)
  }

  const parsed = JSON.parse(td.decode(plainBytes)) as Partial<VaultSecretPayload>
  return {
    id: raw.id,
    title: parsed.title || raw.label,
    username: parsed.username || '',
    password: parsed.password || '',
    url: parsed.url || '',
    category: parsed.category || raw.category || 'Login',
    notes: parsed.notes || '',
    encryptionMode: raw.encryption_mode,
    source: raw.source || 'web',
    createdAt: raw.created_at,
    updatedAt: raw.updated_at,
  }
}

export function generateStrongPassword(length = 20, includeSymbols = true): string {
  const lower = 'abcdefghijkmnopqrstuvwxyz'
  const upper = 'ABCDEFGHJKLMNPQRSTUVWXYZ'
  const digits = '23456789'
  const symbols = '!@#$%^&*-_=+?'
  const sets = includeSymbols ? [lower, upper, digits, symbols] : [lower, upper, digits]
  const all = sets.join('')

  const pickChar = (alphabet: string): string => {
    const limit = Math.floor(256 / alphabet.length) * alphabet.length
    const buf = new Uint8Array(1)
    while (true) {
      crypto.getRandomValues(buf)
      if (buf[0] < limit) return alphabet[buf[0] % alphabet.length]
    }
  }

  const chars: string[] = sets.map((s) => pickChar(s))
  while (chars.length < Math.max(12, Math.min(length, 64))) {
    chars.push(pickChar(all))
  }
  // Fisher-Yates shuffle with CSPRNG
  for (let i = chars.length - 1; i > 0; i -= 1) {
    const buf = new Uint32Array(1)
    crypto.getRandomValues(buf)
    const j = buf[0] % (i + 1)
    const tmp = chars[i]
    chars[i] = chars[j]
    chars[j] = tmp
  }
  return chars.join('')
}

export function newVaultItemId(): string {
  const bytes = randomBytes(5)
  const hex = [...bytes].map((b) => b.toString(16).padStart(2, '0')).join('')
  return `vlt_${hex}`
}
