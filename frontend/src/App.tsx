import { AppShell } from './components/AppShell'
import { ErrorBoundary } from './components/ErrorBoundary'
import { QuickAddSheet } from './components/QuickAddSheet'
import { ArcaProvider, useArca } from './state/arcaStore'
import { AuthView } from './views/AuthView'
import { BrainView } from './views/BrainView'
import { DocumentsView } from './views/DocumentsView'
import { HomeView } from './views/HomeView'
import { HubView } from './views/HubView'
import { InvestView } from './views/InvestView'
import { SpendView } from './views/SpendView'
import { WealthView } from './views/WealthView'

function ActiveScreen() {
  const { activeTab } = useArca()
  switch (activeTab) {
    case 'wealth':
      return <WealthView />
    case 'spend':
      return <SpendView />
    case 'invest':
      return <InvestView />
    case 'brain':
      return <BrainView />
    case 'documents':
      return <DocumentsView />
    case 'hub':
      return <HubView />
    default:
      return <HomeView />
  }
}

function ArcaRoot() {
  const { authenticated, signInSuccess, enterDemo } = useArca()

  if (!authenticated) {
    return <AuthView onAuthenticated={signInSuccess} onEnterDemo={enterDemo} />
  }

  return (
    <>
      <AppShell>
        <ActiveScreen />
      </AppShell>
      <QuickAddSheet />
    </>
  )
}

export function App() {
  return (
    <ErrorBoundary>
      <ArcaProvider>
        <ArcaRoot />
      </ArcaProvider>
    </ErrorBoundary>
  )
}

export default App
