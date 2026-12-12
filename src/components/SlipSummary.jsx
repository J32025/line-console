import { useEffect, useMemo, useState } from 'react'
import { api } from '../lib/api.js'
import { InlineSpinner, SkeletonCards, useToast } from '../lib/ui.jsx'

const MEMBER = 'PRETEST_70'
const nf = (n) => Number(n || 0).toLocaleString()
const isMember = (r) => String(r.menu).toUpperCase() === MEMBER
const COLS = [
  ['sent_at', 'ส่งสลิปเมื่อ'], ['slip_date', 'วันโอนบนสลิป'], ['name', 'ชื่อ'], ['tel', 'เบอร์'], ['org', 'สังกัด'],
  ['courses', 'หลักสูตร'], ['amount', 'ยอด'], ['bank', 'ธนาคาร'], ['status_th', 'สถานะสลิป'], ['paid_th', 'ทะเบียนจ่าย'],
  ['menu', 'Rich Menu ตอนนี้'], ['ref', 'เลขอ้างอิง'], ['auto_note', 'หมายเหตุ'],
]

export default function SlipSummary() {
  const t = useToast()
  const [rows, setRows] = useState(null)
  const [f, setF] = useState({ q: '', status: '', menu: '', from: '', to: '', notMember: false })
  const [sort, setSort] = useState({ key: 'sent_at', dir: -1 })
  const [busy, setBusy] = useState('')

  const load = () => api.slipSummary().then((d) => setRows(d.rows)).catch((e) => t.err(e.message))
  useEffect(() => { load() }, []) // eslint-disable-line

  const menus = useMemo(() => [...new Set((rows || []).map((r) => r.menu))].sort(), [rows])
  const shown = useMemo(() => {
    const q = f.q.trim().toLowerCase()
    const list = (rows || []).filter((r) =>
      (!f.status || r.status === f.status)
      && (!f.menu || r.menu === f.menu)
      && (!f.notMember || !isMember(r))
      && (!f.from || r.sent_at.slice(0, 10) >= f.from)
      && (!f.to || r.sent_at.slice(0, 10) <= f.to)
      && (!q || [r.name, r.line_name, r.tel, r.org, r.ref, r.line_user_id].some((v) => String(v || '').toLowerCase().includes(q))))
    const { key, dir } = sort
    return list.sort((a, b) => dir * (key === 'amount'
      ? Number(a.amount || 0) - Number(b.amount || 0)
      : String(a[key] || '').localeCompare(String(b[key] || ''), 'th')))
  }, [rows, f, sort])

  if (!rows) return <SkeletonCards count={3} />

  const people = new Set(shown.map((r) => r.line_user_id))
  const verified = shown.filter((r) => r.status === 'verified')
  const notMember = new Set(shown.filter((r) => !isMember(r)).map((r) => r.line_user_id))

  const refreshMenus = async () => {
    const ids = [...people]
    setBusy('menu')
    try {
      for (let i = 0; i < ids.length; i += 300) await api.syncMenu({ target: 'list', userIds: ids.slice(i, i + 300) })
      await load()
      t.ok(`เช็กเมนูจาก LINE แล้ว ${nf(ids.length)} คน`)
    } catch (e) { t.err(e.message) } finally { setBusy('') }
  }
  const exportFile = async (format) => {
    setBusy(format)
    try { await api.exportSlipSummary(format, shown.map((r) => r.id)); t.ok(`ส่งออกแล้ว ${nf(shown.length)} รายการ`) }
    catch (e) { t.err(e.message) } finally { setBusy('') }
  }
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })

  return (
    <>
      <p className="muted sm">
        {nf(shown.length)} สลิป · {nf(people.size)} คน · ยอดที่ผ่านแล้ว {nf(verified.reduce((s, r) => s + Number(r.amount || 0), 0))} บาท
        ({nf(verified.length)} สลิป) · ยังไม่ได้ {MEMBER} {nf(notMember.size)} คน
      </p>
      <section className="card">
        <div className="row wrap" style={{ gap: 6, alignItems: 'center' }}>
          <input placeholder="ค้นชื่อ/เบอร์/สังกัด/เลขอ้างอิง/userId" value={f.q} onChange={set('q')} style={{ minWidth: 240 }} />
          <select value={f.status} onChange={set('status')}>
            <option value="">ทุกสถานะสลิป</option>
            <option value="new">ใหม่</option><option value="review">ต้องตรวจเอง</option>
            <option value="verified">ผ่าน</option><option value="rejected">ไม่ผ่าน</option>
          </select>
          <select value={f.menu} onChange={set('menu')}>
            <option value="">ทุก Rich Menu</option>
            {menus.map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
          <label className="sm">ส่งตั้งแต่ <input type="date" value={f.from} onChange={set('from')} /></label>
          <label className="sm">ถึง <input type="date" value={f.to} onChange={set('to')} /></label>
          <label className="sm">
            <input type="checkbox" checked={f.notMember} onChange={(e) => setF({ ...f, notMember: e.target.checked })} /> ยังไม่ได้ {MEMBER}
          </label>
        </div>
        <div className="row wrap" style={{ gap: 6, marginTop: 8 }}>
          <button className="sm" disabled={!!busy || !shown.length} onClick={refreshMenus}>{busy === 'menu' && <InlineSpinner />}🔄 เช็กเมนูสดจาก LINE</button>
          <button className="sm" disabled={!!busy || !shown.length} onClick={() => exportFile('xlsx')}>{busy === 'xlsx' && <InlineSpinner />}⬇ Excel</button>
          <button className="sm" disabled={!!busy || !shown.length} onClick={() => exportFile('csv')}>{busy === 'csv' && <InlineSpinner />}⬇ CSV</button>
          <button className="sm" disabled={!!busy} onClick={load}>รีเฟรช</button>
        </div>
      </section>

      <section className="card">
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                {COLS.map(([k, label]) => (
                  <th key={k} style={{ cursor: 'pointer', whiteSpace: 'nowrap' }} title="คลิกเพื่อเรียงลำดับ"
                      onClick={() => setSort({ key: k, dir: sort.key === k ? -sort.dir : 1 })}>
                    {label}{sort.key === k ? (sort.dir === 1 ? ' ▲' : ' ▼') : ''}
                  </th>
                ))}
                <th>สลิป</th><th>userId</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.id}>
                  <td className="sm" style={{ whiteSpace: 'nowrap' }}>{r.sent_at}</td>
                  <td className="sm">{r.slip_date || '–'}</td>
                  <td>
                    {r.name || r.line_name || '–'}
                    <div className="muted xs">{r.name && r.line_name ? `LINE: ${r.line_name}` : ''}{r.user_slips > 1 ? ` (${r.user_slips} สลิป)` : ''}</div>
                  </td>
                  <td className="sm">{r.tel || '–'}</td>
                  <td className="sm">{r.org || '–'}</td>
                  <td className="sm">{r.courses || r.course || '–'}</td>
                  <td className="sm">{r.amount != null ? nf(r.amount) : '–'}</td>
                  <td className="sm">{r.bank || '–'}</td>
                  <td><span className={`chip ${r.status === 'verified' ? 'ok' : r.status === 'rejected' ? 'failed' : ''}`}>{r.status_th}</span></td>
                  <td className="sm">{r.paid_th}</td>
                  <td>
                    <span className={`chip ${isMember(r) ? 'ok' : ''}`}>{r.menu}</span>
                    <div className="muted xs">{r.menu_checked_at ? `เช็ก ${r.menu_checked_at.slice(0, 16)}` : 'ยังไม่เคยเช็ก'}{r.following_th === 'ไม่' ? ' · เลิกติดตาม' : ''}</div>
                  </td>
                  <td className="mono xs">{r.ref || '–'}</td>
                  <td className="xs" style={{ minWidth: 160 }}>{[r.auto_note, r.note].filter(Boolean).join(' · ') || '–'}</td>
                  <td>{r.media_url ? <a href={r.media_url} target="_blank" rel="noreferrer">ดู</a> : '–'}</td>
                  <td>
                    <button className="xs" onClick={() => { navigator.clipboard?.writeText(r.line_user_id); t.ok('คัดลอกแล้ว') }}>คัดลอก</button>
                  </td>
                </tr>
              ))}
              {!shown.length && <tr><td colSpan={COLS.length + 2} className="muted center">ไม่มีข้อมูล</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
    </>
  )
}
