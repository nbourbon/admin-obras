import { useEffect } from 'react'
import { Routes, Route, Navigate, useLocation } from 'react-router-dom'
import { useAuth } from './context/AuthContext'
import { useProject } from './context/ProjectContext'
import Layout from './components/Layout'
import Login from './pages/Login'
import AccountAccess from './pages/AccountAccess'
import Agreements from './pages/Agreements'
import Dashboard from './pages/Dashboard'
import Expenses from './pages/Expenses'
import ExpenseDetail from './pages/ExpenseDetail'
import Contributions from './pages/Contributions'
import ContributionDetail from './pages/ContributionDetail'
import PendingApprovals from './pages/PendingApprovals'
import Providers from './pages/Providers'
import Categories from './pages/Categories'
import Rubros from './pages/Rubros'
import Projects from './pages/Projects'
import ProjectMembers from './pages/ProjectMembers'
import ProjectSelector from './pages/ProjectSelector'
import Notes from './pages/Notes'
import NoteDetail from './pages/NoteDetail'
import AvanceObra from './pages/AvanceObra'

function ProtectedRoute({ children }) {
  const { user, loading } = useAuth()
  const location = useLocation()
  const { projects, currentProject, selectProject, closeProjectSelector, showProjectSelector, loading: projectsLoading } = useProject()
  const requestedProject = location.pathname.startsWith('/notes/') && new URLSearchParams(location.search).get('obra')
  const linkedProject = projects.find(project => String(project.id) === requestedProject)
  const switching = linkedProject && currentProject?.id !== linkedProject.id
  useEffect(() => {
    if (switching) selectProject(linkedProject.id)
    if (linkedProject && showProjectSelector) closeProjectSelector()
  }, [switching, linkedProject, selectProject, showProjectSelector, closeProjectSelector])

  if (loading || projectsLoading || switching) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-600"></div>
      </div>
    )
  }

  if (!user) {
    return <Navigate to="/login" state={{ returnTo: location.pathname + location.search + location.hash }} replace />
  }

  if (showProjectSelector && !linkedProject && location.pathname !== '/my-agreements') {
    return <ProjectSelector />
  }

  return children
}

function AdminRoute({ children }) {
  const { isProjectAdmin } = useProject()

  if (!isProjectAdmin) {
    return <Navigate to="/dashboard" replace />
  }

  return children
}

function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<AccountAccess key="register" mode="register" />} />
      <Route path="/forgot-password" element={<AccountAccess key="forgot" mode="forgot" />} />
      <Route path="/resend-verification" element={<AccountAccess key="verify" mode="verify" />} />
      <Route path="/account-action" element={<AccountAccess key="action" mode="action" />} />

      <Route path="/my-agreements" element={<ProtectedRoute><Agreements personal /></ProtectedRoute>} />
      <Route path="/" element={
        <ProtectedRoute>
          <Layout />
        </ProtectedRoute>
      }>
        <Route index element={<Navigate to="/dashboard" replace />} />
        <Route path="agreements" element={<Agreements />} />
        <Route path="dashboard" element={<Dashboard />} />
        <Route path="expenses" element={<Expenses />} />
        <Route path="expenses/:id" element={<ExpenseDetail />} />
        <Route path="contributions" element={<Contributions />} />
        <Route path="contributions/:id" element={<ContributionDetail />} />
        <Route path="notes" element={<Notes />} />
        <Route path="notes/:id" element={<NoteDetail />} />
        <Route path="projects" element={<Projects />} />

        {/* Admin routes (project admin only) */}
        <Route path="pending-approvals" element={<AdminRoute><PendingApprovals /></AdminRoute>} />
        <Route path="users" element={<Navigate to="/project-members" replace />} />
        <Route path="project-members" element={<AdminRoute><ProjectMembers /></AdminRoute>} />
        <Route path="providers" element={<AdminRoute><Providers /></AdminRoute>} />
        <Route path="categories" element={<AdminRoute><Categories /></AdminRoute>} />
        <Route path="rubros" element={<AdminRoute><Rubros /></AdminRoute>} />
        <Route path="avance-obra" element={<AdminRoute><AvanceObra /></AdminRoute>} />
      </Route>
    </Routes>
  )
}

export default App
