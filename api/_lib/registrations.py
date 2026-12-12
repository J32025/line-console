"""ทะเบียนผู้ลงทะเบียนเรียน: ตรรกะที่ไม่ผูกกับ HTTP (แยกจาก core.py เพื่อให้เทสต์ได้)

- _norm_course / _course_base: แปลงข้อความหลักสูตรเป็นรหัสมาตรฐาน
- _reconcile_data: กระทบยอดทะเบียน vs สลิปที่ยืนยัน vs สถานะจ่าย
- diff_fields: หาว่าแก้อะไรบ้าง (ใช้บันทึกประวัติการแก้ไข)
- find_duplicate_groups: หาคนเดียวที่ลงทะเบียนด้วยหลายบัญชี LINE
- order_param: แปลงชื่อคอลัมน์ที่ผู้ใช้เลือกเรียงเป็นพารามิเตอร์ order ของ PostgREST (whitelist)
ห้าม import จาก core.py (core import ไฟล์นี้ — จะวนกัน)
"""
import csv
import datetime as dt
import io
import re
import zipfile
from xml.sax.saxutils import escape as _xml_escape

from _lib import supa


# ---------------------------------------------------------------- หลักสูตร
def _norm_course(raw: str) -> str | None:
    s = (raw or "").strip()
    if not s:
        return None
    su = s.upper().replace(" ", "")
    base = next((c for c in ("FC", "IC", "PC", "AC") if su.startswith(c)), None)
    if not base:
        return s[:24]
    code = base + "70"
    if any(x in s for x in ("รุ่น 2", "รุ่น2", "รุ่น๒", "รุ่นที่2", "รุ่นที่ 2")):
        return code + "-2"
    if any(x in s for x in ("รุ่น 1", "รุ่น1", "รุ่น๑", "รุ่นที่1", "รุ่นที่ 1")):
        return code + "-1"
    return code


_REG_PRICES_DEFAULT = {"FC": 1799, "IC": 2299, "PC": 1299}


def _course_base(course: str) -> str:
    """ตัดตัวเลข/รุ่นออก เหลือแค่รหัสหลักสูตรฐาน — FC70->FC, PC70-2->PC, VIP->VIP"""
    m = re.match(r"[A-Za-zก-๙]+", course or "")
    return (m.group(0).upper() if m else (course or "?"))


# ---------------------------------------------------------------- รายได้จากสลิปจริง
def slip_revenue(slips: list[dict], regs: list[dict]) -> dict:
    """รายได้ = ผลรวมยอดบนสลิปที่ verified (ไม่คิดจากราคาตั้ง) · สลิป new/review นับแยกเป็นรอตรวจ
    หลักสูตรเอาจากสลิปก่อน ถ้าไม่มีใช้ทะเบียนของคนนั้น (เฉพาะเมื่อมีหลักสูตรเดียว)"""
    bases: dict[str, set] = {}
    for r in regs:
        if r.get("line_user_id") and r.get("course"):
            bases.setdefault(r["line_user_id"], set()).add(_course_base(r["course"]))

    rows: dict[str, dict] = {}
    total = pending_total = 0.0
    verified = no_amount = pending = 0
    per_user: dict[str, int] = {}
    for s in slips:
        amt = float(s.get("amount") or 0)
        if s.get("status") in ("new", "review"):
            pending += 1
            pending_total += amt
            continue
        if s.get("status") != "verified":
            continue
        verified += 1
        uid = s.get("line_user_id")
        per_user[uid] = per_user.get(uid, 0) + 1
        if s.get("amount") is None:
            no_amount += 1
        total += amt
        known = bases.get(uid) or set()
        if s.get("expected_course"):
            key = _course_base(s["expected_course"])
        else:
            key = next(iter(known)) if len(known) == 1 else "ไม่ระบุ"
        g = rows.setdefault(key, {"course": key, "slips": 0, "revenue": 0.0})
        g["slips"] += 1
        g["revenue"] += amt

    for g in rows.values():
        g["revenue"] = round(g["revenue"], 2)
    paid_users = {r["line_user_id"] for r in regs if r.get("paid") and r.get("line_user_id")}
    return {
        "total_revenue": round(total, 2), "slips": verified, "people": len(per_user),
        "by_course": sorted(rows.values(), key=lambda x: -x["revenue"]),
        "no_amount": no_amount,
        "multi_slip_people": sum(1 for n in per_user.values() if n > 1),
        "paid_without_slip": len(paid_users - set(per_user)),
        "pending": pending, "pending_total": round(pending_total, 2),
    }


# ---------------------------------------------------------------- กระทบยอด
async def _reconcile_data() -> dict:
    """กระทบยอด: ทะเบียน vs สลิปที่ยืนยัน vs สถานะจ่าย"""
    regs = await supa.select_all("registrations", params={
        "select": "id,line_user_id,course,course_raw,name,tel,org,paid,created_at"})
    slips = await supa.select_all("slips", params={
        "select": "id,line_user_id,expected_course,amount,created_at", "status": "eq.verified"})
    accts = await supa.select("payment_accounts", params={"select": "course,price,full_price"})

    def _price(course):
        base = (course or "")[:2].upper()
        for a in accts:
            if str(a.get("course") or "").upper().startswith(base):
                return float(a.get("price") or 0)
        return 0.0

    slips_by_uid: dict[str, list] = {}
    for s in slips:
        slips_by_uid.setdefault(s["line_user_id"], []).append(s)

    def _slip_for(uid, course):
        base = (course or "")[:2].upper()
        for s in slips_by_uid.get(uid, []):
            if base and str(s.get("expected_course") or "").upper().startswith(base) and not s.get("_used"):
                return s
        return None

    course_map: dict[str, dict] = {}
    unpaid, paid_not_marked = [], []
    for r in regs:
        c = r.get("course") or "?"
        cm = course_map.setdefault(c, {"course": c, "registered": 0, "paid": 0,
                                       "slip_verified": 0, "revenue": 0.0, "unpaid": 0})
        cm["registered"] += 1
        s = _slip_for(r["line_user_id"], c)
        if s:
            s["_used"] = True
            cm["slip_verified"] += 1
            cm["revenue"] += float(s.get("amount") or 0)
        if r.get("paid"):
            cm["paid"] += 1
        else:
            cm["unpaid"] += 1
            item = {"id": r["id"], "line_user_id": r["line_user_id"], "name": r.get("name"),
                    "tel": r.get("tel"), "org": r.get("org"), "course": c}
            if s:
                item["slip_amount"] = s.get("amount")
                item["slip_date"] = s.get("created_at")
                paid_not_marked.append(item)
            else:
                unpaid.append(item)

    reg_keys = {(r["line_user_id"], (r.get("course") or "")[:2].upper()) for r in regs}
    slip_no_reg = []
    for s in slips:
        base = str(s.get("expected_course") or "").upper()[:2]
        if not base:
            slip_no_reg.append({"id": s["id"], "line_user_id": s["line_user_id"],
                                "amount": s.get("amount"), "created_at": s.get("created_at"),
                                "reason": "สลิปไม่ระบุคอร์ส"})
        elif (s["line_user_id"], base) not in reg_keys:
            slip_no_reg.append({"id": s["id"], "line_user_id": s["line_user_id"],
                                "amount": s.get("amount"), "created_at": s.get("created_at"),
                                "course": s.get("expected_course"), "reason": "ไม่มีทะเบียนคอร์สนี้"})

    # แนบชื่อ user ให้ slip_no_reg
    uids = list({x["line_user_id"] for x in slip_no_reg})
    if uids:
        for i in range(0, len(uids), 60):
            names = {u["line_user_id"]: u.get("display_name") for u in await supa.select("line_users", params={
                "select": "line_user_id,display_name", "line_user_id": f"in.({','.join(uids[i:i+60])})", "limit": "200"})}
            for x in slip_no_reg:
                if x["line_user_id"] in names:
                    x["name"] = names[x["line_user_id"]]

    for cm in course_map.values():
        cm["expected_revenue"] = round(_price(cm["course"]) * cm["registered"])
        cm["revenue"] = round(cm["revenue"])

    return {
        "by_course": sorted(course_map.values(), key=lambda x: -x["registered"]),
        "totals": {
            "registered": len(regs),
            "paid_marked": sum(1 for r in regs if r.get("paid")),
            "slip_verified": len(slips),
            "revenue": round(sum(float(s.get("amount") or 0) for s in slips)),
            "expected_revenue": round(sum(_price(r.get("course")) for r in regs)),
        },
        "issues": {
            "unpaid": unpaid[:300], "unpaid_count": len(unpaid),
            "paid_not_marked": paid_not_marked[:300], "paid_not_marked_count": len(paid_not_marked),
            "slip_no_reg": slip_no_reg[:300], "slip_no_reg_count": len(slip_no_reg),
        },
    }


# ---------------------------------------------------------------- ประวัติการแก้ไข
# ช่องที่ผู้ดูแลแก้ได้ผ่าน PATCH /api/registrations/{id} และจะถูกบันทึกลง operations (action = registration.update)
AUDITED_FIELDS = ("name", "tel", "email", "org", "job", "course", "course_raw", "paid", "approved", "note")


def diff_fields(old: dict, patch: dict, keys=AUDITED_FIELDS) -> dict:
    """คืน {ช่อง: {"from": ค่าเดิม, "to": ค่าใหม่}} เฉพาะช่องที่เปลี่ยนจริง (None กับ "" ถือว่าเท่ากัน)"""
    out = {}
    for k in keys:
        if k not in patch:
            continue
        a, b = old.get(k), patch.get(k)
        if (a in (None, "")) and (b in (None, "")):
            continue
        if a != b:
            out[k] = {"from": a, "to": b}
    return out


# ---------------------------------------------------------------- เรียงลำดับรายชื่อ
_SORTABLE = {"name", "course", "org", "tel", "paid", "created_at", "email"}


def order_param(sort: str = "", direction: str = "") -> str:
    """ค่า order ของ PostgREST จากคอลัมน์ที่เลือก (ไม่อยู่ใน whitelist = เรียงตามวันที่ลงทะเบียนล่าสุด)
    เสมอใส่ id เป็นตัวตัดสิน เพื่อให้หน้าถัดไป (offset) ไม่ซ้ำ/ตกหล่นเมื่อค่าที่เรียงเท่ากัน"""
    if sort not in _SORTABLE:
        return "created_at.desc,id.desc"
    d = "desc" if direction == "desc" else "asc"
    nulls = "nullslast"
    return f"{sort}.{d}.{nulls},id.{d}"


# ---------------------------------------------------------------- ตรวจข้อมูลซ้ำ
def norm_tel(tel) -> str | None:
    """เบอร์โทรเทียบกันได้: เหลือแต่ตัวเลข, +66/66 นำหน้า -> 0, ต้องยาว >= 9 หลัก ไม่งั้นถือว่าใช้เทียบไม่ได้"""
    d = re.sub(r"\D", "", str(tel or ""))
    if d.startswith("66") and len(d) >= 11:
        d = "0" + d[2:]
    return d if len(d) >= 9 else None


def norm_email(email) -> str | None:
    e = str(email or "").strip().lower()
    return e if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e) else None


def find_duplicate_groups(regs: list[dict]) -> list[dict]:
    """จัดกลุ่มบัญชี LINE ที่น่าจะเป็นคนเดียวกัน: เบอร์โทรหรืออีเมลตรงกัน (เชื่อมต่อกันเป็นทอด เช่น A-B เบอร์เดียวกัน B-C อีเมลเดียวกัน)
    นับเฉพาะกลุ่มที่มี line_user_id ต่างกันตั้งแต่ 2 บัญชีขึ้นไป — คนเดียวกันลงหลายหลักสูตรด้วยบัญชีเดียวไม่ใช่ข้อมูลซ้ำ
    คืน [{"reasons": ["tel"|"email"], "members": [{line_user_id, name, regs:[{id,course,paid}]}], "conflict": bool}]
    conflict = มีหลักสูตรซ้ำกันข้ามบัญชี รวมบัญชีตรง ๆ ไม่ได้ (ชนดัชนี unique line_user_id+course)"""
    parent: dict[str, str] = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    keys: dict[tuple[str, str], str] = {}      # (kind, value) -> uid แรกที่พบ
    uid_reasons: dict[str, set] = {}
    people: dict[str, dict] = {}
    for r in regs:
        uid = r.get("line_user_id")
        if not uid:
            continue
        find(uid)
        p = people.setdefault(uid, {"line_user_id": uid, "name": r.get("name"), "regs": []})
        p["name"] = p["name"] or r.get("name")
        p["regs"].append({"id": r.get("id"), "course": r.get("course"), "paid": bool(r.get("paid"))})
        for kind, val in (("tel", norm_tel(r.get("tel"))), ("email", norm_email(r.get("email")))):
            if not val:
                continue
            first = keys.setdefault((kind, val), uid)
            if first != uid:
                union(first, uid)
                uid_reasons.setdefault(first, set()).add(kind)
                uid_reasons.setdefault(uid, set()).add(kind)

    groups: dict[str, list[str]] = {}
    for uid in people:
        groups.setdefault(find(uid), []).append(uid)
    out = []
    for uids in groups.values():
        if len(uids) < 2:
            continue
        members = [people[u] for u in sorted(uids)]
        courses = [x["course"] for m in members for x in m["regs"] if x["course"]]
        out.append({
            "reasons": sorted(set().union(*(uid_reasons.get(u, set()) for u in uids))),
            "members": members,
            "conflict": len(courses) != len(set(courses)),
        })
    out.sort(key=lambda g: (-len(g["members"]), g["members"][0]["line_user_id"]))
    return out


# ---------------------------------------------------------------- ส่งออกรายชื่อ (CSV / Excel)
EXPORT_COLS = [("name", "ชื่อ-สกุล"), ("tel", "เบอร์โทร"), ("email", "อีเมล"), ("org", "สังกัด"), ("job", "ตำแหน่ง"),
               ("course", "หลักสูตร"), ("course_raw", "หลักสูตร (ที่กรอก)"), ("paid", "จ่ายแล้ว"), ("approved", "อนุมัติ"),
               ("note", "โน้ต"), ("line_user_id", "LINE userId"), ("created_at", "ลงทะเบียนเมื่อ")]


_TH_TZ = dt.timezone(dt.timedelta(hours=7))


def th_time(v) -> str:
    """เวลา ISO จากฐานข้อมูล (UTC) -> 'YYYY-MM-DD HH:MM:SS' เวลาไทย"""
    if not v:
        return ""
    try:
        t = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return str(v)[:19].replace("T", " ")
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    return t.astimezone(_TH_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _export_cell(key: str, v) -> str:
    """ค่าเซลล์เป็นข้อความล้วน · กัน formula injection (ค่าที่ขึ้นต้น = + - @ จะถูก Excel รันเป็นสูตร)"""
    if key in ("paid", "approved"):
        return "ใช่" if v else ""
    if v is None:
        return ""
    t = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(v))
    if key == "created_at":
        return th_time(t)
    return "'" + t if t[:1] in ("=", "+", "-", "@", "\t", "\r") else t


def export_rows(regs: list[dict], cols=EXPORT_COLS) -> list[list[str]]:
    return [[_export_cell(k, r.get(k)) for k, _ in cols] for r in regs]


def build_csv(regs: list[dict], cols=EXPORT_COLS) -> bytes:
    """UTF-8 มี BOM เพื่อให้ Excel อ่านภาษาไทยถูก"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow([h for _, h in cols])
    w.writerows(export_rows(regs, cols))
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _col_letter(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def build_xlsx(regs: list[dict], sheet: str = "ผู้ลงทะเบียน", cols=EXPORT_COLS, col_widths=None) -> bytes:
    """สร้างไฟล์ .xlsx แบบมินิมอลด้วย zipfile (ไม่พึ่งไลบรารีเพิ่ม) · ทุกเซลล์เป็นข้อความ เบอร์ 0 นำหน้าจึงไม่หาย"""
    rows = [[h for _, h in cols]] + export_rows(regs, cols)
    xml_rows = []
    for ri, row in enumerate(rows, 1):
        cells = "".join(
            f'<c r="{_col_letter(ci)}{ri}" t="inlineStr"{" s=\"1\"" if ri == 1 else ""}><is><t xml:space="preserve">{_xml_escape(v)}</t></is></c>'
            for ci, v in enumerate(row))
        xml_rows.append(f'<row r="{ri}">{cells}</row>')
    widths = "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
                     for i, w in enumerate(col_widths or [24, 14, 26, 30, 20, 11, 18, 9, 9, 24, 36, 20], 1))
    sheet_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                 '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                 f'<cols>{widths}</cols><sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="{_xml_escape(sheet)}" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/><xf numFmtId="49" fontId="1" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
        "xl/worksheets/sheet1.xml": sheet_xml,
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


# ---------------------------------------------------------------- สรุปสลิปแบบละเอียด
SLIP_STATUS_TH = {"new": "ใหม่", "review": "ต้องตรวจเอง", "verified": "ผ่าน", "rejected": "ไม่ผ่าน"}
SLIP_COLS = [("sent_at", "ส่งสลิปเมื่อ"), ("slip_date", "วันโอนบนสลิป"), ("name", "ชื่อ (ทะเบียน)"),
             ("line_name", "ชื่อ LINE"), ("tel", "เบอร์โทร"), ("org", "สังกัด"), ("courses", "หลักสูตรที่ลงทะเบียน"),
             ("course", "หลักสูตรบนสลิป"), ("amount", "ยอด"), ("bank", "ธนาคาร"), ("status_th", "สถานะสลิป"),
             ("paid_th", "ทะเบียนจ่ายแล้ว"), ("menu", "Rich Menu ตอนนี้"), ("menu_checked_at", "เช็กเมนูเมื่อ"),
             ("following_th", "ติดตามอยู่"), ("user_slips", "จำนวนสลิปของคนนี้"), ("ref", "เลขอ้างอิง"),
             ("auto_note", "หมายเหตุระบบ"), ("note", "หมายเหตุแอดมิน"), ("reviewed_at", "ตรวจเมื่อ"),
             ("line_user_id", "LINE userId")]
SLIP_WIDTHS = [20, 18, 24, 22, 14, 24, 14, 12, 10, 14, 14, 10, 22, 20, 10, 8, 26, 34, 24, 20, 36]


def slip_summary_rows(slips: list[dict], users: list[dict], regs: list[dict], menu_names: dict) -> list[dict]:
    """หนึ่งแถวต่อหนึ่งสลิป พร้อมข้อมูลคนโอน ทะเบียน และเมนูที่ถืออยู่ (ใหม่สุดก่อน)"""
    umap = {u["line_user_id"]: u for u in users}
    rmap: dict[str, list] = {}
    for r in regs:
        rmap.setdefault(r.get("line_user_id"), []).append(r)
    count: dict[str, int] = {}
    for s in slips:
        count[s.get("line_user_id")] = count.get(s.get("line_user_id"), 0) + 1

    out = []
    for s in sorted(slips, key=lambda x: (str(x.get("created_at") or ""), x.get("id") or 0), reverse=True):
        uid = s.get("line_user_id")
        u, mine = umap.get(uid) or {}, rmap.get(uid) or []
        rid = u.get("current_rich_menu_id")
        following = u.get("is_following")
        out.append({
            "id": s.get("id"), "line_user_id": uid, "sent_at": th_time(s.get("created_at")),
            "slip_date": s.get("slip_date"), "amount": s.get("amount"), "bank": s.get("bank"), "ref": s.get("ref"),
            "status": s.get("status"), "status_th": SLIP_STATUS_TH.get(s.get("status"), s.get("status")),
            "course": s.get("expected_course"), "auto_note": s.get("auto_note"), "note": s.get("note"),
            "reviewed_at": th_time(s.get("reviewed_at")), "media_url": s.get("media_url"),
            "name": next((r["name"] for r in mine if r.get("name")), None),
            "tel": next((r["tel"] for r in mine if r.get("tel")), None),
            "org": next((r["org"] for r in mine if r.get("org")), None),
            "courses": ", ".join(sorted({r["course"] for r in mine if r.get("course")})),
            "paid_th": ("ใช่" if any(r.get("paid") for r in mine) else "ยัง") if mine else "ไม่มีทะเบียน",
            "line_name": u.get("display_name"),
            "menu": (menu_names.get(rid) or rid) if rid else "ไม่มีเมนูเฉพาะ",
            "menu_checked_at": th_time(u.get("rich_menu_checked_at")),
            "following_th": "ใช่" if following else ("ไม่" if following is False else ""),
            "user_slips": count.get(uid, 0),
        })
    return out
