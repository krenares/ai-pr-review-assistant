import { Navigate, Route, Routes } from 'react-router'
import DashboardLayout from './layouts/DashboardLayout'
import DashboardPage from './pages/DashboardPage'
import NewReviewPage from './pages/NewReviewPage'
import ReviewHistoryPage from './pages/ReviewHistoryPage'
import ReviewDetailPage from './pages/ReviewDetailPage'
import GitHubCommentsPage from './pages/GitHubCommentsPage'
import ComparisonPage from './pages/ComparisonPage'
import SettingsPage from './pages/SettingsPage'
import StaticAnalysisPage from './pages/StaticAnalysisPage'
import StaticHistoryPage from './pages/StaticHistoryPage'
import StaticScanDetailPage from './pages/StaticScanDetailPage'
import QualityAssessmentPage from './pages/QualityAssessmentPage'
import EmptyState from './components/EmptyState'

export default function App() {
  return (
    <Routes>
      <Route element={<DashboardLayout />}>
        <Route index element={<Navigate to="/dashboard" replace />} />
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="reviews/new" element={<NewReviewPage />} />
        <Route path="reviews/history" element={<ReviewHistoryPage />} />
        <Route path="reviews/history/:reviewId" element={<ReviewDetailPage />} />
        <Route path="reviews/history/:reviewId/github-comments" element={<GitHubCommentsPage />} />
        <Route path="comparison" element={<ComparisonPage />} />
        <Route path="quality-assessment" element={<QualityAssessmentPage />} />
        <Route path="static-analysis" element={<StaticAnalysisPage />} />
        <Route path="static-analysis/history" element={<StaticHistoryPage />} />
        <Route path="static-analysis/history/:scanId" element={<StaticScanDetailPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<EmptyState icon="dashboard" title="Page not found"
          description="This page does not exist. Return to the dashboard to continue."
          actionLabel="Back to dashboard" actionTo="/dashboard" />} />
      </Route>
    </Routes>
  )
}
