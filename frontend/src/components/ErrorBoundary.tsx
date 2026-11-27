import { Component, type ErrorInfo, type ReactNode } from 'react'

interface Props {
  children: ReactNode
}

interface State {
  error: Error | null
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('Arca UI error:', error, info)
  }

  render() {
    if (this.state.error) {
      return (
        <div className="flex min-h-dvh items-center justify-center bg-[#090b0e] p-6 text-[#f3f5f7]">
          <div className="w-full max-w-sm rounded-2xl border border-[#f06464]/40 bg-[#11151b] p-5">
            <h1 className="text-base font-semibold text-[#f06464]">Something went wrong</h1>
            <p className="mt-2 text-xs text-[#98a4b5]">{this.state.error.message}</p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="mt-4 w-full rounded-xl bg-[#22c58b] py-2 text-xs font-semibold text-[#06130e]"
            >
              Reload Arca
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}
