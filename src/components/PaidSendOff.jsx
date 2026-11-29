// ระบบยกเลิกการส่งข้อความ LINE แบบเสียโควต้าแล้ว (ดู api/_lib/line.py)
export default function PaidSendOff({ children }) {
  return (
    <section className="card" role="alert" style={{ borderColor: 'var(--warn)' }}>
      <b>⚠️ ยกเลิกการส่งแบบเสียโควต้าแล้ว</b> (push / multicast / broadcast / narrowcast)
      <div className="muted xs">{children}</div>
    </section>
  )
}
