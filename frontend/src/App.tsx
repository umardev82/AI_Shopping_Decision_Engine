import { BrowserRouter, Link, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { ComparePage } from './pages/ComparePage'
import { HowPage } from './pages/HowPage'
import { InsightsPage } from './pages/InsightsPage'
import { ProfilePage } from './pages/ProfilePage'
import { ResultsPage } from './pages/ResultsPage'
import { SearchPage } from './pages/SearchPage'
import { AppState } from './state'

export default function App() {
  return <AppState><BrowserRouter><Routes><Route element={<Layout />}>
    <Route index element={<SearchPage />} />
    <Route path="search/:id" element={<ResultsPage />} />
    <Route path="compare" element={<ComparePage />} />
    <Route path="profile" element={<ProfilePage />} />
    <Route path="how" element={<HowPage />} />
    <Route path="insights" element={<InsightsPage />} />
    <Route path="*" element={<div className="wrap band"><h2>Page not found</h2><p style={{ marginTop: 10 }}><Link to="/">Go to search</Link></p></div>} />
  </Route></Routes></BrowserRouter></AppState>
}
