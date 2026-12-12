"""ทดสอบตรรกะทะเบียนผู้ลงทะเบียน — รัน: py -3 -m pytest tests -q"""
import asyncio

import pytest

from _lib import registrations as R
from _lib import supa


# ---------------------------------------------------------------- หลักสูตร
@pytest.mark.parametrize("raw,expected", [
    ("FC", "FC70"), ("fc 70", "FC70"), ("IC70", "IC70"), ("PC", "PC70"),
    ("PC รุ่น 1", "PC70-1"), ("PC70 รุ่นที่ 2", "PC70-2"), ("PC รุ่น2", "PC70-2"), ("PC รุ่น๒", "PC70-2"),
    ("AC", "AC70"),
    ("VIP", "VIP"),                      # ไม่ใช่ FC/IC/PC/AC: คงข้อความเดิม
    ("", None), ("   ", None), (None, None),
])
def test_norm_course(raw, expected):
    assert R._norm_course(raw) == expected


def test_norm_course_truncates_unknown_to_24():
    assert len(R._norm_course("X" * 100)) == 24


@pytest.mark.parametrize("course,base", [("FC70", "FC"), ("PC70-2", "PC"), ("VIP", "VIP"), ("", "?"), (None, "?")])
def test_course_base(course, base):
    assert R._course_base(course) == base


# ---------------------------------------------------------------- ประวัติการแก้ไข
def test_diff_fields_only_changed():
    old = {"name": "สมชาย", "tel": "081", "org": None, "paid": False}
    assert R.diff_fields(old, {"name": "สมชาย", "tel": "082", "org": "", "paid": True, "note": "x"}) == {
        "tel": {"from": "081", "to": "082"},
        "paid": {"from": False, "to": True},
        "note": {"from": None, "to": "x"},
    }


def test_diff_fields_none_equals_empty_and_ignores_unknown_keys():
    assert R.diff_fields({"org": None}, {"org": "", "updated_at": "now", "evil": 1}) == {}


# ---------------------------------------------------------------- เรียงลำดับ
def test_order_param_whitelist_and_tiebreak():
    assert R.order_param("name", "asc") == "name.asc.nullslast,id.asc"
    assert R.order_param("paid", "desc") == "paid.desc.nullslast,id.desc"
    assert R.order_param("", "") == "created_at.desc,id.desc"


def test_order_param_rejects_injection():
    assert R.order_param("name;drop table registrations", "asc") == "created_at.desc,id.desc"
    assert R.order_param("line_user_id", "asc") == "created_at.desc,id.desc"   # ไม่อยู่ใน whitelist


# ---------------------------------------------------------------- เบอร์/อีเมล
@pytest.mark.parametrize("tel,expected", [
    ("081-234-5678", "0812345678"), ("+66 81 234 5678", "0812345678"), ("66812345678", "0812345678"),
    ("0812345678", "0812345678"), ("12345", None), ("", None), (None, None), ("-", None),
])
def test_norm_tel(tel, expected):
    assert R.norm_tel(tel) == expected


def test_norm_email():
    assert R.norm_email("  A@B.com ") == "a@b.com"
    assert R.norm_email("not-an-email") is None
    assert R.norm_email(None) is None


# ---------------------------------------------------------------- ข้อมูลซ้ำ
def reg(id_, uid, name="x", tel=None, email=None, course="FC70", paid=False):
    return {"id": id_, "line_user_id": uid, "name": name, "tel": tel, "email": email, "course": course, "paid": paid}


def test_duplicates_same_tel_different_accounts():
    g = R.find_duplicate_groups([
        reg(1, "Ua", tel="081-111-1111", course="FC70"),
        reg(2, "Ub", tel="0811111111", course="IC70"),
        reg(3, "Uc", tel="0899999999"),
    ])
    assert len(g) == 1
    assert [m["line_user_id"] for m in g[0]["members"]] == ["Ua", "Ub"]
    assert g[0]["reasons"] == ["tel"] and g[0]["conflict"] is False


def test_duplicates_same_account_multiple_courses_is_not_duplicate():
    assert R.find_duplicate_groups([reg(1, "Ua", tel="0811111111", course="FC70"), reg(2, "Ua", tel="0811111111", course="IC70")]) == []


def test_duplicates_chain_through_tel_and_email():
    g = R.find_duplicate_groups([
        reg(1, "Ua", tel="0811111111"),
        reg(2, "Ub", tel="0811111111", email="p@x.com", course="IC70"),
        reg(3, "Uc", email="P@X.com", course="PC70"),
    ])
    assert len(g) == 1 and len(g[0]["members"]) == 3
    assert g[0]["reasons"] == ["email", "tel"]


def test_duplicates_conflict_when_same_course_in_both_accounts():
    g = R.find_duplicate_groups([reg(1, "Ua", tel="0811111111", course="FC70"), reg(2, "Ub", tel="0811111111", course="FC70")])
    assert g[0]["conflict"] is True


def test_duplicates_ignore_short_or_missing_keys():
    assert R.find_duplicate_groups([reg(1, "Ua", tel="123"), reg(2, "Ub", tel="123"), reg(3, "Uc"), reg(4, "Ud")]) == []


# ---------------------------------------------------------------- กระทบยอด (เกี่ยวกับเงิน)
class FakeSupa:
    def __init__(self, regs, slips, accts, users=()):
        self.regs, self.slips, self.accts, self.users = regs, slips, accts, list(users)

    async def select_all(self, table, params=None, **kw):
        return {"registrations": self.regs, "slips": self.slips}[table]

    async def select(self, table, params=None, **kw):
        return {"payment_accounts": self.accts, "line_users": self.users}[table]


def run_reconcile(monkeypatch, regs, slips, accts=({"course": "FC", "price": 1499}, {"course": "IC", "price": 1999})):
    fake = FakeSupa(regs, slips, list(accts))
    monkeypatch.setattr(supa, "select_all", fake.select_all)
    monkeypatch.setattr(supa, "select", fake.select)
    return asyncio.run(R._reconcile_data())


def slip(id_, uid, course, amount):
    return {"id": id_, "line_user_id": uid, "expected_course": course, "amount": amount, "created_at": "2026-11-01"}


def test_reconcile_paid_and_slip_matching(monkeypatch):
    out = run_reconcile(monkeypatch,
        regs=[reg(1, "Ua", course="FC70", paid=True), reg(2, "Ub", course="FC70"), reg(3, "Uc", course="IC70")],
        slips=[slip(10, "Ua", "FC70", 1499), slip(11, "Ub", "FC70", 1499)])
    t = out["totals"]
    assert t["registered"] == 3 and t["paid_marked"] == 1 and t["slip_verified"] == 2
    assert t["revenue"] == 2998 and t["expected_revenue"] == 1499 * 2 + 1999
    # Ub: มีสลิปยืนยันแต่ทะเบียนยังไม่ mark จ่าย · Uc: ไม่มีสลิป ยังไม่จ่าย
    assert [x["line_user_id"] for x in out["issues"]["paid_not_marked"]] == ["Ub"]
    assert [x["line_user_id"] for x in out["issues"]["unpaid"]] == ["Uc"]
    assert out["issues"]["slip_no_reg_count"] == 0


def test_reconcile_slip_without_registration(monkeypatch):
    out = run_reconcile(monkeypatch, regs=[reg(1, "Ua", course="FC70", paid=True)],
                        slips=[slip(10, "Ua", "FC70", 1499), slip(11, "Ux", "IC70", 1999), slip(12, "Uy", None, 500)])
    reasons = {x["line_user_id"]: x["reason"] for x in out["issues"]["slip_no_reg"]}
    assert reasons == {"Ux": "ไม่มีทะเบียนคอร์สนี้", "Uy": "สลิปไม่ระบุคอร์ส"}


def test_reconcile_one_slip_counts_once(monkeypatch):
    # คนเดียวลงคอร์สเดียวกันสองแถว (ข้อมูลซ้ำ) มีสลิปใบเดียว — สลิปต้องไม่ถูกนับซ้ำ
    out = run_reconcile(monkeypatch, regs=[reg(1, "Ua", course="FC70-1"), reg(2, "Ua", course="FC70-2")],
                        slips=[slip(10, "Ua", "FC70", 1499)])
    assert out["by_course"][0]["slip_verified"] + out["by_course"][1]["slip_verified"] == 1


def test_reconcile_unknown_price_is_zero(monkeypatch):
    out = run_reconcile(monkeypatch, regs=[reg(1, "Ua", course="VIP")], slips=[], accts=[])
    assert out["totals"]["expected_revenue"] == 0


# ---------------------------------------------------------------- รายได้จากสลิปจริง
def _s(uid, amount, course=None, status="verified"):
    return {"line_user_id": uid, "amount": amount, "expected_course": course, "status": status}


def test_slip_revenue_uses_slip_amounts_not_prices():
    out = R.slip_revenue(
        [_s("Ua", 999, "PC70"), _s("Ub", "1499.00", "FC70-1"), _s("Ux", 500), _s("Uc", 1999, "IC70", "review"),
         _s("Ud", 1999, "IC70", "rejected")],
        [reg(1, "Ua", course="PC70", paid=True), reg(2, "Ub", course="FC70", paid=True)])
    assert out["total_revenue"] == 2998 and out["slips"] == 3 and out["people"] == 3
    assert {r["course"]: r["revenue"] for r in out["by_course"]} == {"FC": 1499, "PC": 999, "ไม่ระบุ": 500}
    assert out["pending"] == 1 and out["pending_total"] == 1999


def test_slip_revenue_course_from_registration_and_warnings():
    out = R.slip_revenue(
        [_s("Ua", 1299), _s("Ua", None), _s("Ub", 100)],
        [reg(1, "Ua", course="PC70"), reg(2, "Ub", course="FC70"), reg(3, "Ub", course="IC70"),
         reg(4, "Uz", course="FC70", paid=True)])
    assert {r["course"]: r["slips"] for r in out["by_course"]} == {"PC": 2, "ไม่ระบุ": 1}
    assert out["no_amount"] == 1 and out["multi_slip_people"] == 1 and out["paid_without_slip"] == 1


# ---------------------------------------------------------------- ส่งออก CSV / Excel
def test_export_csv_bom_thai_and_formula_guard():
    body = R.build_csv([{"name": "สมชาย", "tel": "0811111111", "org": "=HYPERLINK(\"x\")", "paid": True,
                         "created_at": "2026-11-01T03:04:05+00:00", "course": "FC70"}]).decode("utf-8")
    assert body.startswith("\ufeff") and "ชื่อ-สกุล" in body.splitlines()[0]
    line = body.splitlines()[1]
    assert line.startswith("สมชาย,0811111111,") and "'=HYPERLINK" in line and "ใช่" in line and "2026-11-01 10:04:05" in line


def test_export_xlsx_is_valid_zip_and_keeps_leading_zero():
    import io
    import zipfile
    raw = R.build_xlsx([{"name": "A & B <x>", "tel": "0811111111"}])
    z = zipfile.ZipFile(io.BytesIO(raw))
    assert z.testzip() is None and "xl/worksheets/sheet1.xml" in z.namelist()
    sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert "0811111111" in sheet and "A &amp; B &lt;x&gt;" in sheet and "ชื่อ-สกุล" in sheet


def test_slip_summary_rows_join_person_menu_and_thai_time():
    slips = [{"id": 1, "line_user_id": "Ua", "status": "verified", "amount": 1299, "created_at": "2026-12-01T18:30:00+00:00"},
             {"id": 2, "line_user_id": "Ub", "status": "review", "created_at": "2026-12-03T01:00:00+00:00"}]
    rows = R.slip_summary_rows(
        slips, [{"line_user_id": "Ua", "display_name": "A", "current_rich_menu_id": "rm1", "is_following": True}],
        [reg(1, "Ua", course="PC70", paid=True, name="สมชาย", tel="0811111111")], {"rm1": "PRETEST_70"})
    assert [r["id"] for r in rows] == [2, 1]
    a = rows[1]
    assert a["sent_at"] == "2026-12-02 01:30:00" and a["menu"] == "PRETEST_70" and a["paid_th"] == "ใช่"
    assert a["name"] == "สมชาย" and a["courses"] == "PC70" and a["user_slips"] == 1
    assert rows[0]["menu"] == "ไม่มีเมนูเฉพาะ" and rows[0]["paid_th"] == "ไม่มีทะเบียน"
    assert R.build_xlsx(rows, "สรุป", R.SLIP_COLS, R.SLIP_WIDTHS)[:2] == b"PK" and len(R.SLIP_COLS) == len(R.SLIP_WIDTHS)
