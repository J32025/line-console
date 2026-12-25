import { useEffect, useState } from 'react'
import { api } from '../lib/api.js'
import { Spinner, InlineSpinner, Stat, useToast } from '../lib/ui.jsx'
import { nf, baht, Card, BarList } from '../components/Charts.jsx'

export default function Registrations() {
  const t = useToast()
  const [sum, setSum] = useState(null)
  const [list, setList] = useState(null)
  const [total, setTotal] = useState(0)
  const [f, setF] = useState({ course: '', paid: '', q: '' })
  const [offset, setOffset] = useState(0)
  const [sort, setSort] = useState({ key: '', dir: 'asc' })   // เรียงตามคอลัมน์ (ฝั่งเซิร์ฟเวอร์ เพราะรายการแบ่งหน้า)
  const [busy, setBusy] = useState('')
  const [imp, setImp] = useState(null)     // import modal: {text}
  const [msg, setMsg] = useState(null)     // message modal: {text}
  const [detail, setDetail] = useState(null)
  const [picked, setPicked] = useState(() => new Set())   // userId ที่ติ๊กเลือกไว้ (คงอยู่ข้ามหน้า/ตัวกรอง)
  const [menuAssign, setMenuAssign] = useState(null) // {menus, sel, info} เปลี่ยน Rich Menu ให้ผู้ที่กรองอยู่
  const [view, setView] = useState('list')   // list | reconcile | dups
  const [rec, setRec] = useState(null)
  const LIMIT = 100

  const loadSum = () => api.registrationsSummary().then(setSum).catch((e) => t.err(e.message))
  const load = (off = 0, s = sort) => {
    setBusy('list')
    const qs = { limit: LIMIT, offset: off }
    if (s.key) { qs.sort = s.key; qs.dir = s.dir }
    if (f.course) qs.course = f.course
    if (f.paid) qs.paid = f.paid
    if (f.q.trim()) qs.q = f.q.trim()
    api.registrations(qs).then((d) => { setList(d.registrations); setTotal(d.total); setOffset(off) })
      .catch((e) => t.err(e.message)).finally(() => setBusy(''))
  }
  const loadRec = () => { setRec(null); api.reconcile().then(setRec).catch((e) => t.err(e.message)) }
  useEffect(() => { loadSum(); load(0) }, []) // eslint-disable-line
  useEffect(() => { load(0) }, [f.course, f.paid, sort]) // eslint-disable-line
  useEffect(() => { if (view === 'reconcile' && !rec) loadRec() }, [view]) // eslint-disable-line

  const doExport = async (format) => {
    setBusy('export')
    try {
      const qs = { format }
      if (sort.key) { qs.sort = sort.key; qs.dir = sort.dir }
      if (f.course) qs.course = f.course
      if (f.paid) qs.paid = f.paid
      if (f.q.trim()) qs.q = f.q.trim()
      await api.exportRegistrations(qs)
      t.ok(`ส่งออก ${format === 'xlsx' ? 'Excel' : 'CSV'} แล้ว (ตามตัวกรองที่เลือก ${nf(total)} รายการ)`)
    } catch (e) { t.err(e.message) } finally { setBusy('') }
  }
  const filterQs = () => {
    const qs = {}
    if (f.course) qs.course = f.course
    if (f.paid) qs.paid = f.paid
    if (f.q.trim()) qs.q = f.q.trim()
    return qs
  }
  const pickedIds = () => [...picked]
  const togglePick = (uid) => setPicked((s) => { const n = new Set(s); n.has(uid) ? n.delete(uid) : n.add(uid); return n })
  const pickable = (list || []).filter((r) => r.line_user_id)
  const allPicked = pickable.length > 0 && pickable.every((r) => picked.has(r.line_user_id))
  const togglePickAll = () => setPicked((s) => {
    const n = new Set(s)
    pickable.forEach((r) => (allPicked ? n.delete(r.line_user_id) : n.add(r.line_user_id)))
    return n
  })
  const pickAllFiltered = async () => {
    setBusy('pickall')
    try {
      const d = await api.registrationUserIds(filterQs())
      setPicked(new Set(d.userIds))
      t.ok(`เลือกทุกคนที่กรองอยู่ ${nf(d.count)} คน`)
    } catch (e) { t.err(e.message) } finally { setBusy('') }
  }
  const openMenuAssign = async () => {
    setBusy('menuopen')
    try {
      const info = picked.size
        ? { userIds: pickedIds(), count: picked.size, registrations: picked.size, without_user_id: 0, paid: null }
        : await api.registrationUserIds(filterQs())
      const m = await api.richmenus()
      const menus = m.menus || []
      const pre = menus.find((x) => String(x.name).toUpperCase() === 'PRETEST_70')
      setMenuAssign({ menus, sel: pre?.richMenuId || '', info, result: null })
    } catch (e) { t.err(e.message) } finally { setBusy('') }
  }
  const runMenuAssign = async () => {
    const { sel, info, menus } = menuAssign
    const name = menus.find((x) => x.richMenuId === sel)?.name || sel
    if (!sel) return t.err('เลือก Rich Menu ก่อน')
    if (!confirm(`เปลี่ยน Rich Menu ของ ${nf(info.count)} คน เป็น "${name}"?\n\n(${picked.size ? 'เฉพาะคนที่ติ๊กเลือก' : `ตัวกรองตอนนี้: ${f.course || 'ทุกหลักสูตร'} · ${f.q.trim() || 'ไม่มีคำค้น'}`})`)) return
    setBusy('menuassign')
    let ok = 0, fail = 0
    const errors = []
    try {
      for (let i = 0; i < info.userIds.length; i += 200) {
        const r = await api.assignMenu({ mode: 'link', richMenuId: sel, target: 'list', setDefault: false, userIds: info.userIds.slice(i, i + 200) })
        ok += r.ok; fail += r.fail; errors.push(...(r.errors || []))
      }
      setMenuAssign({ ...menuAssign, result: { ok, fail, errors: errors.slice(0, 20) } })
      fail ? t.err(`สำเร็จ ${ok} / ล้มเหลว ${fail}`) : t.ok(`เปลี่ยนเมนูแล้ว ${ok} คน`)
    } catch (e) { t.err(`${e.message} (สำเร็จไปแล้ว ${ok} คน)`) } finally { setBusy('') }
  }
  const doImport = async () => {
    setBusy('import')
    try {
      const r = await api.importRegistrations({ text: imp.text })
      t.ok(`นำเข้า ${r.valid} รายการ · tag ${r.users_tagged} คน`)
      setImp(null); loadSum(); load(0)
    } catch (e) { t.err(e.message) } finally { setBusy('') }
  }
  const openMsg = async () => {
    setBusy('msgopen')
    try {
      const pv = await api.registrationPushPreview(picked.size ? { userIds: pickedIds() } : filterQs())
      setMsg({ text: '', pv, picked: picked.size > 0 })
    } catch (e) { t.err(e.message) } finally { setBusy('') }
  }
  const sendMsg = async () => {
    const { pv, text } = msg
    const left = pv.quota?.remaining
    if (!confirm(`ส่งข้อความ push ถึง ${nf(pv.count)} คน?\n\n` +
        `จะใช้โควต้าข้อความของ LINE OA ประมาณ ${nf(pv.count)} ข้อความ${left != null ? ` (เหลือ ${nf(left)})` : ''}\n` +
        `${msg.picked ? 'เฉพาะคนที่ติ๊กเลือก' : `ตัวกรอง: ${f.course || 'ทุกหลักสูตร'} · ${f.q.trim() || 'ไม่มีคำค้น'}`}\n\n"${text.slice(0, 120)}${text.length > 120 ? '…' : ''}"\n\nส่งแล้วยกเลิกไม่ได้`)) return
    setBusy('msg')
    try {
      const r = await api.messageRegistrations({ ...(msg.picked ? { userIds: pickedIds() } : filterQs()), text, expected_count: pv.count })
      r.failed ? t.err(`ส่งสำเร็จ ${nf(r.sent)} คน · ล้มเหลว ${nf(r.failed)} คน (${(r.errors || []).map((e) => e.code).join(',')})`)
        : t.ok(`ส่งแล้ว ${nf(r.sent)} คน`)
      setMsg(null)
    } catch (e) { t.err(e.message) } finally { setBusy('') }
  }
  const togglePaid = async (r) => {
    try {
      await api.updateRegistration(r.id, { paid: !r.paid })
      setList((l) => l.map((x) => x.id === r.id ? { ...x, paid: !x.paid } : x))
      loadSum()
    } catch (e) { t.err(e.message) }
  }

  return (
    <div>
      <div className="row spread wrap" style={{ alignItems: 'center' }}>
        <h1 style={{ margin: 0 }}>ผู้ลงทะเบียนเรียน</h1>
        <div className="row">
          <button className="sm" disabled={busy === 'retag'} onClick={async () => {
            setBusy('retag')
            try { const r = await api.retagRegistrations(); t.ok(`tag แล้ว ${r.users_tagged} คน`); loadSum() }
            catch (e) { t.err(e.message) } finally { setBusy('') }
          }}>{busy === 'retag' && <InlineSpinner />}ซิงค์ tag</button>
          <button className="sm primary" onClick={() => setImp({ text: '' })}>+ นำเข้ารายชื่อ</button>
        </div>
      </div>

      <div className="dash-nav" style={{ position: 'static', border: 0, marginBottom: 10 }}>
        <button className={view === 'list' ? 'active' : ''} onClick={() => setView('list')}>รายชื่อ</button>
        <button className={view === 'reconcile' ? 'active' : ''} onClick={() => setView('reconcile')}>กระทบยอด</button>
        <button className={view === 'dups' ? 'active' : ''} onClick={() => setView('dups')}>ข้อมูลซ้ำ</button>
      </div>

      {view === 'dups' && <DuplicatesView onMerged={() => { loadSum(); load(0) }} />}

      {view === 'reconcile' && <ReconcileView rec={rec} reload={loadRec} onMarked={() => { loadRec(); loadSum(); }} />}

      {view === 'list' && (!sum ? <Spinner /> : (
        <>
          <div className="grid stats">
            <Stat label="ลงทะเบียนทั้งหมด" value={nf(sum.total)} sub={`${nf(sum.people)} คน`} />
            <Stat label="จ่ายแล้ว" value={nf(sum.paid)} sub={`ค้างจ่าย ${nf(sum.total - sum.paid)}`} />
            {(sum.by_course || []).slice(0, 4).map((c) => (
              <Stat key={c.course} label={c.course} value={nf(c.count)} sub={`จ่าย ${nf(c.paid)} · ค้าง ${nf(c.unpaid)}`} />
            ))}
          </div>

          {sum.revenue && (
            <Card title="💰 รายได้จากสลิปจริง" sub="รวมยอดบนสลิปที่ยืนยันแล้ว (ไม่คิดจากราคาหลักสูตร) — รวมทุกคนที่โอน แม้ไม่มีทะเบียน">
              <div className="grid stats">
                <Stat label="ยอดรับจริง" value={baht(sum.revenue.total_revenue)}
                      sub={`${nf(sum.revenue.slips)} สลิป · ${nf(sum.revenue.people)} คน`} />
                {sum.revenue.by_course.map((c) => (
                  <Stat key={c.course} label={c.course} value={baht(c.revenue)} sub={`${nf(c.slips)} สลิป`} />
                ))}
              </div>
              <BarList rows={sum.revenue.by_course} labelKey="course" valueKey="revenue" fmt={baht} />
              <ul className="muted xs" style={{ marginTop: 8 }}>
                {sum.revenue.pending > 0 && <li>รอตรวจ {nf(sum.revenue.pending)} สลิป (อ่านยอดได้ {baht(sum.revenue.pending_total)}) — ยังไม่นับ</li>}
                {sum.revenue.no_amount > 0 && <li>ยืนยันแล้วแต่ไม่มียอดเงิน {nf(sum.revenue.no_amount)} สลิป — ยอดรวมจะต่ำกว่าจริง</li>}
                {sum.revenue.multi_slip_people > 0 && <li>มี {nf(sum.revenue.multi_slip_people)} คนที่มีสลิปยืนยันมากกว่า 1 ใบ — ควรตรวจว่าไม่ใช่การโอนเดียวกัน</li>}
                {sum.revenue.paid_without_slip > 0 && <li>มี {nf(sum.revenue.paid_without_slip)} คนที่ mark จ่ายแล้วแต่ไม่มีสลิปยืนยัน — ไม่นับในยอด</li>}
              </ul>
            </Card>
          )}

          <section className="card">
            <div className="row wrap" style={{ gap: 6, alignItems: 'center' }}>
              <select value={f.course} onChange={(e) => setF({ ...f, course: e.target.value })}>
                <option value="">ทุกหลักสูตร</option>
                {(sum.by_course || []).map((c) => <option key={c.course} value={c.course}>{c.course}</option>)}
              </select>
              <select value={f.paid} onChange={(e) => setF({ ...f, paid: e.target.value })}>
                <option value="">จ่าย/ค้าง ทั้งหมด</option>
                <option value="true">จ่ายแล้ว</option>
                <option value="false">ค้างจ่าย</option>
              </select>
              <input placeholder="ค้นชื่อ/เบอร์/อีเมล/สังกัด" value={f.q}
                     onChange={(e) => setF({ ...f, q: e.target.value })}
                     onKeyDown={(e) => e.key === 'Enter' && load(0)} style={{ minWidth: 200 }} />
              <button className="sm" onClick={() => load(0)}>ค้นหา</button>
              <button className="sm" disabled={busy === 'export'} onClick={() => doExport('xlsx')}
                      title="ส่งออกตามตัวกรองที่เลือกอยู่ (ไม่ใช่เฉพาะหน้านี้)">{busy === 'export' && <InlineSpinner />}⬇ นำรายชื่อออก Excel</button>
              <button className="sm" disabled={busy === 'export'} onClick={() => doExport('csv')}>⬇ CSV</button>
              <button className="sm" disabled={busy === 'menuopen'} onClick={openMenuAssign}
                      title="เปลี่ยน Rich Menu ให้ทุกคนที่ตรงกับตัวกรองตอนนี้">{busy === 'menuopen' && <InlineSpinner />}🎛 เปลี่ยน Rich Menu</button>
              <button className="sm" disabled={busy === 'msgopen'} onClick={openMsg}>{busy === 'msgopen' && <InlineSpinner />}✉️ {picked.size ? `ส่งข้อความถึงที่เลือก (${nf(picked.size)})` : `ส่งข้อความกลุ่มนี้ (${nf(total)})`}</button>
              <button className="sm" disabled={busy === 'pickall'} onClick={pickAllFiltered}>{busy === 'pickall' && <InlineSpinner />}☑ เลือกทุกคนที่กรองอยู่</button>
              {picked.size > 0 && <button className="sm" onClick={() => setPicked(new Set())}>✕ ล้างที่เลือก ({nf(picked.size)})</button>}
            </div>
          </section>

          <section className="card">
            {!list || busy === 'list' ? <Spinner /> : (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th><input type="checkbox" checked={allPicked} onChange={togglePickAll} title="เลือกทุกคนในหน้านี้" /></th>
                      <SortTh k="name" sort={sort} setSort={setSort}>ชื่อ</SortTh><th>userId</th>
                      <SortTh k="course" sort={sort} setSort={setSort}>หลักสูตร</SortTh>
                      <SortTh k="org" sort={sort} setSort={setSort}>สังกัด</SortTh>
                      <SortTh k="tel" sort={sort} setSort={setSort}>เบอร์</SortTh>
                      <SortTh k="paid" sort={sort} setSort={setSort}>จ่าย</SortTh>
                      <SortTh k="created_at" sort={sort} setSort={setSort}>ลงเมื่อ</SortTh><th>สลิป</th><th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {list.map((r) => (
                      <tr key={r.id} style={picked.has(r.line_user_id) ? { background: 'var(--primary-bg, #eef7ee)' } : undefined}>
                        <td><input type="checkbox" disabled={!r.line_user_id} checked={picked.has(r.line_user_id)} onChange={() => togglePick(r.line_user_id)} /></td>
                        <td>{r.name || <span className="muted mono xs">{(r.line_user_id || '').slice(0, 10)}</span>}</td>
                        <td>
                          <span className="mono xs">{(r.line_user_id || '').slice(0, 10)}…</span>
                          {r.line_user_id && (
                            <button className="xs" style={{ marginLeft: 4 }}
                                    onClick={() => { navigator.clipboard?.writeText(r.line_user_id); t.ok('คัดลอกแล้ว') }}>
                              คัดลอก
                            </button>
                          )}
                        </td>
                        <td><span className="chip">{r.course || '?'}</span></td>
                        <td className="sm ellipsis" style={{ maxWidth: 180 }}>{r.org || '–'}</td>
                        <td className="sm">{r.tel || '–'}</td>
                        <td>
                          <button className={`xs ${r.paid ? 'primary' : ''}`} onClick={() => togglePaid(r)}>
                            {r.paid ? '✓ จ่ายแล้ว' : 'ค้างจ่าย'}
                          </button>
                        </td>
                        <td className="sm">{r.created_at ? new Date(r.created_at).toLocaleDateString('th-TH') : '–'}</td>
                        <td>{r.slip_url ? <a href={r.slip_url} target="_blank" rel="noreferrer">ดู</a> : '–'}</td>
                        <td><button className="xs" onClick={() => setDetail(r.id)}>รายละเอียด</button></td>
                      </tr>
                    ))}
                    {!list.length && <tr><td colSpan={10} className="muted center">ไม่มีข้อมูล</td></tr>}
                  </tbody>
                </table>
                {list.length < total && (
                  <div className="row center" style={{ marginTop: 10 }}>
                    <button className="sm" onClick={() => load(offset + LIMIT)}>
                      โหลดเพิ่ม ({list.length}/{total})
                    </button>
                  </div>
                )}
              </div>
            )}
          </section>
        </>
      ))}

      {imp && (
        <div className="modal-bg" onClick={() => setImp(null)}>
          <div className="modal" style={{ maxWidth: 640 }} onClick={(e) => e.stopPropagation()}>
            <div className="row spread"><h3>นำเข้ารายชื่อลงทะเบียน</h3><button className="xs" onClick={() => setImp(null)}>✕</button></div>
            <p className="muted xs">
              เปิดไฟล์ <code>ลงทะเบียนแล้ว.txt</code> (หรือ Google Sheet) → เลือกทั้งหมด (รวมหัวตาราง) → คัดลอก → วางที่นี่
              <br />ระบบจับคอลัมน์: UID, NAME, TEL, สังกัด, หลักสูตร, EMAIL, FILE, จ่าย · upsert ตาม (UID + หลักสูตร) · tag คอร์ส + "ลงทะเบียน" ให้ line_users · รันซ้ำได้
            </p>
            <textarea rows={10} value={imp.text} onChange={(e) => setImp({ text: e.target.value })}
                      placeholder="TIMESTAMP<tab>REGID<tab>UID<tab>NAME ..." style={{ fontFamily: 'monospace', fontSize: 11 }} />
            <button className="primary" disabled={busy === 'import' || !imp.text.trim()} onClick={doImport}>
              {busy === 'import' && <InlineSpinner />}นำเข้า
            </button>
          </div>
        </div>
      )}

      {msg && (
        <div className="modal-bg" onClick={() => busy !== 'msg' && setMsg(null)}>
          <div className="modal" style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
            <div className="row spread"><h3>ส่งข้อความ (push)</h3><button className="xs" onClick={() => setMsg(null)}>✕</button></div>
            <p className="sm">
              {msg.picked ? 'ส่งเฉพาะคนที่ติ๊กเลือกไว้' : <>ส่งหา: {f.course || 'ทุกหลักสูตร'} · {f.paid === 'true' ? 'จ่ายแล้ว' : f.paid === 'false' ? 'ค้างจ่าย' : 'จ่าย/ค้างทั้งหมด'} · คำค้น "{f.q.trim() || '-'}"</>}
              <br /><b>{nf(msg.pv.count)} คน</b>
              {msg.pv.not_following > 0 && <span className="muted"> · ข้าม {nf(msg.pv.not_following)} คนที่เลิกติดตาม</span>}
              {msg.pv.without_user_id > 0 && <span className="muted"> · ข้าม {nf(msg.pv.without_user_id)} รายการที่ไม่มี userId</span>}
            </p>
            <p className="xs" style={{ color: 'var(--warn)' }}>
              ⚠ push เสียโควต้าข้อความของ LINE OA ต่อคนต่อข้อความ
              {msg.pv.quota?.remaining != null ? ` — เดือนนี้เหลือ ${nf(msg.pv.quota.remaining)} จาก ${nf(msg.pv.quota.limit)}`
                : msg.pv.quota?.known ? ' (แผนไม่จำกัดโควต้า)' : ' — อ่านโควต้าที่เหลือไม่ได้'}
            </p>
            <textarea rows={6} maxLength={2000} value={msg.text} onChange={(e) => setMsg({ ...msg, text: e.target.value })} placeholder="ข้อความ…" />
            <div className="muted xs">{msg.text.length}/2000 · ข้อความล้วน (ไม่มีรูป/ปุ่ม)</div>
            <button className="primary" disabled={busy === 'msg' || !msg.text.trim() || !msg.pv.count ||
              (msg.pv.quota?.remaining != null && msg.pv.count > msg.pv.quota.remaining) || msg.pv.count > msg.pv.max} onClick={sendMsg}>
              {busy === 'msg' && <InlineSpinner />}ส่งถึง {nf(msg.pv.count)} คน
            </button>
          </div>
        </div>
      )}

      {menuAssign && (
        <div className="modal-bg" onClick={() => busy !== 'menuassign' && setMenuAssign(null)}>
          <div className="modal" style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
            <div className="row spread"><h3>เปลี่ยน Rich Menu ให้ผู้ที่กรองอยู่</h3><button className="xs" onClick={() => setMenuAssign(null)}>✕</button></div>
            <p className="sm">
              {picked.size ? 'เฉพาะคนที่ติ๊กเลือกไว้' : <>ตัวกรอง: {f.course || 'ทุกหลักสูตร'} · {f.paid === 'true' ? 'จ่ายแล้ว' : f.paid === 'false' ? 'ค้างจ่าย' : 'จ่าย/ค้างทั้งหมด'} · คำค้น "{f.q.trim() || '-'}"</>}
              <br /><b>{nf(menuAssign.info.count)} คน</b>{menuAssign.info.paid != null && <> (ทะเบียน {nf(menuAssign.info.registrations)} รายการ · จ่ายแล้ว {nf(menuAssign.info.paid)} คน)</>}
              {menuAssign.info.without_user_id > 0 && <span className="muted"> · {nf(menuAssign.info.without_user_id)} รายการไม่มี userId จะข้าม</span>}
            </p>
            <label className="sm">เมนูที่จะใช้</label>
            <select value={menuAssign.sel} onChange={(e) => setMenuAssign({ ...menuAssign, sel: e.target.value })} style={{ width: '100%' }}>
              <option value="">— เลือก Rich Menu —</option>
              {menuAssign.menus.map((m) => <option key={m.richMenuId} value={m.richMenuId}>{m.name}</option>)}
            </select>
            <p className="muted xs">ไม่เปลี่ยนเมนูเริ่มต้นของทุกคน · คนที่บล็อก/เลิกติดตามจะเปลี่ยนให้ไม่ได้ (นับเป็นล้มเหลว) · ถ้าเมนูนี้ให้สิทธิ์เข้าใช้งาน คนที่ยังไม่จ่ายจะได้สิทธิ์ด้วย</p>
            {menuAssign.result && (
              <p className="sm">ผล: สำเร็จ <b>{nf(menuAssign.result.ok)}</b> · ล้มเหลว <b>{nf(menuAssign.result.fail)}</b>
                {menuAssign.result.errors.length > 0 && <span className="muted xs"> ({menuAssign.result.errors.map((e) => `${e.userId.slice(0, 8)}:${e.code}`).join(', ')})</span>}
              </p>
            )}
            <button className="primary" disabled={busy === 'menuassign' || !menuAssign.sel || !menuAssign.info.count} onClick={runMenuAssign}>
              {busy === 'menuassign' && <InlineSpinner />}เปลี่ยนเมนูให้ {nf(menuAssign.info.count)} คน
            </button>
          </div>
        </div>
      )}

      {detail && <RegDetail id={detail} onClose={() => setDetail(null)} onSaved={() => { load(offset); loadSum() }} />}
    </div>
  )
}

const FIELD_LABEL = { name: 'ชื่อ', tel: 'เบอร์', email: 'อีเมล', org: 'สังกัด', job: 'ตำแหน่ง', course: 'หลักสูตร', course_raw: 'หลักสูตร (ที่กรอก)', paid: 'จ่ายเงิน', approved: 'อนุมัติ', note: 'โน้ต', rereg: 'ให้ลงทะเบียนใหม่' }
const fmtVal = (v) => (v === true ? 'ใช่' : v === false ? 'ไม่' : v == null || v === '' ? '(ว่าง)' : String(v))

function SortTh({ k, sort, setSort, children }) {
  const on = sort.key === k
  return (
    <th style={{ cursor: 'pointer', whiteSpace: 'nowrap' }} title="คลิกเพื่อเรียงลำดับ"
        onClick={() => setSort(on ? (sort.dir === 'asc' ? { key: k, dir: 'desc' } : { key: '', dir: 'asc' }) : { key: k, dir: 'asc' })}>
      {children}{on ? (sort.dir === 'asc' ? ' ▲' : ' ▼') : ''}
    </th>
  )
}

// คนเดียวลงทะเบียนด้วยหลายบัญชี LINE (เบอร์โทร/อีเมลตรงกัน) — เลือกบัญชีหลักแล้วรวมบัญชีอื่นเข้ามา
function DuplicatesView({ onMerged }) {
  const t = useToast()
  const [d, setD] = useState(null)
  const [busy, setBusy] = useState('')
  const load = () => { setD(null); api.registrationDuplicates().then(setD).catch((e) => t.err(e.message)) }
  useEffect(load, []) // eslint-disable-line

  const merge = async (g, into) => {
    const others = g.members.filter((m) => m.line_user_id !== into.line_user_id && !m.merged_into)
    const label = (m) => m.name || m.display_name || m.line_user_id.slice(0, 10)
    if (!confirm(`รวมบัญชี ${others.map(label).join(', ')} เข้ากับ "${label(into)}"?\n\nระบบจะย้ายทะเบียน สลิป งาน และโน้ตไปที่บัญชีหลัก และทำเครื่องหมายบัญชีอื่นว่าถูกรวมแล้ว (ย้อนกลับไม่ได้)`)) return
    setBusy(into.line_user_id)
    try {
      for (const o of others) await api.mergeUsers({ from: o.line_user_id, into: into.line_user_id })
      t.ok('รวมบัญชีแล้ว'); onMerged(); load()
    } catch (e) { t.err(e.message) } finally { setBusy('') }
  }

  if (!d) return <Spinner />
  return (
    <section className="card">
      <div className="row spread"><h3>ข้อมูลซ้ำ — {nf(d.total)} กลุ่ม</h3><button className="xs" onClick={load}>ตรวจใหม่</button></div>
      <p className="muted xs">
        กลุ่มที่เบอร์โทรหรืออีเมลตรงกันแต่ใช้บัญชี LINE คนละบัญชี (คนเดียวลงหลายหลักสูตรด้วยบัญชีเดียวไม่นับ) —
        ตรวจให้แน่ใจว่าเป็นคนเดียวกันก่อนรวม เพราะรวมแล้วย้อนกลับไม่ได้
      </p>
      {!d.groups.length && <p className="muted sm">ไม่พบข้อมูลซ้ำ 👍</p>}
      {d.groups.map((g, gi) => (
        <div key={gi} style={{ border: '1px solid var(--border, #ddd)', borderRadius: 8, padding: 8, marginBottom: 8 }}>
          <div className="row wrap" style={{ gap: 6, alignItems: 'center' }}>
            {g.reasons.map((r) => <span key={r} className="chip">{r === 'tel' ? 'เบอร์ตรงกัน' : 'อีเมลตรงกัน'}</span>)}
            {g.conflict && <span className="chip failed">มีหลักสูตรซ้ำข้ามบัญชี — รวมไม่ได้ ต้องแก้หลักสูตรของแถวใดแถวหนึ่งก่อน</span>}
          </div>
          <div className="table-scroll">
            <table>
              <thead><tr><th>ชื่อ</th><th>บัญชี LINE</th><th>ทะเบียน</th><th></th></tr></thead>
              <tbody>
                {g.members.map((m) => (
                  <tr key={m.line_user_id} style={m.merged_into ? { opacity: 0.5 } : undefined}>
                    <td>{m.name || '–'}</td>
                    <td className="sm">{m.display_name || '–'} <span className="mono xs">{m.line_user_id.slice(0, 10)}…</span>
                      {m.is_following === false && <span className="chip failed">unfollow</span>}
                      {m.merged_into && <span className="chip">รวมแล้ว</span>}</td>
                    <td className="sm">{m.regs.map((x) => `${x.course}${x.paid ? '✓' : ''}`).join(', ')}</td>
                    <td>{!m.merged_into && (
                      <button className="xs" disabled={g.conflict || !!busy} onClick={() => merge(g, m)}>
                        {busy === m.line_user_id && <InlineSpinner />}ใช้บัญชีนี้เป็นหลัก
                      </button>)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </section>
  )
}

function RegDetail({ id, onClose, onSaved }) {
  const t = useToast()
  const [d, setD] = useState(null)
  const [note, setNote] = useState('')
  useEffect(() => {
    api.registration(id).then((r) => { setD(r); setNote(r.registration.note || '') }).catch((e) => t.err(e.message))
  }, [id]) // eslint-disable-line

  const [edit, setEdit] = useState(null) // {name, tel, org, email, job, course} ระหว่างแก้
  const [saving, setSaving] = useState(false)
  const [hist, setHist] = useState([])
  const loadHist = () => api.registrationHistory(id).then((r) => setHist(r.history || [])).catch(() => setHist([]))
  useEffect(() => { loadHist() }, [id]) // eslint-disable-line
  const reload = () => api.registration(id).then((r) => { setD(r); setNote(r.registration.note || '') })
  const save = async (patch) => {
    try { await api.updateRegistration(id, patch); t.ok('บันทึกแล้ว'); onSaved(); loadHist() } catch (e) { t.err(e.message) }
  }
  const startEdit = () => {
    const r = d.registration
    setEdit({ name: r.name || '', tel: r.tel || '', org: r.org || '', email: r.email || '', job: r.job || '', course: r.course_raw || r.course || '' })
  }
  const saveEdit = async () => {
    const r = d.registration
    const patch = {}
    for (const k of ['name', 'tel', 'org', 'email', 'job']) if (edit[k].trim() !== (r[k] || '')) patch[k] = edit[k]
    if (edit.course.trim() !== (r.course_raw || r.course || '')) patch.course = edit.course
    if (!Object.keys(patch).length) { setEdit(null); return }
    setSaving(true)
    try {
      await api.updateRegistration(id, patch)
      await reload()
      t.ok('บันทึกข้อมูลแล้ว'); setEdit(null); onSaved(); loadHist()
    } catch (e) { t.err(e.message) } finally { setSaving(false) }
  }

  const rereg = !!d?.user?.tags?.includes('ต้องลงทะเบียนใหม่')
  const toggleRereg = async () => {
    if (!rereg) {
      const paidNote = d.registration.paid || d.other_registrations?.some((o) => o.paid)
        ? '\n\nคนนี้จ่ายเงินแล้ว: สถานะจ่ายเงินยังอยู่ และจะเปลี่ยนหลักสูตรเองไม่ได้ (ถ้าต้องเปลี่ยน ใช้ "แก้ไขข้อมูล")' : ''
      if (!confirm(`ให้ "${d.registration.name || 'คนนี้'}" ลงทะเบียนใหม่?\n\nข้อมูลเดิมยังอยู่จนกว่าจะส่งฟอร์มใหม่ ระบบไม่ส่งข้อความแจ้ง ต้องแจ้งให้เปิดลิงก์ลงทะเบียนเอง${paidNote}`)) return
    }
    setSaving(true)
    try {
      await api.setRegistrationRereg(id, !rereg)
      await reload()
      t.ok(rereg ? 'ยกเลิกการให้ลงทะเบียนใหม่แล้ว' : 'เปิดให้ลงทะเบียนใหม่แล้ว'); loadHist()
    } catch (e) { t.err(e.message) } finally { setSaving(false) }
  }
  const remove = async () => {
    const r = d.registration
    const warn = [
      r.paid && '⚠ รายการนี้จ่ายเงินแล้ว — ลบแล้วสถานะจ่ายเงินหายไปด้วย (ถ้าแค่ต้องการให้กรอกใหม่ ใช้ "ให้ลงทะเบียนใหม่")',
      d.slips?.some((s) => s.status === 'verified') && '⚠ คนนี้มีสลิปที่ยืนยันแล้วในระบบ',
    ].filter(Boolean).join('\n')
    if (!confirm(`ลบทะเบียน "${r.name || r.line_user_id}" หลักสูตร ${r.course || '?'}?\n\n${warn ? warn + '\n\n' : ''}สลิป ประวัติแชท และ rich menu ไม่ถูกลบ/เปลี่ยน`)) return
    setSaving(true)
    try {
      const res = await api.deleteRegistration(id)
      if (res.tags_cleaned === false) t.err('ลบแล้ว แต่ถอด tag ไม่สำเร็จ — ตรวจ tag ที่หน้าผู้ใช้')
      else t.ok('ลบทะเบียนแล้ว')
      onSaved(); onClose()
    } catch (e) { t.err(e.message); setSaving(false) }
  }

  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="modal" style={{ maxWidth: 560 }} onClick={(e) => e.stopPropagation()}>
        <div className="row spread"><h3>รายละเอียดผู้ลงทะเบียน</h3><button className="xs" onClick={onClose}>✕</button></div>
        {!d ? <Spinner /> : (
          <>
            {edit ? (
              <div style={{ marginBottom: 8 }}>
                {[['name', 'ชื่อ-สกุล'], ['tel', 'เบอร์โทร'], ['email', 'อีเมล'], ['org', 'สังกัด'], ['job', 'ตำแหน่ง/อาชีพ'], ['course', 'หลักสูตร']].map(([k, label]) => (
                  <label key={k} className="row" style={{ gap: 8, alignItems: 'center', marginBottom: 6 }}>
                    <span className="sm" style={{ width: 90 }}>{label}</span>
                    <input value={edit[k]} style={{ flex: 1 }} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} />
                  </label>
                ))}
                <p className="muted xs">หลักสูตร: พิมพ์เช่น FC70, IC70, PC70 รุ่น 1 — ระบบแปลงเป็นรหัสมาตรฐานและติด tag ให้ใหม่ (สถานะจ่ายเงิน/สลิปไม่เปลี่ยน)</p>
                <div className="row">
                  <button className="sm primary" disabled={saving} onClick={saveEdit}>{saving && <InlineSpinner />}บันทึกข้อมูล</button>
                  <button className="sm" disabled={saving} onClick={() => setEdit(null)}>ยกเลิก</button>
                </div>
              </div>
            ) : (
              <div className="row spread" style={{ marginBottom: 4 }}>
                <span className="muted xs">ข้อมูลที่ผู้ลงทะเบียนกรอก</span>
                <button className="xs" onClick={startEdit}>✎ แก้ไขข้อมูล</button>
              </div>
            )}
            <table className="kv"><tbody>
              <tr><th>ชื่อ</th><td>{d.registration.name || '–'}</td></tr>
              <tr><th>หลักสูตร</th><td><span className="chip">{d.registration.course}</span> <span className="muted xs">{d.registration.course_raw}</span></td></tr>
              <tr><th>สังกัด</th><td>{d.registration.org || '–'}</td></tr>
              <tr><th>เบอร์ / อีเมล</th><td>{d.registration.tel || '–'} · {d.registration.email || '–'}</td></tr>
              <tr><th>ตำแหน่ง</th><td>{d.registration.job || '–'}</td></tr>
              <tr><th>REGID</th><td className="mono xs">{d.registration.reg_id || '–'}</td></tr>
              <tr><th>LINE</th><td>{d.user?.display_name || <span className="mono xs">{d.registration.line_user_id}</span>} {d.user && !d.user.is_following && <span className="chip failed">unfollow</span>}</td></tr>
              <tr><th>ลงเมื่อ</th><td className="sm">{d.registration.form_ts || '–'}</td></tr>
              <tr><th>สลิป (ฟอร์ม)</th><td>{d.registration.slip_url ? <a href={d.registration.slip_url} target="_blank" rel="noreferrer">เปิด Drive</a> : '–'}</td></tr>
            </tbody></table>

            <div className="row wrap" style={{ margin: '8px 0' }}>
              <button className={d.registration.paid ? 'sm primary' : 'sm'} onClick={() => save({ paid: !d.registration.paid })}>
                {d.registration.paid ? '✓ จ่ายแล้ว' : 'ทำเครื่องหมายจ่ายแล้ว'}
              </button>
              <button className={d.registration.approved ? 'sm primary' : 'sm'} onClick={() => save({ approved: !d.registration.approved })}>
                {d.registration.approved ? '✓ อนุมัติ' : 'อนุมัติ'}
              </button>
            </div>

            <div className="row wrap" style={{ margin: '8px 0', gap: 6 }}>
              {d.registration.line_user_id && (
                <button className="sm" disabled={saving} onClick={toggleRereg}>
                  {rereg ? 'ยกเลิกให้ลงทะเบียนใหม่' : '🔁 ให้ลงทะเบียนใหม่'}
                </button>
              )}
              <button className="sm" style={{ color: 'var(--danger)' }} disabled={saving} onClick={remove}>🗑 ลบทะเบียน</button>
              {rereg && <span className="chip">รอลงทะเบียนใหม่</span>}
            </div>

            <label className="sm">โน้ต</label>
            <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
            <button className="sm primary" onClick={() => save({ note })}>บันทึกโน้ต</button>

            {d.slips?.length > 0 && (
              <>
                <h4 className="sm" style={{ marginTop: 12 }}>สลิปในระบบ ({d.slips.length})</h4>
                <ul className="loglist">
                  {d.slips.map((s) => (
                    <li key={s.id}>
                      <span className={`chip ${s.status === 'verified' ? 'ok' : s.status === 'rejected' ? 'failed' : ''}`}>{s.status}</span>
                      {s.amount && <span>{Number(s.amount).toLocaleString()} บาท</span>}
                      {s.expected_course && <span className="muted xs">{s.expected_course}</span>}
                      <span className="muted xs">{new Date(s.created_at).toLocaleDateString('th-TH')}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
            {hist.length > 0 && (
              <>
                <h4 className="sm" style={{ marginTop: 12 }}>ประวัติการแก้ไข ({hist.length})</h4>
                <ul className="loglist">
                  {hist.map((h) => (
                    <li key={h.id} style={{ display: 'block' }}>
                      <span className="muted xs">{new Date(h.created_at).toLocaleString('th-TH')} · {h.actor || '–'}</span>
                      {Object.entries(h.result?.changes || {}).map(([k, c]) => (
                        <div key={k} className="sm">{FIELD_LABEL[k] || k}: <span className="muted">{fmtVal(c.from)}</span> → <b>{fmtVal(c.to)}</b></div>
                      ))}
                    </li>
                  ))}
                </ul>
              </>
            )}
            {d.other_registrations?.length > 0 && (
              <p className="muted xs">คอร์สอื่นของคนนี้: {d.other_registrations.map((o) => `${o.course}${o.paid ? '✓' : ''}`).join(', ')}</p>
            )}
          </>
        )}
      </div>
    </div>
  )
}

function ReconcileView({ rec, reload, onMarked }) {
  const t = useToast()
  const [busy, setBusy] = useState(false)
  if (!rec) return <Spinner />
  const T = rec.totals
  const I = rec.issues

  const markAll = async () => {
    const ids = (I.paid_not_marked || []).map((x) => x.id)
    if (!ids.length) return
    setBusy(true)
    try { const r = await api.reconcileMarkPaid(ids); t.ok(`mark จ่ายแล้ว ${r.marked} รายการ`); onMarked() }
    catch (e) { t.err(e.message) } finally { setBusy(false) }
  }

  return (
    <>
      <div className="grid stats">
        <Stat label="ลงทะเบียน" value={nf(T.registered)} />
        <Stat label="mark จ่ายแล้ว" value={nf(T.paid_marked)} sub={`ค้าง ${nf(T.registered - T.paid_marked)}`} />
        <Stat label="สลิปยืนยัน (EasySlip)" value={nf(T.slip_verified)} />
        <Stat label="ยอดเงินรับจริง" value={baht(T.revenue)} sub={`คาด ${baht(T.expected_revenue)}`} />
      </div>

      <section className="card">
        <div className="row spread"><h3>แยกตามหลักสูตร</h3><button className="xs" onClick={reload}>รีเฟรช</button></div>
        <div className="table-scroll">
          <table>
            <thead><tr><th>หลักสูตร</th><th>ลงทะเบียน</th><th>จ่ายแล้ว</th><th>สลิปยืนยัน</th><th>รับจริง</th><th>คาด</th><th>ส่วนต่าง</th></tr></thead>
            <tbody>
              {rec.by_course.map((c) => (
                <tr key={c.course}>
                  <td><b>{c.course}</b></td><td>{nf(c.registered)}</td>
                  <td>{nf(c.paid)}</td><td>{nf(c.slip_verified)}</td>
                  <td>{baht(c.revenue)}</td><td className="muted">{baht(c.expected_revenue)}</td>
                  <td style={{ color: c.revenue >= c.expected_revenue ? 'var(--primary-d)' : 'var(--danger)' }}>
                    {baht(c.revenue - c.expected_revenue)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <div className="row spread">
          <h3>🟢 จ่ายแล้ว (สลิปยืนยัน) แต่ทะเบียนยังไม่ mark — {nf(I.paid_not_marked_count)}</h3>
          {I.paid_not_marked?.length > 0 && (
            <button className="sm primary" disabled={busy} onClick={markAll}>
              {busy && <InlineSpinner />}mark จ่ายแล้วทั้งหมด
            </button>
          )}
        </div>
        <IssueTable rows={I.paid_not_marked} extra="slip_amount" />
      </section>

      <section className="card">
        <div className="row spread">
          <h3>🟠 ลงทะเบียนแล้ว ยังไม่จ่าย (ไม่มีสลิป) — {nf(I.unpaid_count)}</h3>
          {I.unpaid?.length > 0 && (
            <button className="sm" disabled={busy} onClick={async () => {
              if (!confirm(`สร้างงาน "ตามจ่าย" ${I.unpaid.length} รายการ?`)) return
              setBusy(true)
              try {
                await api.createTasksBulk({
                  title: 'ตามชำระเงิน', tag: 'จ่ายเงิน',
                  dueAt: new Date(Date.now() + 2 * 864e5).toISOString(),
                  userIds: I.unpaid.map((x) => x.line_user_id),
                })
                t.ok(`สร้างงาน ${I.unpaid.length} รายการ (ครบกำหนด 2 วัน)`)
              } catch (e) { t.err(e.message) } finally { setBusy(false) }
            }}>สร้างงานตามจ่ายทั้งหมด</button>
          )}
        </div>
        <p className="muted xs">tag `ลงทะเบียน` + คอร์ส แล้ว — หรือไปหน้า "ส่งข้อความ" เลือก tag คอร์ส เพื่อทวงชำระ</p>
        <IssueTable rows={I.unpaid} />
      </section>

      <NonFriendsCard />

      <section className="card">
        <h3>🔴 ส่งสลิปยืนยันแล้ว แต่ไม่มีทะเบียนคอร์สนั้น — {nf(I.slip_no_reg_count)}</h3>
        <p className="muted xs">คนพวกนี้จ่ายเงินแล้วแต่ยังไม่ได้กรอกฟอร์มลงทะเบียน — ติดต่อให้ลงทะเบียน</p>
        <div className="table-scroll">
          <table>
            <thead><tr><th>ชื่อ / userId</th><th>คอร์ส (จากสลิป)</th><th>ยอด</th><th>เหตุผล</th></tr></thead>
            <tbody>
              {(I.slip_no_reg || []).map((x) => (
                <tr key={x.id}>
                  <td>{x.name || <span className="mono xs">{x.line_user_id.slice(0, 12)}</span>}</td>
                  <td>{x.course || '–'}</td><td>{baht(x.amount)}</td>
                  <td className="muted sm">{x.reason}</td>
                </tr>
              ))}
              {!I.slip_no_reg?.length && <tr><td colSpan={4} className="muted">ไม่มี — ทุกสลิปตรงกับทะเบียน 👍</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
    </>
  )
}

// ลงทะเบียนแล้วแต่ไม่ได้เป็นเพื่อนกับบัญชี — ส่งข้อความ/สลับ Rich Menu ให้ไม่ได้ (เช็คกับ LINE ตรง ๆ ไม่ใช้ค่าใน DB)
function NonFriendsCard() {
  const t = useToast()
  const [d, setD] = useState(null)
  const [busy, setBusy] = useState('')

  const check = async () => {
    setBusy('check')
    try { setD(await api.nonFriends()) } catch (e) { t.err(e.message) } finally { setBusy('') }
  }
  const flag = async () => {
    if (!confirm(`ติดธง "ต้องลงทะเบียนใหม่" ให้ ${d.non_friends} คน?\n\nพอพวกเขาเปิดหน้าลงทะเบียน จะเจอหน้าให้เพิ่มเพื่อนก่อน แล้วลงทะเบียนใหม่ได้ (ข้อมูล/สถานะชำระเงินเดิมไม่ถูกลบ)`)) return
    setBusy('flag')
    try { const r = await api.flagNonFriends(); setD(r); t.ok(`ติดธงแล้ว ${r.flagged || 0} คน`) } catch (e) { t.err(e.message) } finally { setBusy('') }
  }

  return (
    <section className="card">
      <div className="row spread">
        <h3>👋 ลงทะเบียนแล้ว แต่ไม่ได้เป็นเพื่อนกับบัญชี{d ? ` — ${nf(d.non_friends)}` : ''}</h3>
        <button className="sm" disabled={!!busy} onClick={check}>{busy === 'check' && <InlineSpinner />}{d ? 'ตรวจใหม่' : 'ตรวจกับ LINE'}</button>
      </div>
      <p className="muted xs">
        คนกลุ่มนี้ระบบส่งข้อความ/สลับ Rich Menu ให้ไม่ได้ (LINE ไม่อนุญาต) — ตอนนี้หน้าลงทะเบียนบังคับให้เพิ่มเพื่อนก่อนแล้ว
        และคนที่ถูกติดธงจะได้ลงทะเบียนใหม่ทับข้อมูลเดิมหลังเพิ่มเพื่อน (ไม่ลบแถวเดิม ไม่แตะสถานะชำระเงิน)
      </p>
      {d && (
        <>
          <p className="sm">
            ผู้ลงทะเบียน {nf(d.registrants)} · เป็นเพื่อน {nf(d.friends)} · <b>ไม่ได้เป็นเพื่อน {nf(d.non_friends)}</b>
            {d.non_friends_paid > 0 && <> (จ่ายแล้ว {nf(d.non_friends_paid)})</>}
            {d.unknown > 0 && <> · เช็คไม่ได้ {nf(d.unknown)}</>}
          </p>
          {d.non_friends === 0 ? <p className="muted sm">ไม่มี — ทุกคนที่ลงทะเบียนเป็นเพื่อนอยู่ 👍</p> : (
            <>
              <div className="table-scroll">
                <table>
                  <thead><tr><th>ชื่อ</th><th>หลักสูตร</th><th>เบอร์</th><th>สังกัด</th><th>จ่ายแล้ว</th></tr></thead>
                  <tbody>
                    {(d.items || []).map((r) => (
                      <tr key={r.userId}>
                        <td>{r.name || <span className="mono xs">{r.userId.slice(0, 10)}</span>}</td>
                        <td><span className="chip">{r.course}</span></td>
                        <td className="sm">{r.tel || '–'}</td>
                        <td className="sm ellipsis" style={{ maxWidth: 160 }}>{r.org || '–'}</td>
                        <td>{r.paid ? '✅' : '–'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <button className="primary sm" style={{ marginTop: 8 }} disabled={!!busy} onClick={flag}>
                {busy === 'flag' && <InlineSpinner />}ติดธง "ต้องลงทะเบียนใหม่" ทั้ง {nf(d.non_friends)} คน
              </button>
            </>
          )}
        </>
      )}
    </section>
  )
}

function IssueTable({ rows, extra }) {
  if (!rows?.length) return <p className="muted sm">ไม่มี 👍</p>
  return (
    <div className="table-scroll">
      <table>
        <thead><tr><th>ชื่อ</th><th>หลักสูตร</th><th>เบอร์</th><th>สังกัด</th>{extra && <th>สลิป</th>}</tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{r.name || <span className="mono xs">{(r.line_user_id || '').slice(0, 10)}</span>}</td>
              <td><span className="chip">{r.course}</span></td>
              <td className="sm">{r.tel || '–'}</td>
              <td className="sm ellipsis" style={{ maxWidth: 160 }}>{r.org || '–'}</td>
              {extra && <td>{baht(r[extra])}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
