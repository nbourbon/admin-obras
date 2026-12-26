import { useState, useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import { useProject } from '../context/ProjectContext'
import client, { projectsAPI } from '../api/client'
import './agreements.css'

const localDay = () =>
  new Date().toLocaleDateString('sv-SE', {
    timeZone: 'America/Argentina/Buenos_Aires',
  })
const fmt = (value, currency = 'USD') =>
  currency +
  ' ' +
  (value / 100).toLocaleString('es-AR', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
const day = (v) => (v ? v.split('-').reverse().join('/') : 'Pendiente')
const key = () => crypto.randomUUID()
const due = () => ({ kind: 'date', due: null, amount: null })
const buyer = () => ({
  uid: null,
  name: '',
  email: null,
  early: false,
  discounted: true,
  points: 0,
  manual_price: null,
  fixed_capital: null,
  plan: [{ ...due(), kind: 'signature' }],
})
const access = {
  until_paid: 'Exsocio hasta cobrar el saldo',
  limited: 'Exsocio con historial propio',
  remove: 'Quitar acceso al salir',
}
const status = {
  active: 'Vigente',
  scheduled: 'Programado',
  draft: 'Borrador',
  cancelled: 'Cancelado',
  reversed: 'Revertido',
  paid: 'Confirmado',
  pending: 'En revisión',
  rejected: 'Rechazado',
}
const total = (rows, k) => rows.reduce((n, r) => n + r[k], 0)
const errorText = (e) => {
  const d = e.response?.data?.detail
  return Array.isArray(d)
    ? d.map((x) => x.loc.slice(1).join(' · ') + ' ' + x.msg).join(' / ')
    : d || e.message
}
const readFile = async (f) => {
  if (!f?.size) return null
  if (f.size > 3000000) throw Error('El archivo supera 3 MB')
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result.split(',')[1])
    reader.onerror = () => reject(Error('No se pudo leer el archivo'))
    reader.readAsDataURL(f)
  })
}
function Amount({ label, v, set, optional = false }) {
  return (
    <label>
      {label}
      <input
        type="number"
        min=".01"
        step=".01"
        required={!optional}
        placeholder={optional ? 'Automático' : '0,00'}
        value={v ? v / 100 : ''}
        onChange={(e) =>
          set(e.target.value ? Math.round(Number(e.target.value) * 100) : null)
        }
      />
    </label>
  )
}
function Access({ value, set }) {
  return (
    <label>
      Acceso al vender todo
      <select value={value} onChange={(e) => set(e.target.value)}>
        {Object.entries(access).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
    </label>
  )
}
function Plan({ plan, set }) {
  const edit = (i, patch) =>
    set(plan.map((d, j) => (j === i ? { ...d, ...patch } : d)))
  return (
    <div className="space-y-2">
      <p className="text-sm">
        Dejá todos los importes vacíos para dividir en cuotas iguales.
      </p>
      {plan.map((r, i) => (
        <div key={i} className="fields">
          <label>
            Cuota {i + 1}
            <select
              value={r.kind}
              onChange={(e) => edit(i, { kind: e.target.value, due: null })}
            >
              <option value="signature">A la firma</option>
              <option value="date">Fecha fija</option>
              <option value="open">Sin plazo</option>
            </select>
          </label>
          {r.kind === 'date' && (
            <label>
              Vencimiento
              <input
                type="date"
                required
                value={r.due || ''}
                onChange={(e) => edit(i, { due: e.target.value })}
              />
            </label>
          )}
          <Amount
            label="Importe"
            v={r.amount}
            set={(amount) => edit(i, { amount })}
            optional
          />
          {plan.length > 1 && (
            <button
              type="button"
              onClick={() => set(plan.filter((_, j) => j !== i))}
            >
              Quitar cuota
            </button>
          )}
        </div>
      ))}
      <button type="button" onClick={() => set([...plan, due()])}>
        + Cuota
      </button>
    </div>
  )
}
export function Editor({ project, draft, run, close }) {
  const [problem, report] = useState(null)
  const [working, setWorking] = useState(false)
  const feedback = useRef(null)
  const [members, setMembers] = useState([])
  const [terms, set] = useState(
    draft?.terms || {
      agreed: localDay(),
      effective: localDay(),
      signed: null,
      reason: '',
      currency: 'USD',
      points: 0,
      capital: 0,
      price: 0,
      seller: 0,
      access: 'until_paid',
      buyers: [buyer()],
    },
  )
  const [request] = useState(key)
  const [preview, show] = useState(null)
  useEffect(() => {
    if (problem || preview) {
      feedback.current?.focus({ preventScroll: true })
      feedback.current?.scrollIntoView({ block: 'start' })
    }
  }, [problem, preview])
  useEffect(() => {
    run(async () => setMembers((await projectsAPI.members(project)).data))
  }, [project])
  const edit = (patch) => {
    set({ ...terms, ...patch })
    show(null)
    report(null)
  }
  const update = (i, patch) =>
    edit({
      buyers: terms.buyers.map((b, j) => (i === j ? { ...b, ...patch } : b)),
    })
  const choices = members.map((m) => (
    <option key={m.user_id} value={m.user_id}>
      {m.user_name} · {Number(m.participation_percentage)}%
    </option>
  ))
  const path = '/projects/' + project + '/agreements'
  const submit = (e) => {
    e.preventDefault()
    if (working) return
    const field = e.currentTarget.querySelector('input:invalid, select:invalid')
    if (field) {
      const buyer = field.closest('[data-buyer]')?.dataset.buyer
      const label =
        field.labels?.[0]?.firstChild?.textContent?.trim() ||
        'Campo obligatorio'
      report({
        field,
        text:
          (buyer ? 'Comprador ' + buyer + ' · ' : '') +
          label +
          ' — ' +
          field.validationMessage,
      })
      return
    }
    const assigned = total(terms.buyers, 'points')
    if (assigned !== terms.points) {
      report({
        text:
          'Los compradores suman ' +
          assigned / 100 +
          '%. Deben sumar ' +
          terms.points / 100 +
          '%.',
      })
      return
    }
    report(null)
    setWorking(true)
    run(async () => {
      try {
        if (!preview) {
          const { data } = await client.post(path + '/preview', terms)
          if (!Array.isArray(data?.buyers))
            throw Error('No se recibió el reparto. Volvé a intentar.')
          show({ ...data, seller: terms.seller })
          return
        }
        await client.post(path, {
          request_key: request,
          terms,
          draft_id: draft?.id,
          version: draft?.version,
        })
        close()
      } catch (e) {
        report({
          text: e.response
            ? errorText(e)
            : 'No pudimos completar la solicitud. Revisá la conexión y volvé a intentar.',
        })
        return false
      } finally {
        setWorking(false)
      }
    }, Boolean(preview))
  }
  return (
    <form noValidate onSubmit={submit} className="sheet space-y-4">
      <h2>{draft?.id ? 'Editar borrador' : 'Nueva cesión'}</h2>
      <div className="fields">
        <label>
          Vendedor
          <select
            required
            value={terms.seller || ''}
            onChange={(e) => edit({ seller: +e.target.value })}
          >
            <option value="">Elegí un socio</option>
            {choices}
          </select>
        </label>
        <Amount
          label="Participación cedida (%)"
          v={terms.points}
          set={(points) => edit({ points })}
        />
        <label>
          Moneda
          <select
            value={terms.currency}
            onChange={(e) => edit({ currency: e.target.value })}
          >
            <option>USD</option>
            <option>ARS</option>
          </select>
        </label>
        <Amount
          label="Capital cedido"
          v={terms.capital}
          set={(capital) => edit({ capital })}
        />
        <Amount
          label="Precio acordado"
          v={terms.price}
          set={(price) => edit({ price })}
        />
      </div>
      <div className="fields">
        {[
          ['agreed', 'Acuerdo'],
          ['signed', 'Firma (opcional)'],
          ['effective', 'Vigencia operativa'],
        ].map(([k, l]) => (
          <label key={k}>
            {l}
            <input
              type="date"
              required={k !== 'signed'}
              max={k !== 'effective' ? localDay() : undefined}
              value={terms[k] || ''}
              onChange={(e) => edit({ [k]: e.target.value || null })}
            />
          </label>
        ))}
        <Access value={terms.access} set={(access) => edit({ access })} />
      </div>
      {(!terms.signed || terms.effective < terms.signed) && (
        <p className="text-amber-800">
          La vigencia puede comenzar antes de la firma. Dejá constancia del
          motivo.
        </p>
      )}
      <label>
        Motivo y condiciones
        <input
          required
          minLength={3}
          value={terms.reason}
          onChange={(e) => edit({ reason: e.target.value })}
        />
      </label>
      <h2>
        Compradores · {total(terms.buyers, 'points') / 100}% de{' '}
        {terms.points / 100}%
      </h2>
      {terms.buyers.map((b, i) => (
        <section
          key={i}
          data-buyer={i + 1}
          className="bg-slate-50 rounded-lg p-4 space-y-3"
        >
          <div className="fields">
            <label>
              Comprador {i + 1}
              <select
                value={b.uid || ''}
                onChange={(e) =>
                  update(i, {
                    uid: +e.target.value || null,
                    email: null,
                    name: '',
                  })
                }
              >
                <option value="">Nueva incorporación</option>
                {choices}
              </select>
            </label>
            {!b.uid && (
              <>
                <label>
                  Nombre
                  <input
                    required
                    value={b.name}
                    onChange={(e) => update(i, { name: e.target.value })}
                  />
                </label>
                <label>
                  Email
                  <input
                    required
                    type="email"
                    value={b.email || ''}
                    onChange={(e) => update(i, { email: e.target.value })}
                  />
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={b.early}
                    onChange={(e) => update(i, { early: e.target.checked })}
                  />{' '}
                  Ver acuerdo antes de la vigencia
                </label>
              </>
            )}
            <Amount
              label="Adquiere (%)"
              v={b.points}
              set={(points) => update(i, { points })}
            />
            <Amount
              label="Capital fijo (opcional)"
              v={b.fixed_capital}
              set={(fixed_capital) => update(i, { fixed_capital })}
              optional
            />
            <Amount
              label="Precio manual (todos o ninguno)"
              v={b.manual_price}
              set={(manual_price) => update(i, { manual_price })}
              optional
            />
            <label>
              <input
                type="checkbox"
                checked={b.discounted}
                onChange={(e) => update(i, { discounted: e.target.checked })}
              />{' '}
              Participa del descuento o prima
            </label>
          </div>
          <Plan plan={b.plan} set={(plan) => update(i, { plan })} />
          {terms.buyers.length > 1 && (
            <button
              type="button"
              onClick={() =>
                edit({ buyers: terms.buyers.filter((_, j) => i !== j) })
              }
            >
              Quitar comprador
            </button>
          )}
        </section>
      ))}
      <button
        type="button"
        onClick={() => edit({ buyers: [...terms.buyers, buyer()] })}
      >
        + Comprador
      </button>
      {terms.buyers.some((b) => b.manual_price) && (
        <p>
          Diferencia a distribuir ·{' '}
          {fmt(
            terms.price - total(terms.buyers, 'manual_price'),
            terms.currency,
          )}
        </p>
      )}
      {(problem || preview) && (
        <div ref={feedback} tabIndex={-1} className="scroll-mt-24 outline-none">
          {problem ? (
            <div
              role="alert"
              className="rounded-lg bg-red-50 text-red-900 p-4 space-y-2"
            >
              <p className="font-semibold">
                {preview
                  ? 'No se guardó el borrador'
                  : 'No se pudo simular el reparto'}
              </p>
              <p>{problem.text}</p>
              {problem.field && (
                <button
                  type="button"
                  onClick={() => {
                    problem.field.scrollIntoView({ block: 'center' })
                    problem.field.focus()
                  }}
                >
                  Ir al campo
                </button>
              )}
            </div>
          ) : (
            <>
              <p
                role="status"
                className="rounded-lg bg-teal-50 text-teal-900 p-3 mb-3"
              >
                Simulación lista. Revisá el reparto antes de guardar el
                borrador.
              </p>
              <Summary a={preview} />
            </>
          )}
        </div>
      )}
      <div className="flex flex-wrap gap-3">
        <button
          type="submit"
          disabled={working}
          className="primary"
          aria-live="polite"
        >
          {working
            ? preview
              ? 'Guardando…'
              : 'Simulando…'
            : preview
              ? 'Guardar borrador'
              : 'Simular reparto'}
        </button>
        <button type="button" onClick={close}>
          Cerrar
        </button>
      </div>
    </form>
  )
}
function Summary({ a }) {
  const money = (n) => fmt(n, a.currency)
  return (
    <div className="overflow-x-auto">
      <h3>
        Venta de {a.seller_name} · {a.points / 100}% por {money(a.price)}
      </h3>
      <p>{a.reason}</p>
      <p>
        Capital {money(a.capital)} · Diferencia {money(a.capital - a.price)} ·
        Impacto en caja {money(0)}
      </p>
      <table>
        <thead>
          <tr>
            {[
              'Socio',
              'Antes → Después',
              'Capital',
              'Descuento (+) / Prima (−)',
              'Precio',
            ].map((t) => (
              <th key={t}>{t}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>{a.seller_name}</td>
            <td>
              {a.before[a.seller] / 100}% → {a.after[a.seller] / 100}%
            </td>
            <td>−{money(a.capital)}</td>
            <td>—</td>
            <td>—</td>
          </tr>
          {a.buyers.map((b, i) => (
            <tr key={i}>
              <td>{b.name}</td>
              <td>
                {b.old / 100}% → {b.new_points / 100}%
              </td>
              <td>{money(b.capital)}</td>
              <td>{money(b.discount)}</td>
              <td>{money(b.price)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
function FileInput() {
  return (
    <label>
      Comprobante o documento · hasta 3 MB
      <input name="file" type="file" accept=".pdf,.jpg,.jpeg,.png" />
    </label>
  )
}
function Payment({ a, b, act }) {
  const [currency, setCurrency] = useState(a.currency)
  const [id] = useState(key)
  return (
    <details>
      <summary>Registrar pago</summary>
      <form
        className="fields"
        onSubmit={(e) => {
          e.preventDefault()
          const f = new FormData(e.currentTarget)
          act(
            'report',
            {
              uid: b.uid,
              payment: id,
              when: f.get('date'),
              amount: Math.round(+f.get('amount') * 100),
              method: f.get('method'),
              reason: f.get('note'),
              currency,
              rate:
                currency === a.currency
                  ? null
                  : Math.round(+f.get('rate') * 100),
              installment:
                f.get('installment') === '' ? null : +f.get('installment'),
            },
            f.get('file'),
          )
        }}
      >
        <label>
          Fecha
          <input
            name="date"
            required
            type="date"
            defaultValue={localDay()}
            max={localDay()}
          />
        </label>
        <label>
          Imputación
          <select name="installment">
            <option value="">Más antigua primero</option>
            {b.plan.map(
              (r, i) =>
                r.balance > r.pending && (
                  <option key={i} value={i}>
                    Priorizar cuota {i + 1}
                  </option>
                ),
            )}
          </select>
        </label>
        <label>
          Moneda
          <select
            value={currency}
            onChange={(e) => setCurrency(e.target.value)}
          >
            <option>USD</option>
            <option>ARS</option>
          </select>
        </label>
        <label>
          Importe
          <input
            name="amount"
            type="number"
            min=".01"
            step=".01"
            required
            key={currency}
            defaultValue={currency === a.currency ? b.available / 100 : ''}
          />
        </label>
        {currency !== a.currency && (
          <label>
            ARS por USD
            <input type="number" step=".01" min=".01" name="rate" required />
          </label>
        )}
        <label>
          Medio
          <input name="method" required placeholder="Transferencia" />
        </label>
        <label>
          Observaciones
          <input name="note" />
        </label>
        <FileInput />
        <button className="primary">Registrar pago</button>
      </form>
    </details>
  )
}
function Row({ a, b, uid, act, download }) {
  const [plan, setPlan] = useState(() =>
    b.plan.map(({ kind, amount, due }) => ({ kind, amount, due })),
  )
  const money = (n) => fmt(n, a.currency)
  const open = ['active', 'scheduled'].includes(a.status)
  return (
    <section className="border-t pt-4 space-y-3">
      <h3>
        {b.name} · +{b.points / 100}% · {b.old / 100}% → {b.new_points / 100}%
      </h3>
      <p>
        Capital {money(b.capital)} · Precio {money(b.price)} ·{' '}
        {b.discount < 0 ? 'Prima' : 'Descuento'} {money(Math.abs(b.discount))}
      </p>
      <p>
        Confirmado {money(b.paid)} · En revisión {money(b.pending)} ·{' '}
        <strong>Saldo {money(b.balance)}</strong>
      </p>
      <div className="overflow-x-auto">
        <table>
          <thead>
            <tr>
              <th>Cuota</th>
              <th>Vence</th>
              <th>Importe</th>
              <th>Pagado</th>
              <th>Saldo</th>
              <th>Estado</th>
            </tr>
          </thead>
          <tbody>
            {b.plan.map((r, i) => (
              <tr key={i}>
                <td>{i + 1}</td>
                <td>
                  {r.deadline
                    ? day(r.deadline)
                    : r.kind === 'signature'
                      ? 'A la firma'
                      : 'Sin plazo'}
                </td>
                <td>{money(r.amount)}</td>
                <td>{money(r.paid)}</td>
                <td>{money(r.balance)}</td>
                <td className={r.overdue ? 'text-red-700' : 'text-teal-700'}>
                  {!open
                    ? status[a.status]
                    : !r.balance
                      ? 'Pagada'
                      : r.overdue
                        ? 'Vencida'
                        : r.pending
                          ? 'En revisión'
                          : r.paid
                            ? 'Parcial'
                            : 'Pendiente'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {b.payments.map((p) => (
        <div className="bg-slate-50 p-3 rounded-lg" key={p.key}>
          {day(p.when)} · {p.method} · {fmt(p.amount, p.currency)}{' '}
          {p.currency !== a.currency &&
            ' → ' + money(p.credit) + ' (TC ' + p.rate / 100 + ')'}{' '}
          · {status[p.status]} · {p.note} {p.decision}
          <div className="flex flex-wrap gap-2">
            {p.proof && (
              <button onClick={() => download(p.proof)}>Comprobante</button>
            )}
            {open &&
              p.status === 'pending' &&
              uid !== b.uid &&
              (a.admin || uid === a.seller) && (
                <>
                  <button
                    onClick={() =>
                      act('approve', { uid: b.uid, payment: p.key })
                    }
                  >
                    Confirmar recepción
                  </button>
                  <button
                    onClick={() =>
                      act('reject', {
                        uid: b.uid,
                        payment: p.key,
                        reason: '',
                      })
                    }
                  >
                    Rechazar
                  </button>
                </>
              )}
            {open && a.admin && p.status === 'paid' && (
              <button
                onClick={() =>
                  act('reverse_payment', {
                    uid: b.uid,
                    payment: p.key,
                    reason: '',
                  })
                }
              >
                Revertir pago
              </button>
            )}
          </div>
        </div>
      ))}
      {open && b.new && a.admin && (
        <p>
          {a.status === 'scheduled' ? 'Alta programada' : 'Alta vigente'} ·{' '}
          {b.accepted ? 'Invitación aceptada' : 'Invitación pendiente'}
        </p>
      )}
      {open && b.available > 0 && (a.admin || uid === b.uid) && (
        <Payment a={a} b={b} act={act} />
      )}
      {open && a.admin && (
        <>
          <details>
            <summary>Reprogramar cuotas</summary>
            <Plan plan={plan} set={setPlan} />
            <button
              onClick={() =>
                act('reschedule', {
                  uid: b.uid,
                  plan,
                  reason: '',
                })
              }
            >
              Guardar plan
            </button>
          </details>
          {b.new && !b.accepted && (
            <button onClick={() => act('invite', { uid: b.uid })}>
              Reenviar invitación pendiente
            </button>
          )}
        </>
      )}
    </section>
  )
}
function AgreementCard({ a, uid, run, edit }) {
  const [policy, setPolicy] = useState(a.access)
  const [pending, ask] = useState(null)
  const labels = {
    confirm: 'Confirmar la cesión',
    cancel: 'Cancelar el acuerdo',
    reverse: 'Revertir la cesión',
    approve: 'Confirmar recepción',
    reject: 'Rechazar pago',
    reverse_payment: 'Revertir pago',
    invite: 'Reenviar invitación',
    reschedule: 'Reprogramar cuotas',
    access: 'Modificar acceso',
    report: 'Registrar pago',
    sign: 'Registrar la firma',
    document: 'Adjuntar documento firmado',
  }
  function act(action, data = {}, file) {
    ask({ action, data, file })
  }
  const selected = a.buyers?.find((b) => b.uid === pending?.data.uid)
  const payment = selected?.payments.find(
    (p) => p.key === pending?.data.payment,
  )
  const dialog = pending && (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4"
      role="dialog"
      aria-modal="true"
    >
      <form
        className="sheet max-w-md w-full space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          const { action, data, file } = pending
          const reason = new FormData(e.currentTarget).get('reason')
          ask(null)
          submit(action, reason ? { ...data, reason } : data, file)
        }}
      >
        <h2>
          {labels[pending.action]} · #{a.id}
        </h2>
        {pending.action === 'confirm' && (
          <p>
            {a.preview.seller_name} · {a.terms.points / 100}% por{' '}
            {fmt(a.terms.price, a.terms.currency)}. Vigencia{' '}
            {day(a.terms.effective)}. Se enviarán{' '}
            {a.terms.buyers.filter((b) => b.email).length} invitaciones.
          </p>
        )}
        {selected && (
          <p>
            {selected.name} → {a.seller_name}
          </p>
        )}
        {payment && (
          <p>
            {fmt(payment.credit, a.currency)} · {day(payment.when)}
          </p>
        )}
        {pending.action === 'report' && (
          <p>
            {fmt(pending.data.amount, pending.data.currency)} ·{' '}
            {day(pending.data.when)} · {pending.data.method}.{' '}
            {a.admin && uid !== pending.data.uid
              ? 'El pago quedará confirmado.'
              : 'Quedará en revisión.'}
          </p>
        )}
        {pending.action === 'reverse' && (
          <p>
            Se recuperarán los porcentajes anteriores y se conservará el
            historial.
          </p>
        )}
        {[
          'reject',
          'reverse_payment',
          'reverse',
          'reschedule',
          'cancel',
        ].includes(pending.action) && (
          <label>
            Motivo
            <input required name="reason" maxLength={500} />
          </label>
        )}
        <div className="flex gap-3">
          <button type="button" onClick={() => ask(null)}>
            Volver
          </button>
          <button className="primary">Confirmar operación</button>
        </div>
      </form>
    </div>
  )
  function submit(action, data, file) {
    run(
      async () => {
        await client.post('/agreements/' + a.id + '/actions', {
          action,
          ...data,
          proof: await readFile(file),
          version: a.version,
        })
      },
      ['confirm', 'reverse'].includes(action) ? 'membership' : true,
    )
  }
  function download(id) {
    run(async () => {
      const r = await client.get('/agreements/' + a.id + '/files/' + id, {
        responseType: 'blob',
      })
      const url = URL.createObjectURL(r.data)
      const link = document.createElement('a')
      link.href = url
      link.download =
        r.headers['content-disposition']?.split('"')[1] || 'comprobante'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    })
  }
  if (a.status === 'draft')
    return (
      <article className="sheet space-y-3">
        {dialog}
        <h2>
          Borrador #{a.id} · {day(a.terms.effective)}
        </h2>
        <Summary a={{ ...a.preview, seller: a.seller }} />
        <p>
          Acuerdo {day(a.terms.agreed)} · Firma {day(a.terms.signed)} ·{' '}
          {access[a.terms.access]}
        </p>
        {a.preview.buyers.map((b, i) => (
          <p key={i}>
            {b.name} ·{' '}
            {b.plan
              .map(
                (r) =>
                  (r.kind === 'signature'
                    ? 'Firma'
                    : r.kind === 'open'
                      ? 'Sin plazo'
                      : day(r.due)) +
                  ' ' +
                  fmt(r.amount, a.terms.currency),
              )
              .join(' / ')}
          </p>
        ))}
        <div className="flex flex-wrap gap-2">
          <button onClick={() => edit(a)}>Editar</button>
          <button className="primary" onClick={() => act('confirm')}>
            Confirmar cesión
          </button>
          <button onClick={() => act('cancel')}>Descartar</button>
        </div>
      </article>
    )
  const open = ['active', 'scheduled'].includes(a.status)
  return (
    <article className="sheet space-y-4">
      {dialog}
      <div className="flex flex-wrap justify-between gap-2">
        <h2>
          Cesión #{a.id} · {a.seller_name}
        </h2>
        <strong className="text-teal-700">
          {status[a.status]}{' '}
          {open &&
            ' · ' +
              (!total(a.buyers, 'balance')
                ? 'Saldado'
                : total(a.buyers, 'paid')
                  ? 'Pago parcial'
                  : 'Por pagar')}
        </strong>
      </div>
      <p>
        Acuerdo {day(a.agreed)} · Firma {day(a.signed)} · Vigencia{' '}
        {day(a.effective)}
      </p>
      {a.admin && <Summary a={a} />}
      {a.admin && open && !a.after[a.seller] && (
        <p>
          Al salir · {access[a.access]}{' '}
          {a.access === 'until_paid' &&
          !total(a.buyers, 'balance') &&
          a.status === 'active'
            ? '· Acceso finalizado'
            : ''}
        </p>
      )}
      {open && (
        <div className="rounded-lg bg-slate-50 px-4 py-3">
          <div className="flex flex-wrap gap-3 justify-between text-sm">
            <span>Precio {fmt(total(a.buyers, 'price'), a.currency)}</span>
            <span>Cobrado {fmt(total(a.buyers, 'paid'), a.currency)}</span>
          </div>
          <progress
            aria-label="Progreso de cobro"
            className="w-full h-2 accent-teal-600"
            value={total(a.buyers, 'paid')}
            max={total(a.buyers, 'price')}
          />
        </div>
      )}
      {open && (
        <strong className="block">
          Saldo por cancelar {fmt(total(a.buyers, 'balance'), a.currency)} · En
          revisión {fmt(total(a.buyers, 'pending'), a.currency)}
        </strong>
      )}
      {a.buyers.map((b, i) => (
        <Row key={i} a={a} b={b} uid={uid} act={act} download={download} />
      ))}
      {a.admin && (
        <details>
          <summary>Administración e historial</summary>
          {a.document && (
            <button onClick={() => download(a.document)}>
              Descargar documento
            </button>
          )}
          {open && (
            <>
              {a.signed && !a.document && (
                <form
                  className="fields"
                  onSubmit={(e) => {
                    e.preventDefault()
                    act(
                      'document',
                      {},
                      new FormData(e.currentTarget).get('file'),
                    )
                  }}
                >
                  <FileInput />
                  <button>Adjuntar documento firmado</button>
                </form>
              )}
              {!a.signed && (
                <form
                  className="fields"
                  onSubmit={(e) => {
                    e.preventDefault()
                    const f = new FormData(e.currentTarget)
                    act('sign', { when: f.get('date') }, f.get('file'))
                  }}
                >
                  <label>
                    Firma
                    <input name="date" type="date" required max={localDay()} />
                  </label>
                  <FileInput />
                  <button>Registrar firma</button>
                </form>
              )}
              {!a.after[a.seller] && (
                <div className="fields">
                  <Access value={policy} set={setPolicy} />
                  <button onClick={() => act('access', { access: policy })}>
                    Actualizar acceso
                  </button>
                </div>
              )}
              <button
                onClick={() =>
                  act(a.status === 'scheduled' ? 'cancel' : 'reverse', {
                    reason: '',
                  })
                }
              >
                {a.status === 'scheduled'
                  ? 'Cancelar programación'
                  : 'Revertir cesión'}
              </button>
            </>
          )}
          {a.events.map((e, i) => (
            <p key={i} className="text-sm">
              {new Date(e.at).toLocaleString('es-AR')} · Usuario #{e.actor} ·{' '}
              {
                {
                  confirm: 'Confirmación',
                  report: 'Pago informado',
                  sign: 'Firma',
                  approve: 'Cobro confirmado',
                  reject: 'Rechazo',
                  reverse_payment: 'Reversión del pago',
                  access: 'Cambio de acceso',
                  reschedule: 'Reprogramación',
                  reverse: 'Reversión',
                  invite: 'Invitación',
                  cancel: 'Cancelación',
                  previous_plan: 'Plan anterior',
                }[e.action]
              }{' '}
              {e.reason}{' '}
              {e.plan
                ?.map((r) => fmt(r.amount, a.currency) + ' ' + day(r.due))
                .join(', ')}
            </p>
          ))}
        </details>
      )}
    </article>
  )
}

function Position({ p }) {
  return (
    <div className="sheet space-y-2">
      <h2>Mi inversión · {Number(p.percentage)}%</h2>
      {!Object.values(p.position).some((v) =>
        Object.values(v).some(Boolean),
      ) && <p>Sin movimientos de capital.</p>}
      {Object.entries(p.position).map(
        ([c, v]) =>
          Object.values(v).some(Boolean) && (
            <div key={c} className="grid gap-3 sm:grid-cols-3">
              {Object.entries({
                'Aportes directos': v.direct,
                'Capital atribuido sobre gastos': v.attributed,
                'Costo neto comprometido': v.direct + v.contracted,
                'Desembolso neto': v.direct + v.cash,
                'Capital adquirido neto': v.capital_delta,
                'Descuento neto': v.discount,
              })
                .filter(([, n]) => n != null)
                .map(([label, n]) => (
                  <div key={label}>
                    <span className="text-sm text-slate-500">{label}</span>
                    <strong className="block">{fmt(n, c)}</strong>
                  </div>
                ))}
            </div>
          ),
      )}
      <p className="text-sm text-slate-500">
        El capital atribuido es tu porcentaje actual de los gastos acumulados,
        en la moneda base. Aportes y contratos se muestran por moneda. Los pagos
        privados no afectan la caja de la obra.
      </p>
    </div>
  )
}
export function MyTransfers() {
  const { currentProject } = useProject()
  const [p, set] = useState()
  useEffect(() => {
    let live = true
    client
      .get('/agreements')
      .then((r) => {
        if (live) set(r.data.find((x) => x.project === currentProject?.id))
      })
      .catch(() => set(null))
    return () => {
      live = false
    }
  }, [currentProject?.id])
  if (
    !p ||
    p.project !== currentProject?.id ||
    (!p.has_transfers &&
      !p.agreements.some((a) => ['active', 'scheduled'].includes(a.status)))
  )
    return null
  const pending = p.agreements
    .filter((a) => ['active', 'scheduled'].includes(a.status))
    .flatMap((a) => a.buyers)
    .filter((b) => b.pending).length
  return (
    <div className="deals">
      <Position p={p} />
      <Link
        className="inline-block text-blue-700 font-medium mt-2"
        to="/agreements"
      >
        Ver acuerdos y registrar pagos{' '}
        {pending ? '· ' + pending + ' en revisión' : ''} →
      </Link>
    </div>
  )
}
function Deadlines({ p }) {
  const [filter, set] = useState('')
  const rows = p.agreements
    .filter((a) => ['active', 'scheduled'].includes(a.status))
    .flatMap((a) =>
      a.buyers.flatMap((b) =>
        b.plan.map((r) => ({
          ...r,
          name: b.name,
          id: a.id,
          c: a.currency,
          seller: a.seller_name,
        })),
      ),
    )
    .filter(
      (r) =>
        r.balance &&
        (r.name + ' ' + r.seller).toLowerCase().includes(filter.toLowerCase()),
    )
    .sort((a, b) => (a.deadline || 'z').localeCompare(b.deadline || 'z'))
  return (
    <details className="sheet">
      <summary>Vencimientos pendientes · {rows.length}</summary>
      <input
        placeholder="Buscar por socio"
        value={filter}
        onChange={(e) => set(e.target.value)}
      />
      {['ARS', 'USD'].map((c) => {
        const subset = rows.filter((r) => r.c === c)
        return (
          subset.length > 0 && (
            <p key={c}>
              Saldo {fmt(total(subset, 'balance'), c)} · Vencido{' '}
              {fmt(
                total(
                  subset.filter((r) => r.overdue),
                  'balance',
                ),
                c,
              )}
            </p>
          )
        )
      })}
      {rows.map((r, i) => (
        <p key={i} className={r.overdue ? 'text-red-700' : ''}>
          #{r.id} · {r.name} → {r.seller} ·{' '}
          {r.deadline
            ? day(r.deadline)
            : r.kind === 'open'
              ? 'Sin plazo'
              : 'Firma'}{' '}
          · {fmt(r.balance, r.c)}
        </p>
      ))}
    </details>
  )
}
export default function Agreements({ personal = false }) {
  const { currentProject, refreshProjects } = useProject()
  const [list, set] = useState([]),
    [draft, edit] = useState(null),
    [error, warn] = useState(''),
    [busy, wait] = useState(false)
  const project = personal ? null : currentProject?.id
  const load = async () => set((await client.get('/agreements')).data)
  async function run(fn, refresh = false) {
    wait(true)
    warn('')
    try {
      const completed = await fn()
      if (refresh && completed !== false) {
        await load()
        window.dispatchEvent(new Event('agreements-updated'))
        if (refresh === 'membership') await refreshProjects()
      }
    } catch (e) {
      warn(errorText(e))
    } finally {
      wait(false)
    }
  }
  useEffect(() => {
    edit(null)
    run(load)
  }, [project])
  const shown = list.filter((p) =>
    personal ? p.agreements.length : p.project === project,
  )
  return (
    <main className="deals max-w-6xl mx-auto p-3 space-y-4">
      {personal && (
        <Link className="text-blue-700" to="/">
          ← Volver a proyectos
        </Link>
      )}
      <h1 className="text-2xl font-bold">Acuerdos entre socios</h1>
      {error && (
        <div
          role="alert"
          className="sticky top-0 z-10 rounded-lg bg-red-50 text-red-900 p-4"
        >
          {error} <button onClick={() => run(load)}>Actualizar</button>
        </div>
      )}
      {!busy && !shown.length && <p>No hay acuerdos disponibles.</p>}
      <fieldset disabled={busy} className="min-w-0 space-y-4">
        {shown.map((p) => (
          <section key={p.project} className="space-y-4">
            <div className="flex justify-between items-center">
              <h2>{p.name}</h2>
              {p.admin && !personal && !draft && (
                <button className="primary" onClick={() => edit({})}>
                  + Nueva cesión
                </button>
              )}
            </div>
            {draft && !personal ? (
              <Editor
                project={project}
                draft={draft}
                run={run}
                close={() => edit(null)}
              />
            ) : (
              <>
                <Position p={p} />
                <Deadlines p={p} />
                {!p.agreements.length && (
                  <p>
                    Creá un borrador para simular la distribución sin modificar
                    participaciones.
                  </p>
                )}
                {p.agreements.map((a) => (
                  <AgreementCard
                    key={a.id + '-' + a.version}
                    a={a}
                    uid={p.uid}
                    run={run}
                    edit={(a) => {
                      if (personal) location.href = '/agreements'
                      else edit(a)
                    }}
                  />
                ))}
              </>
            )}
          </section>
        ))}
      </fieldset>
    </main>
  )
}
