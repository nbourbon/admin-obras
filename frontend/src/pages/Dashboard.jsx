import { MyTransfers } from './Agreements'
import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import { dashboardAPI, avanceObraAPI } from '../api/client'
import { useAuth } from '../context/AuthContext'
import { useProject } from '../context/ProjectContext'
import { AlertCircle, ArrowRight, Download, Calendar } from 'lucide-react'
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  PieChart,
  Pie,
  Cell,
} from 'recharts'

function formatCurrency(amount, currency = 'USD') {
  return new Intl.NumberFormat('es-AR', {
    style: 'currency',
    currency: currency,
    minimumFractionDigits: 2,
  }).format(amount)
}


function Dashboard() {
  const { user } = useAuth()
  const { currentProject, currencyMode, loading: projectLoading } = useProject()
  const isIndividual = currentProject?.is_individual
  const [summary, setSummary] = useState(null)
  const [myStatus, setMyStatus] = useState(null)
  const [evolution, setEvolution] = useState(null)
  const [exchangeRate, setExchangeRate] = useState(null)
  const [byCategory, setByCategory] = useState([])
  const [byRubro, setByRubro] = useState([])
  const [balances, setBalances] = useState([])
  const [avanceData, setAvanceData] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [downloadingExcel, setDownloadingExcel] = useState(false)
  const [dateFilter, setDateFilter] = useState('all')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')

  useEffect(() => {
    // Wait until ProjectContext has finished loading and has a project selected
    if (!projectLoading && currentProject) {
      loadDashboardData()
    }
  }, [projectLoading, currentProject?.id, dateFilter, startDate, endDate])

  const getDateParams = () => {
    const params = {}
    const now = new Date()

    if (dateFilter === 'today') {
      const today = now.toISOString().split('T')[0]
      params.start_date = today
      params.end_date = today
    } else if (dateFilter === 'week') {
      const weekAgo = new Date(now.getTime() - 7 * 24 * 60 * 60 * 1000)
      params.start_date = weekAgo.toISOString().split('T')[0]
      params.end_date = now.toISOString().split('T')[0]
    } else if (dateFilter === 'month') {
      const monthAgo = new Date(now.getTime() - 30 * 24 * 60 * 60 * 1000)
      params.start_date = monthAgo.toISOString().split('T')[0]
      params.end_date = now.toISOString().split('T')[0]
    } else if (dateFilter === 'custom' && startDate && endDate) {
      params.start_date = startDate
      params.end_date = endDate
    }

    return params
  }

  const loadDashboardData = async () => {
    try {
      setLoading(true)
      const params = getDateParams()

      const [summaryRes, myStatusRes, evolutionRes, categoryRes, rubroRes, balancesRes, avanceRes] = await Promise.all([
        dashboardAPI.summary(params),
        dashboardAPI.myStatus(),
        dashboardAPI.evolution(params),
        dashboardAPI.expensesByCategory(params),
        dashboardAPI.expensesByRubro(params),
        dashboardAPI.balances().catch(() => ({ data: [] })),
        avanceObraAPI.list().catch(() => ({ data: [] })),
      ])

      setSummary(summaryRes.data)
      setMyStatus(myStatusRes.data)
      setEvolution(evolutionRes.data)
      setByCategory(categoryRes.data)
      setByRubro(rubroRes.data)
      setBalances(balancesRes.data || [])
      setAvanceData(avanceRes.data || [])
      if (summaryRes.data?.current_exchange_rate) {
        setExchangeRate({ rate: summaryRes.data.current_exchange_rate })
      }
    } catch (err) {
      setError('Error al cargar datos del dashboard')
      console.error(err)
    } finally {
      setLoading(false)
    }
  }

  const handleDownloadExcel = async () => {
    try {
      setDownloadingExcel(true)
      const response = await dashboardAPI.exportExcel()

      // Create blob and download
      const url = window.URL.createObjectURL(new Blob([response.data]))
      const link = document.createElement('a')
      link.href = url

      // Extract filename from Content-Disposition header if available
      const contentDisposition = response.headers['content-disposition']
      let filename = `Reporte_${currentProject?.name || 'Proyecto'}_${new Date().toISOString().split('T')[0]}.xlsx`

      if (contentDisposition) {
        const filenameMatch = contentDisposition.match(/filename[^;=\n]*=((['"]).*?\2|[^;\n]*)/)
        if (filenameMatch && filenameMatch[1]) {
          filename = filenameMatch[1].replace(/['"]/g, '')
        }
      }

      link.setAttribute('download', filename)
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(url)
    } catch (err) {
      console.error('Error downloading Excel:', err)
      alert('Error al descargar el reporte')
    } finally {
      setDownloadingExcel(false)
    }
  }

  if (projectLoading || (loading && !error)) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-600"></div>
      </div>
    )
  }

  if (error) {
    return (
      <div className="bg-red-50 border border-red-200 text-red-600 px-4 py-3 rounded-lg">
        {error}
      </div>
    )
  }

  const monthNames = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
  const chartData = evolution?.monthly_data?.map(item => ({
    name: `${monthNames[item.month - 1]} ${item.year}`,
    USD: parseFloat(item.total_usd),
    ARS: parseFloat(item.total_ars) / 1000, // Show in thousands for readability
    amount: currencyMode === 'ARS'
      ? parseFloat(item.total_ars) / 1000
      : parseFloat(item.total_usd),
  })) || []

  return (
    <div className="space-y-6">
      <MyTransfers />
      {/* Header — una sola línea compacta */}
      <div className="flex items-center justify-between gap-2">
        <h1 className="text-2xl font-bold text-gray-900 hidden sm:block">Dashboard</h1>
        <div className="flex items-center gap-2">
          <Calendar size={18} className="text-gray-600 flex-shrink-0" />
          <select
            value={dateFilter}
            onChange={(e) => setDateFilter(e.target.value)}
            className="px-2 py-1.5 border border-gray-300 rounded-lg text-sm focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
          >
            <option value="all">Todo</option>
            <option value="today">Hoy</option>
            <option value="week">Semana</option>
            <option value="month">Mes</option>
            <option value="custom">Personalizado</option>
          </select>
          <button
            onClick={handleDownloadExcel}
            disabled={downloadingExcel}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-green-600 text-white rounded-lg hover:bg-green-700 disabled:opacity-50 transition-colors text-sm"
          >
            <Download size={16} />
            <span className="hidden sm:inline">{downloadingExcel ? 'Descargando...' : 'Excel'}</span>
          </button>
        </div>
      </div>

      {/* Custom Date Range (only when selected) */}
      {dateFilter === 'custom' && (
        <div className="flex flex-wrap gap-3 items-center bg-blue-50 border border-blue-200 rounded-lg p-3">
          <div className="flex items-center gap-2">
            <label className="text-sm font-medium text-gray-700">Desde:</label>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="px-3 py-1.5 border border-gray-300 rounded-lg text-sm focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            />
          </div>
          <div className="flex items-center gap-2">
            <label className="text-sm font-medium text-gray-700">Hasta:</label>
            <input
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
              className="px-3 py-1.5 border border-gray-300 rounded-lg text-sm focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            />
          </div>
        </div>
      )}

      {/* Personal Status Alerts - Gastos pendientes */}
      {!isIndividual && myStatus && myStatus.pending_payments_count > 0 && (
        <div className="bg-yellow-50 border-l-4 border-yellow-400 px-4 py-2 flex flex-wrap items-center gap-3 text-sm">
          <div className="flex items-center gap-2 flex-1 min-w-0">
            <AlertCircle className="text-yellow-600 flex-shrink-0" size={18} />
            <span className="font-medium text-yellow-800">
              Tenés Gastos Pendientes
            </span>
            <span className="text-yellow-700 font-semibold">
              {currencyMode === 'ARS'
                ? formatCurrency(myStatus.pending_ars, 'ARS')
                : currencyMode === 'USD'
                ? formatCurrency(myStatus.pending_usd)
                : `${formatCurrency(myStatus.pending_usd)}`
              }
            </span>
          </div>
          <Link
            to="/expenses"
            className="flex items-center gap-1 text-yellow-700 hover:text-yellow-800 font-medium whitespace-nowrap"
          >
            Ver Gastos <ArrowRight size={14} />
          </Link>
        </div>
      )}
      {/* Aportes pendientes */}
      {!isIndividual && myStatus?.has_pending_contribution && (
        <div className="bg-orange-50 border-l-4 border-orange-400 px-4 py-2 flex flex-wrap items-center gap-3 text-sm">
          <div className="flex items-center gap-2 flex-1 min-w-0">
            <AlertCircle className="text-orange-600 flex-shrink-0" size={18} />
            <span className="font-medium text-orange-800">Tenés Aportes Pendientes</span>
          </div>
          <Link
            to="/contributions"
            className="flex items-center gap-1 text-orange-700 hover:text-orange-800 font-medium whitespace-nowrap"
          >
            Ver Aportes <ArrowRight size={14} />
          </Link>
        </div>
      )}

      {/* Summary Stats - compact inline */}
      <div className="bg-white rounded-xl shadow-sm divide-y">
        <div className="flex items-center justify-between px-4 py-3">
          <span className="text-gray-600">Total Gastos ({summary?.expenses_count || 0})</span>
          <span className="text-blue-700 font-bold">
            {currencyMode === 'ARS'
              ? formatCurrency(summary?.total_expenses_ars || 0, 'ARS')
              : formatCurrency(summary?.total_expenses_usd || 0)}
          </span>
        </div>
        {summary?.project_type === 'construccion' && summary?.square_meters > 0 && (
          <>
            {/* Total cost per square meter (renamed from Total x Metro²) */}
            <div className="flex items-center justify-between px-4 py-3 bg-blue-50">
              <span className="text-gray-600">Gasto Total x Metro² ({summary?.square_meters} m²)</span>
              <span className="text-blue-700 font-bold">
                {currencyMode === 'ARS'
                  ? formatCurrency(summary?.cost_per_square_meter_ars || 0, 'ARS')
                  : formatCurrency(summary?.cost_per_square_meter_usd || 0)}
              </span>
            </div>
            
            {/* Construction cost per square meter (excluding land) */}
            {(summary?.construction_cost_per_sqm_usd || summary?.construction_cost_per_sqm_ars) && (
              <div className="flex items-center justify-between px-4 py-3 bg-green-50">
                <span className="text-gray-600">Gasto de Obra x Metro² ({summary?.square_meters} m²)</span>
                <span className="text-green-700 font-bold">
                  {currencyMode === 'ARS'
                    ? formatCurrency(summary?.construction_cost_per_sqm_ars || 0, 'ARS')
                    : formatCurrency(summary?.construction_cost_per_sqm_usd || 0)}
                </span>
              </div>
            )}
          </>
        )}
        {/* For current_account: show Caja General instead of Pendiente */}
        {summary?.contribution_mode === 'current_account' ? (
          <div className="flex items-center justify-between px-4 py-3">
            <span className="text-gray-600">Caja General</span>
            <div className="text-right">
              <span className={`block font-bold ${(summary?.total_balance_ars || 0) >= 0 ? 'text-green-700' : 'text-red-700'}`}>
                {currencyMode === 'ARS'
                  ? formatCurrency(summary?.total_balance_ars || 0, 'ARS')
                  : formatCurrency(summary?.total_balance_usd || 0)}
              </span>
              {/* Show secondary currency for DUAL mode */}
              {currencyMode === 'DUAL' && (
                <span className="text-xs text-gray-500">
                  {formatCurrency(summary?.total_balance_ars || 0, 'ARS')}
                </span>
              )}
            </div>
          </div>
        ) : (
          <>
            <div className="flex items-center justify-between px-4 py-3">
              <span className="text-gray-600">Pendiente</span>
              <span className="text-yellow-700 font-bold">
                {currencyMode === 'ARS'
                  ? formatCurrency(summary?.total_pending_ars || 0, 'ARS')
                  : formatCurrency(summary?.total_pending_usd || 0)}
              </span>
            </div>
            {/* Hide Saldo Cta Corriente for direct_payment mode */}
            {summary?.contribution_mode !== 'direct_payment' && (
              <div className="flex items-center justify-between px-4 py-3">
                <span className="text-gray-600">Saldo Cta Corriente</span>
                <div className="text-right">
                  <span className="block text-green-700 font-bold">
                    {currencyMode === 'ARS'
                      ? formatCurrency(summary?.total_balance_ars || 0, 'ARS')
                      : formatCurrency(summary?.total_balance_usd || 0)}
                  </span>
                  {/* Show secondary currency for DUAL mode */}
                  {currencyMode === 'DUAL' && (
                    <span className="text-xs text-gray-500">
                      {formatCurrency(summary?.total_balance_ars || 0, 'ARS')}
                    </span>
                  )}
                </div>
              </div>
            )}
          </>
        )}
        <div className="flex items-center justify-between px-4 py-3">
          <span className="text-gray-600">Participantes</span>
          <span className="text-blue-700 font-bold">{summary?.participants_count || 0}</span>
        </div>
        {currencyMode === 'DUAL' && exchangeRate && (
          <div className="flex items-center justify-end px-4 py-2">
            <span className="text-xs text-gray-400">Dólar Blue: <span className="font-semibold text-green-600">${exchangeRate.rate}</span></span>
          </div>
        )}
      </div>

      {/* My Personal Status - compact (hidden for individual projects) */}
      {myStatus && !isIndividual && (
        <div className="bg-white rounded-xl shadow-sm">
          <div className="px-4 py-3 border-b bg-gray-50 rounded-t-xl">
            <h2 className="font-semibold text-gray-900">Mi Estado <span className="text-blue-600">({myStatus.participation_percentage}%)</span></h2>
          </div>
          <div className="divide-y">
            {summary?.contribution_mode === 'current_account' ? (
              <>
                {/* Current account: saldo is the source of truth */}
                <div className="flex items-center justify-between px-4 py-3">
                  <span className="text-gray-600">Mi Saldo</span>
                  <div className="text-right">
                    <span className={`block font-bold ${
                      (myStatus.balance_aportes_ars || 0) >= 0 ? 'text-green-600' : 'text-red-600'
                    }`}>
                      {currencyMode === 'ARS'
                        ? formatCurrency(myStatus.balance_aportes_ars || 0, 'ARS')
                        : formatCurrency(myStatus.balance_aportes_usd || 0)}
                    </span>
                    {/* Show secondary currency for DUAL mode */}
                    {currencyMode === 'DUAL' && (
                      <span className="text-xs text-gray-500">
                        {formatCurrency(myStatus.balance_aportes_ars || 0, 'ARS')}
                      </span>
                    )}
                  </div>
                </div>
                <div className="flex items-center justify-between px-4 py-3">
                  <span className="text-gray-600">Total Gastado (mi %)</span>
                  <span className="font-bold text-gray-900">
                    {currencyMode === 'ARS'
                      ? formatCurrency(myStatus.total_due_ars, 'ARS')
                      : formatCurrency(myStatus.total_due_usd)}
                  </span>
                </div>
              </>
            ) : (
              <>
                <div className="flex items-center justify-between px-4 py-3">
                  <span className="text-gray-600">Gastado</span>
                  <span className="font-bold text-gray-900">
                    {currencyMode === 'ARS'
                      ? formatCurrency(myStatus.total_due_ars, 'ARS')
                      : formatCurrency(myStatus.total_due_usd)}
                  </span>
                </div>
                <div className="flex items-center justify-between px-4 py-3">
                  <span className="text-gray-600">Pendiente</span>
                  <span className="font-bold text-yellow-600">
                    {currencyMode === 'ARS'
                      ? formatCurrency(myStatus.pending_ars, 'ARS')
                      : formatCurrency(myStatus.pending_usd)}
                  </span>
                </div>
                {/* Hide Saldo Aportes for direct_payment mode */}
                {summary?.contribution_mode !== 'direct_payment' && (
                  <div className="flex items-center justify-between px-4 py-3">
                    <div className="flex items-center gap-2">
                      <span className="text-gray-600">Saldo Aportes</span>
                      {myStatus.has_pending_contribution && (
                        <span className="px-2 py-0.5 bg-yellow-100 text-yellow-700 text-xs font-medium rounded-full">
                          Pendiente
                        </span>
                      )}
                    </div>
                    <span className="font-bold text-green-600">
                      {currencyMode === 'ARS'
                        ? formatCurrency(myStatus.balance_aportes_ars || 0, 'ARS')
                        : formatCurrency(myStatus.balance_aportes_usd || 0)}
                    </span>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}

      {/* Evolution Chart */}
      {chartData.length > 0 && (
        <div className="bg-white rounded-xl shadow-sm p-6">
          <h2 className="text-lg font-semibold mb-4">Evolucion de Gastos</h2>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="name" />
                <YAxis />
                <Tooltip
                  formatter={(value, name) => {
                    if (currencyMode === 'ARS') return `ARS ${(value * 1000).toLocaleString()}`
                    if (currencyMode === 'USD') return formatCurrency(value)
                    return name === 'USD' ? formatCurrency(value) : `ARS ${(value * 1000).toLocaleString()}`
                  }}
                />
                <Line
                  type="monotone"
                  dataKey={currencyMode === 'ARS' ? 'amount' : 'USD'}
                  stroke="#2563eb"
                  strokeWidth={2}
                  dot={{ fill: '#2563eb' }}
                  name={currencyMode === 'ARS' ? 'ARS (miles)' : 'USD'}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-4 text-center text-sm text-gray-500">
            Total acumulado: {currencyMode === 'ARS'
              ? formatCurrency(evolution?.cumulative_ars || 0, 'ARS')
              : currencyMode === 'USD'
              ? formatCurrency(evolution?.cumulative_usd || 0)
              : `${formatCurrency(evolution?.cumulative_usd || 0)} / ${formatCurrency(evolution?.cumulative_ars || 0, 'ARS')}`
            }
          </div>
        </div>
      )}

      {/* Expenses by Category - Pie Chart */}
      {byCategory.length > 0 && (
        <PieChartCard
          title="Distribución de Gastos por Categoría"
          data={byCategory.map(cat => ({
            name: cat.category_name,
            value: parseFloat(currencyMode === 'ARS' ? cat.total_ars : cat.total_usd),
          }))}
          currencyMode={currencyMode}
        />
      )}


      {/* Expenses by Rubro - Pie Chart */}
      {byRubro.length > 0 && (
        <PieChartCard
          title="Distribución de Gastos por Rubro"
          data={byRubro.map(r => ({
            name: r.rubro_name,
            value: parseFloat(currencyMode === 'ARS' ? r.total_ars : r.total_usd),
          }))}
          currencyMode={currencyMode}
        />
      )}

      {/* Avance de Obra (solo proyectos tipo construccion) */}
      {summary?.project_type === 'construccion' && avanceData.length > 0 && (
        <AvanceObraWidget avanceData={avanceData} />
      )}

    </div>
  )
}

const PIE_COLORS = ['#3b82f6', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#94a3b8']

function PieChartCard({ title, data, currencyMode }) {
  // Sort descending, take top 5, group rest as "Otros"
  const sorted = [...data].sort((a, b) => b.value - a.value)
  const top = sorted.slice(0, 5)
  const rest = sorted.slice(5)
  const chartData = rest.length > 0
    ? [...top, { name: 'Otros', value: rest.reduce((s, d) => s + d.value, 0) }]
    : top
  const total = chartData.reduce((s, d) => s + d.value, 0)

  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-4">
      <h3 className="text-lg font-semibold text-gray-900 mb-3">{title}</h3>
      <div className="w-full h-48">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie
              data={chartData}
              cx="50%"
              cy="50%"
              outerRadius={80}
              dataKey="value"
            >
              {chartData.map((entry, index) => (
                <Cell key={`cell-${index}`} fill={PIE_COLORS[index % PIE_COLORS.length]} />
              ))}
            </Pie>
            <Tooltip
              formatter={(value) => formatCurrency(value, currencyMode === 'ARS' ? 'ARS' : 'USD')}
              contentStyle={{ backgroundColor: 'white', border: '1px solid #e5e7eb', borderRadius: '8px' }}
            />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <div className="flex flex-wrap justify-center gap-x-4 gap-y-1.5 mt-3">
        {chartData.map((entry, index) => {
          const percent = total > 0 ? ((entry.value / total) * 100).toFixed(1) : 0
          return (
            <div key={index} className="flex items-center gap-1.5 text-xs text-gray-700">
              <div className="w-2.5 h-2.5 rounded-sm flex-shrink-0" style={{ backgroundColor: PIE_COLORS[index % PIE_COLORS.length] }} />
              <span>{entry.name} ({percent}%)</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

function ProgressBar({ percentage }) {
  const pct = parseFloat(percentage)
  const color = pct >= 80 ? 'bg-green-500' : pct >= 40 ? 'bg-yellow-400' : 'bg-orange-400'
  return (
    <div className="flex items-center gap-2 flex-1">
      <div className="flex-1 bg-gray-200 rounded-full h-3 overflow-hidden">
        <div
          className={`h-full rounded-full transition-all ${color}`}
          style={{ width: `${Math.min(pct, 100)}%` }}
        />
      </div>
      <span className="text-sm font-semibold text-gray-700 w-12 text-right">{pct.toFixed(0)}%</span>
    </div>
  )
}

function AvanceObraWidget({ avanceData }) {
  // Group by rubro
  const byRubro = {}
  for (const entry of avanceData) {
    const rid = entry.rubro.id
    if (!byRubro[rid]) byRubro[rid] = { rubro: entry.rubro, rubroEntry: null, categories: [] }
    if (entry.category === null) {
      byRubro[rid].rubroEntry = entry
    } else {
      byRubro[rid].categories.push(entry)
    }
  }

  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-200 overflow-hidden">
      <div className="px-4 py-3 bg-gray-50 border-b">
        <h2 className="font-semibold text-gray-900">Avance de Obra</h2>
      </div>
      <div className="divide-y divide-gray-100">
        {Object.values(byRubro).map(({ rubro, rubroEntry, categories }) => (
          <div key={rubro.id}>
            {/* Rubro header row */}
            <div className="px-4 py-2 bg-gray-50">
              <div className="flex items-center gap-3">
                <span className="font-semibold text-gray-800 text-sm uppercase tracking-wide w-32 shrink-0">{rubro.name}</span>
                {rubroEntry && <ProgressBar percentage={rubroEntry.percentage} />}
                {!rubroEntry && <div className="flex-1" />}
              </div>
            </div>
            {/* Category rows */}
            {categories.map(entry => (
              <div key={entry.id} className="flex items-center gap-3 px-4 py-2 pl-10">
                <span className="text-sm text-gray-600 w-28 shrink-0">{entry.category.name}</span>
                <ProgressBar percentage={entry.percentage} />
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  )
}

export default Dashboard
