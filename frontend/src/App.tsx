import { useEffect, useState } from 'react'
import { Activity, Layers, ShieldCheck, Wallet } from 'lucide-react'

interface HealthResponse {
  status: string
  service: string
  env: string
  db: string
  timestamp: string
}

export function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    fetch('/api/health')
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        return res.json() as Promise<HealthResponse>
      })
      .then((data) => {
        if (active) setHealth(data)
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : 'Unavailable')
        }
      })
    return () => {
      active = false
    }
  }, [])

  const isHealthy = health?.status === 'ok'

  return (
    <div className="min-h-dvh bg-[#0b0f17] text-slate-100">
      <header className="sticky top-0 z-10 border-b border-slate-800/80 bg-[#0b0f17]/90 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-md items-center justify-between px-4 md:max-w-3xl">
          <div className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-500/20 text-indigo-400 ring-1 ring-indigo-500/40">
              <Layers className="h-4 w-4" />
            </div>
            <span className="text-base font-semibold tracking-tight">Arca</span>
          </div>
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
              isHealthy
                ? 'bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30'
                : 'bg-slate-800 text-slate-300 ring-1 ring-slate-700'
            }`}
          >
            <Activity className="h-3.5 w-3.5" />
            {isHealthy ? `API Online (${health.env})` : error ? 'API Offline' : 'Connecting...'}
          </span>
        </div>
      </header>

      <main className="mx-auto flex max-w-md flex-col gap-4 px-4 py-6 md:max-w-3xl">
        <section className="rounded-2xl border border-slate-800 bg-[#131a26] p-5">
          <p className="text-xs font-medium uppercase tracking-wider text-indigo-400">
            Daily Automations Superapp
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">
            Arca Infrastructure Ready
          </h1>
          <p className="mt-2 text-sm text-slate-400">
            Mobile-first PWA shell backed by AWS Lambda (Python), DynamoDB, Cognito, and
            CloudFront. Full UI mock &amp; modules coming next.
          </p>
        </section>

        <section className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="rounded-2xl border border-slate-800 bg-[#131a26] p-4">
            <div className="flex items-center gap-2 text-sm font-medium text-slate-200">
              <Wallet className="h-4 w-4 text-emerald-400" />
              Core Modules (v1)
            </div>
            <ul className="mt-2 space-y-1 text-xs text-slate-400">
              <li>• Multi-currency Wealth &amp; Accounts</li>
              <li>• Household Spending &amp; CSV Rules</li>
              <li>• Portfolio Holdings &amp; Benchmarks</li>
              <li>• Goals &amp; Nightly Automations</li>
            </ul>
          </div>

          <div className="rounded-2xl border border-slate-800 bg-[#131a26] p-4">
            <div className="flex items-center gap-2 text-sm font-medium text-slate-200">
              <ShieldCheck className="h-4 w-4 text-indigo-400" />
              System Status
            </div>
            <dl className="mt-2 space-y-1 text-xs text-slate-400">
              <div className="flex justify-between">
                <dt>Backend</dt>
                <dd className="font-mono text-slate-200">{health?.service ?? 'pending'}</dd>
              </div>
              <div className="flex justify-between">
                <dt>DynamoDB</dt>
                <dd className="font-mono text-slate-200">{health?.db ?? 'pending'}</dd>
              </div>
            </dl>
          </div>
        </section>
      </main>
    </div>
  )
}

export default App
