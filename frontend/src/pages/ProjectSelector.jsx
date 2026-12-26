import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useProject } from '../context/ProjectContext'
import { useAuth } from '../context/AuthContext'
import { projectsAPI } from '../api/client'
import { Briefcase, Plus, Check, X, Settings, LogOut } from 'lucide-react'

const CURRENCY_MODE_OPTIONS = [
  { value: 'DUAL', label: 'Doble Moneda (USD + ARS)', description: 'Registra gastos en ambas monedas con tipo de cambio' },
  { value: 'ARS', label: 'Solo Pesos (ARS)', description: 'Proyecto solo en pesos argentinos' },
  { value: 'USD', label: 'Solo Dolares (USD)', description: 'Proyecto solo en dolares' },
]

const PROJECT_TYPE_OPTIONS = [
  { value: 'generico', label: 'Genérico' },
  { value: 'construccion', label: 'Construcción' },
]

function CreateProjectModal({ isOpen, onClose, onCreated }) {
  const [formData, setFormData] = useState({
    name: '',
    description: '',
    currency_mode: 'DUAL',
    project_type: 'generico',
    square_meters: '',
    contribution_mode: 'both',
  })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')
    setLoading(true)

    try {
      let typeParameters = null
      if (formData.project_type === 'construccion') {
        typeParameters = { contribution_mode: formData.contribution_mode }
        if (formData.square_meters) {
          typeParameters.square_meters = parseFloat(formData.square_meters)
        }
      }

      const payload = {
        name: formData.name,
        description: formData.description,
        currency_mode: formData.currency_mode,
        project_type: formData.project_type,
        type_parameters: typeParameters,
      }

      await projectsAPI.create(payload)
      onCreated()
      onClose()
      setFormData({ name: '', description: '', currency_mode: 'DUAL', project_type: 'generico', square_meters: '', contribution_mode: 'both' })
    } catch (err) {
      setError(err.response?.data?.detail || 'Error al crear proyecto')
    } finally {
      setLoading(false)
    }
  }

  if (!isOpen) return null

  return (
    <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4">
      <div className="bg-white rounded-xl max-w-md w-full p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-xl font-bold">Nuevo Proyecto</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X size={24} />
          </button>
        </div>

        {error && (
          <div className="bg-red-50 border border-red-200 text-red-600 px-4 py-3 rounded-lg text-sm mb-4">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">
              Nombre del Proyecto
            </label>
            <input
              type="text"
              required
              value={formData.name}
              onChange={(e) => setFormData({ ...formData, name: e.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
              placeholder="Ej: Edificio Centro, Casa Playa"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">
              Descripcion (opcional)
            </label>
            <textarea
              value={formData.description}
              onChange={(e) => setFormData({ ...formData, description: e.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
              rows={3}
              placeholder="Descripcion del proyecto"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">
              Moneda del Proyecto
            </label>
            <select
              value={formData.currency_mode}
              onChange={(e) => setFormData({ ...formData, currency_mode: e.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              {CURRENCY_MODE_OPTIONS.map(opt => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
            <p className="mt-1 text-xs text-gray-500">
              {CURRENCY_MODE_OPTIONS.find(o => o.value === formData.currency_mode)?.description}
            </p>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">
              Tipo de Proyecto
            </label>
            <select
              value={formData.project_type}
              onChange={(e) => setFormData({ ...formData, project_type: e.target.value })}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              {PROJECT_TYPE_OPTIONS.map(opt => (
                <option key={opt.value} value={opt.value}>{opt.label}</option>
              ))}
            </select>
          </div>

          {formData.project_type === 'construccion' && (
            <>
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  Metros Cuadrados
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={formData.square_meters}
                  onChange={(e) => setFormData({ ...formData, square_meters: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="Ej: 150.5"
                />
                <p className="mt-1 text-xs text-gray-500">
                  Superficie total de la construcción en m²
                </p>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">
                  Modalidad de Aporte
                </label>
                <select
                  value={formData.contribution_mode}
                  onChange={(e) => setFormData({ ...formData, contribution_mode: e.target.value })}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="both">Ambos (Gastos + Aportes)</option>
                  <option value="current_account">Aporte a la Cta Corriente</option>
                  <option value="direct_payment">Pagos x Gasto</option>
                </select>
                <p className="mt-1 text-xs text-gray-500">
                  {formData.contribution_mode === 'both' && 'Los usuarios pueden pagar gastos directamente y hacer aportes a cuenta corriente'}
                  {formData.contribution_mode === 'current_account' && 'Los gastos se pagan desde el saldo de cuenta corriente. Los usuarios solo hacen aportes.'}
                  {formData.contribution_mode === 'direct_payment' && 'Solo pagos directos por gasto. El sistema de aportes se desactiva.'}
                </p>
              </div>
            </>
          )}

          <div className="flex gap-3 pt-4">
            <button
              type="button"
              onClick={onClose}
              className="flex-1 px-4 py-2 border border-gray-300 rounded-lg text-gray-700 hover:bg-gray-50"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={loading}
              className="flex-1 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50"
            >
              {loading ? 'Creando...' : 'Crear Proyecto'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

function ProjectSelector() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const {
    projects,
    currentProject,
    selectProject,
    closeProjectSelector,
    refreshProjects,
    getPreference,
    setPreference,
  } = useProject()

  const [showCreateModal, setShowCreateModal] = useState(false)
  const [showSettings, setShowSettings] = useState(false)
  const [preference, setLocalPreference] = useState(getPreference())

  const handleSelectProject = (projectId) => {
    selectProject(projectId)
    closeProjectSelector()
    // Reload to refresh data with the new project context
    window.location.reload()
  }

  const handlePreferenceChange = (newPref) => {
    setPreference(newPref)
    setLocalPreference(newPref)
  }

  const handleProjectCreated = async () => {
    await refreshProjects()
  }

  const handleLogout = () => {
    logout()
    navigate('/login', { replace: true })
  }

  return (
    <div className="min-h-screen bg-gray-50 flex items-center justify-center p-4">
      <div className="max-w-2xl w-full">
        <div className="text-center mb-8">
          <div className="mx-auto h-16 w-16 flex items-center justify-center rounded-full bg-blue-100 mb-4">
            <Briefcase className="h-10 w-10 text-blue-600" />
          </div>
          <button className="text-blue-700 mb-3" onClick={() => navigate('/my-agreements')}>Mis acuerdos y cobros</button>
          <h1 className="text-3xl font-bold text-gray-900">Selecciona un Proyecto</h1>
          <p className="mt-2 text-gray-600">
            Elige el proyecto en el que queres trabajar
          </p>
        </div>

        {/* Account and selector actions */}
        <div className="flex flex-col gap-3 mb-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0 text-sm">
            <p className="font-medium text-gray-900 truncate">{user?.full_name}</p>
            <p className="text-gray-500 truncate">{user?.email}</p>
          </div>
          <div className="flex items-center gap-1 self-end sm:self-auto">
            <button
              type="button"
              onClick={() => setShowSettings(!showSettings)}
              aria-expanded={showSettings}
              className="flex items-center gap-2 px-3 py-2 text-sm text-gray-600 hover:bg-gray-100 rounded-lg"
            >
              <Settings size={18} />
              Preferencias
            </button>
            <button
              type="button"
              onClick={handleLogout}
              className="flex items-center gap-2 px-3 py-2 text-sm text-red-600 hover:bg-red-50 rounded-lg"
            >
              <LogOut size={18} />
              Cerrar sesión
            </button>
          </div>
        </div>

        {/* Settings Panel */}
        {showSettings && (
          <div className="bg-white rounded-xl shadow-sm p-4 mb-6">
            <h3 className="font-medium text-gray-900 mb-3">Al iniciar sesion:</h3>
            <div className="space-y-2">
              <label className="flex items-center gap-3 cursor-pointer">
                <input
                  type="radio"
                  name="preference"
                  checked={preference === 'last'}
                  onChange={() => handlePreferenceChange('last')}
                  className="text-blue-600 focus:ring-blue-500"
                />
                <div>
                  <span className="font-medium">Abrir ultimo proyecto</span>
                  <p className="text-sm text-gray-500">Ir directamente al ultimo proyecto usado</p>
                </div>
              </label>
              <label className="flex items-center gap-3 cursor-pointer">
                <input
                  type="radio"
                  name="preference"
                  checked={preference === 'selector'}
                  onChange={() => handlePreferenceChange('selector')}
                  className="text-blue-600 focus:ring-blue-500"
                />
                <div>
                  <span className="font-medium">Mostrar selector</span>
                  <p className="text-sm text-gray-500">Siempre mostrar esta pantalla para elegir</p>
                </div>
              </label>
            </div>
          </div>
        )}

        {/* Projects Grid */}
        {projects.length === 0 ? (
          <div className="bg-white rounded-xl shadow-sm p-12 text-center">
            <Briefcase className="mx-auto h-12 w-12 text-gray-400" />
            <h3 className="mt-4 text-lg font-medium text-gray-900">Sin proyectos</h3>
            <p className="mt-2 text-gray-500">Crea tu primer proyecto para comenzar</p>
            <button
              onClick={() => setShowCreateModal(true)}
              className="mt-6 inline-flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700"
            >
              <Plus size={20} />
              Crear Proyecto
            </button>
          </div>
        ) : (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-6">
              {projects.map((project) => (
                <button
                  key={project.id}
                  onClick={() => handleSelectProject(project.id)}
                  className={`text-left bg-white rounded-xl shadow-sm p-6 border-2 transition-all hover:shadow-md ${
                    currentProject?.id === project.id
                      ? 'border-blue-500 ring-2 ring-blue-200'
                      : 'border-transparent hover:border-blue-200'
                  }`}
                >
                  <div className="flex items-start justify-between">
                    <div className="flex items-center gap-3">
                      <div className="p-2 bg-blue-100 rounded-lg">
                        <Briefcase className="text-blue-600" size={24} />
                      </div>
                      <div>
                        <h3 className="font-semibold text-gray-900">{project.name}</h3>
                        {project.description && (
                          <p className="text-sm text-gray-500 mt-1">{project.description}</p>
                        )}
                      </div>
                    </div>
                    {currentProject?.id === project.id && (
                      <div className="flex-shrink-0 p-1 bg-blue-500 rounded-full">
                        <Check size={16} className="text-white" />
                      </div>
                    )}
                  </div>
                </button>
              ))}
            </div>

            <div className="text-center">
              <button
                onClick={() => setShowCreateModal(true)}
                className="inline-flex items-center gap-2 px-4 py-2 text-blue-600 hover:bg-blue-50 rounded-lg"
              >
                <Plus size={20} />
                Crear nuevo proyecto
              </button>
            </div>
          </>
        )}

        {/* Close button if we have projects */}
        {projects.length > 0 && currentProject && (
          <div className="mt-8 text-center">
            <button
              onClick={() => {
                closeProjectSelector()
                window.location.reload()
              }}
              className="text-sm text-gray-500 hover:text-gray-700"
            >
              Continuar con {currentProject.name}
            </button>
          </div>
        )}

        <CreateProjectModal
          isOpen={showCreateModal}
          onClose={() => setShowCreateModal(false)}
          onCreated={handleProjectCreated}
        />
      </div>
    </div>
  )
}

export default ProjectSelector
