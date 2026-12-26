"""Ready-made templates (WORK_ORDER 7.2 and 8). An organisation gets its own copy and may change it."""


def _f(key, label, type="text", words=(), **rules):
    return {"key": key, "label": label, "type": type, "words": [label, *words], "rules": rules}


GRADES = ["ممتاز", "جيد جداً", "جيد", "مقبول", "راسب"]
READY = {
    "registration": {
        "name": "استمارة تسجيل",
        "fields": [
            _f("name", "الاسم", words=["اسم الطالب", "الاسم الكامل", "الاسم الرباعي"], required=True),
            _f("national_id", "الرقم الوطني", "number", ["رقم الهوية"]),
            _f("birth_date", "تاريخ الميلاد", "date"),
            _f("phone", "رقم الهاتف", "number", ["الهاتف", "الجوال", "هاتف"]),
            _f("program", "البرنامج", words=["التخصص", "القسم", "الكلية"]),
            _f("address", "العنوان", words=["السكن", "عنوان السكن"]),
        ],
    },
    "grades": {
        "name": "كشف درجات",
        "titles": ["كشف الدرجات", "السجل الأكاديمي"],
        "fields": [
            _f("name", "اسم الطالب", words=["الاسم"], required=True),
            _f("student_id", "الرقم الجامعي", words=["رقم الطالب", "رقم القيد"], required=True),
            _f("program", "البرنامج", words=["التخصص", "الكلية", "القسم"]),
            _f("year", "العام الدراسي", words=["السنة الدراسية"]),
            _f("average", "المعدل", "number", ["المعدل التراكمي", "النسبة"], min="0", max="100"),
            _f("result", "التقدير", "choice", ["التقدير العام", "النتيجة"], options=GRADES),
        ],
    },
    "certificate": {
        "name": "شهادة",
        "fields": [
            # Many are a sentence: "... that the student X has completed the programme Y with grade Z".
            _f("name", "اسم صاحب الشهادة", words=["الاسم", "اسم الطالب", "بأن الطالب", "بأن الطالبة", "بأن المتدرب",
                                                  "بأن المتدربة", "بأن السيد", "بأن السيدة"], required=True),
            _f("program", "البرنامج", words=["التخصص", "الدرجة العلمية", "الكلية", "بنجاح برنامج", "بنجاح دورة"],
               required=True),
            _f("year", "سنة التخرج", "number", ["عام التخرج", "سنة المنح"], required=True, min="1950", max="2100"),
            _f("grade", "التقدير", words=["التقدير العام", "بتقدير"]),
            _f("serial", "رقم الشهادة", words=["الرقم المتسلسل"]),
        ],
    },
    "employee": {
        "name": "ملف موظف",
        "titles": ["بيانات موظف", "بيانات الموظف", "استمارة موظف"],
        "fields": [
            _f("name", "اسم الموظف", words=["الاسم"], required=True),
            _f("employee_id", "الرقم الوظيفي", words=["رقم الموظف"]),
            _f("job", "الوظيفة", words=["المسمى الوظيفي"]),
            _f("department", "القسم", words=["الإدارة"]),
            _f("start_date", "تاريخ التعيين", "date", ["تاريخ المباشرة"]),
            _f("phone", "رقم الهاتف", "number", ["الهاتف", "الجوال"]),
        ],
    },
    "letter": {  # read by letters.py: few of these stand beside a label
        "name": "خطاب رسمي",
        "titles": ["إلى من يهمه الأمر", "إفادة", "تعميم"],
        "fields": [
            _f("sender", "الجهة المرسلة", words=["المرسل", "مقدم الطلب"]),
            _f("date", "التاريخ", "date", ["تاريخ الخطاب"]),
            _f("subject", "الموضوع"),
            _f("name", "الشخص المعني"),
        ],
    },
    "receipt": {
        "name": "إشعار تحويل",
        "titles": ["إشعار عملية", "تمت العملية بنجاح", "تم التحويل بنجاح", "transfer receipt", "transaction receipt"],
        "feature": "payments",
        "fields": [
            _f("reference", "رقم العملية", words=["رقم المعاملة", "الرقم المرجعي", "رقم المرجع",
                                              "transaction id", "reference number", "reference no", "reference"],
               required=True),
            _f("amount", "المبلغ", "number", ["مبلغ التحويل", "المبلغ المحول", "amount"], required=True, min="0"),
            _f("date", "التاريخ", "date", ["تاريخ العملية", "تاريخ التحويل", "التاريخ والوقت", "date"]),
            _f("payer", "المحوّل", words=["من حساب", "اسم المحول", "المرسل", "from account", "sender"]),
        ],
    },
    "invoice": {
        "name": "فاتورة",
        "feature": "invoices",
        "fields": [
            _f("supplier", "المورّد", words=["المورد", "اسم المورد", "الشركة", "البائع"], required=True),
            _f("number", "رقم الفاتورة", words=["فاتورة رقم"]),
            _f("date", "التاريخ", "date", ["تاريخ الفاتورة"], required=True),
            _f("items", "الأصناف", "items", ["البيان"], required=True),
            _f("total", "الإجمالي", "number", ["المجموع", "الاجمالي", "المبلغ الإجمالي", "الصافي"],
               required=True, min="0", sum_of="items"),
        ],
    },
}  # fmt: skip

# Labels that papers carry and few templates ask for. With a colon after it, one ends the value before it: an engine
# may write a whole page as one line.
OTHER_LABELS = [
    "تاريخ التسجيل", "تاريخ الإصدار", "تاريخ الانتهاء", "تاريخ التقديم", "تاريخ الطلب", "مكان الميلاد", "الجنسية",
    "الجنس", "النوع", "العمر", "الحالة", "الحالة الاجتماعية", "فصيلة الدم", "البريد الإلكتروني", "المدينة", "الولاية",
    "ولي الأمر", "اسم ولي الأمر", "المستوى", "الفصل الدراسي", "الدفعة", "رقم الاستمارة", "رقم الملف", "المرفقات",
    "ملاحظات", "الملاحظات", "التوقيع", "الختم", "status", "notes", "signature",
]  # fmt: skip
# These end the value before them with no colon: more than one word, or a word that is hardly ever inside a value.
ENDS = [
    *("إلى حساب", "رقم الحساب", "الراتب الأساسي", "قد أكمل", "قد أكملت", "قد أتم", "قد أتمت", "قد اجتاز", "قد اجتازت"),
    *("المقرر", "المؤهل", "التعليق", "التوقيع", "الختم"),
]
SENTENCE = ("بأن ", "بنجاح ")  # labels that are part of a sentence: what they name always comes after them
KNOWN_LABELS = sorted({w for t in READY.values() for f in t["fields"] for w in f["words"]} | set(OTHER_LABELS))
ENDS += [w for w in KNOWN_LABELS if " " in w and not w.startswith(SENTENCE)]


def with_new_words(template, fields: list) -> list:
    """An organisation's copy that nobody has edited also knows the words added here since. In memory only."""
    if template.ready in READY and template.version == 1:
        words = {f["key"]: f["words"] for f in READY[template.ready]["fields"]}
        for f in fields:
            f.words = [*f.words, *(w for w in words.get(f.key, []) if w not in f.words)]
    return fields
