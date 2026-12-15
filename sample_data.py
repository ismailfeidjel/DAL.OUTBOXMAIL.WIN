"""
بيانات تجريبية تُضاف عند أول تشغيل (SEED_SAMPLE في config.py).
"""

import os
from datetime import date, timedelta

import paths
from database import db, get_setting, set_setting
from paths import full_path, safe_name
from repository import add_dept, add_sender, create_mail, get_mail


SAMPLE_SENDERS = [("وزارة المالية", "وزارة"), ("وزارة التجارة", "وزارة"),
                  ("وزارة الداخلية", "وزارة"), ("مديرية التخطيط", "مديريات"),
                  ("مديرية الأمن", "مديريات"), ("بلدية الجزائر", "بلديات"),
                  ("الصندوق الوطني للتأمينات", "مؤسسات"), ("شركة الاتصالات", "مؤسسات"),
                  ("دائرة المركز", "دوائر"), ("ولاية الجزائر", "ولايات")]
SAMPLE_DEPTS = ["الأمانة العامة", "مصلحة المستخدمين", "مصلحة المالية والمحاسبة",
                "مصلحة الوسائل العامة", "مصلحة التكوين"]
# (قبل كم يوم، مرسل إليه، مصلحة، موضوع، أهمية، رد، أجل بالأيام من اليوم، رقم الرد، صفحات، ملف مفقود)
SAMPLE_MAILS = [
    (2, 0, 0, "طلب بيانات الميزانية التقديرية", "مستعجل", "need", 5, "", 6, False),
    (4, 3, 1, "دعوة لحضور اجتماع التنسيق السنوي", "عادي", "none", 0, "", 3, False),
    (6, 5, 2, "إشعار بتسوية المستحقات المالية", "عادي", "need", 14, "", 4, False),
    (10, 1, 0, "تقرير نشاط الثلاثي الثالث", "عادي", "done", 0, "88", 12, False),
    (13, 4, 3, "قائمة الأشخاص المخول لهم بدخول المقر", "سري", "none", 0, "", 2, False),
    (18, 0, 2, "كشف الرواتب الشهري", "عادي", "none", 0, "", 8, True),
    (25, 2, 0, "تعليمة حول تنظيم الدوام في الأعياد", "مستعجل", "need", -3, "", 2, False),
    (33, 6, 2, "استدعاء لدفع الاشتراكات", "عادي", "done", 0, "81", 5, False),
    (41, 7, 4, "عرض خدمات الاتصال المؤسساتي", "عادي", "none", 0, "", 7, False),
    (55, 3, 1, "طلب تقرير حول الحالة المدنية", "عادي", "done", 0, "74", 3, False),
    (70, 5, 3, "رخصة استغلال الملك العمومي", "مستعجل", "need", 9, "", 5, False),
    (95, 1, 0, "استبيان إحصائي سنوي", "عادي", "none", 0, "", 10, False),
    (120, 2, 1, "مشروع قرار إعادة تنظيم المصالح", "سري", "done", 0, "60", 9, False),
    (160, 0, 4, "دعوة لورشة التكوين المحاسبي", "عادي", "none", 0, "", 2, False),
]


def seed_sample():
    if get_setting("seeded"):
        return
    with db() as c:
        n = c.execute("SELECT COUNT(*) AS n FROM mail").fetchone()["n"]
    if n:
        set_setting("seeded", "1")
        return

    sids = []
    for nm, cat in SAMPLE_SENDERS:
        with db() as c:
            row = c.execute("SELECT id,folder_name FROM senders WHERE name=?",
                            (nm,)).fetchone()
        if row:
            sids.append(row["id"])
            os.makedirs(os.path.join(paths.ROOT, row["folder_name"] or safe_name(nm)),
                        exist_ok=True)
        else:
            sids.append(add_sender(dict(name=nm, category=cat, address="",
                                        phone="", notes="")))
    dids = []
    for nm in SAMPLE_DEPTS:
        with db() as c:
            row = c.execute("SELECT id FROM departments WHERE name=?", (nm,)).fetchone()
        dids.append(row["id"] if row else add_dept(nm))

    today = date.today()
    for i, (ago, si, di, subj, imp, rep, due, rno, pages, missing) in enumerate(
            sorted(SAMPLE_MAILS, key=lambda x: -x[0])):
        with db() as c:
            exists = c.execute(
                "SELECT id FROM mail WHERE sender_id=? AND subject=?",
                (sids[si], subj)).fetchone()
        if exists:
            continue
        recv = today - timedelta(days=ago)
        v = dict(received_date=recv.isoformat(), sender_id=sids[si], dept_id=dids[di],
                 subject=subj, importance=imp, reply_status=rep,
                 due_date=(today + timedelta(days=due)).isoformat() if rep == "need" else "",
                 reply_no=rno, reply_date=(recv + timedelta(days=3)).isoformat() if rep == "done" else "",
                 ref_no=f"{100 + i * 7}/{recv.year}",
                 ref_date=(recv - timedelta(days=4)).isoformat(), notes="",
                 doc_type=["رسالة", "مذكرة", "محضر", "جدول إرسال"][i % 4],
                 dispatch_status=["تم التسليم", "تم الإرسال", "لم تُرسل بعد"][i % 3],
                 dispatch_method=["يدوي", "بريد", ""][i % 3],
                 dispatch_date=(recv + timedelta(days=1)).isoformat() if i % 3 != 2 else "",
                 attachments_count=i % 3)
        mid = create_mail(v, pages)
        if missing:
            os.remove(full_path(get_mail(mid)["rel_path"]))
    set_setting("seeded", "1")
