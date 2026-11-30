import { Route, Routes } from 'react-router'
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
import LandingPage from './pages/LandingPage'
import LoginPage from './pages/LoginPage'
import SignupPage from './pages/SignupPage'
import ResetPasswordPage from './pages/ResetPasswordPage'
import ForgotPasswordPage from './pages/ForgotPasswordPage'
import VerifyEmailPage from './pages/VerifyEmailPage'
import AccountPage from './pages/AccountPage'
import AdminUsersPage from './pages/AdminUsersPage'
import AdminDashboardPage from './pages/AdminDashboardPage'
import EmptyState from './components/EmptyState'
import { AuthProvider, PublicOnly, RequireAdmin, RequireAuth } from './auth/AuthContext'
import type { AuthState } from './auth/AuthContext'

export default function App({ initialAuth }: { initialAuth?: AuthState }) {
  return (
    <AuthProvider initial={initialAuth}>
      <Routes>
        <Route index element={<LandingPage />} />
        <Route path="login" element={<PublicOnly><LoginPage /></PublicOnly>} />
        <Route path="signup" element={<PublicOnly><SignupPage /></PublicOnly>} />
        <Route path="reset-password" element={<ResetPasswordPage />} />
        <Route path="forgot-password" element={<PublicOnly><ForgotPasswordPage /></PublicOnly>} />
        <Route path="verify-email" element={<VerifyEmailPage />} />
        <Route element={<RequireAuth><DashboardLayout /></RequireAuth>}>
          <Route path="dashboard" element={<DashboardPage />} />
          <Route path="reviews/new" element={<NewReviewPage />} />
          <Route path="reviews/history" element={<ReviewHistoryPage />} />
          <Route path="reviews/history/:reviewId" element={<ReviewDetailPage />} />
          <Route path="reviews/history/:reviewId/github-comments" element={<RequireAdmin><GitHubCommentsPage /></RequireAdmin>} />
          <Route path="comparison" element={<ComparisonPage />} />
          <Route path="quality-assessment" element={<QualityAssessmentPage />} />
          <Route path="static-analysis" element={<StaticAnalysisPage />} />
          <Route path="static-analysis/history" element={<StaticHistoryPage />} />
          <Route path="static-analysis/history/:scanId" element={<StaticScanDetailPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="account" element={<AccountPage />} />
          <Route path="admin" element={<RequireAdmin><AdminDashboardPage /></RequireAdmin>} />
          <Route path="admin/users" element={<RequireAdmin><AdminUsersPage /></RequireAdmin>} />
          <Route path="*" element={<EmptyState icon="dashboard" title="Page not found"
            description="This page does not exist. Return to the dashboard to continue."
            actionLabel="Back to dashboard" actionTo="/dashboard" />} />
        </Route>
      </Routes>
    </AuthProvider>
  )
}
