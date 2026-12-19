"""Health reports, phase 1: periods, enrollment, data collection, summary rules, PDF and the private PDF store."""

import hashlib
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.reports import collect, enrollment, pdf, periods, summary
from app.reports.collect import PeriodData, Reading, Weight
from app.reports.store import (
    CHUNK_BYTES,
    FIRESTORE_DOC_LIMIT,
    MAX_PDF_BYTES,
    FirestorePdfStore,
    PdfIntegrityError,
    PdfTooLargeError,
    StoredPdf,
)
from tests.fake_firestore import FakeFirestore

ZONE = ZoneInfo("Asia/Hebron")


def local(y, m, d, h=0, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=ZONE)


# ---------------------------------------------------------------- periods


def test_periods_are_consecutive_14_day_blocks_from_the_anchor():
    anchor = date(2026, 11, 3)
    p0, p1 = periods.period(anchor, 0, ZONE), periods.period(anchor, 1, ZONE)
    assert (p0.start_day, p0.last_day, p0.end_day) == (date(2026, 11, 3), date(2026, 11, 16), date(2026, 11, 17))
    assert p1.start_day == p0.end_day
    assert p0.start == local(2026, 11, 3) and p0.end == local(2026, 11, 17)
    assert periods.report_id("u1", p1) == "u1_2026-11-17"


def test_first_report_only_after_14_complete_days():
    anchor = date(2026, 11, 3)
    assert periods.completed_periods(anchor, local(2026, 11, 16, 23, 59), ZONE) == []
    done = periods.completed_periods(anchor, local(2026, 11, 17, 0, 0), ZONE)
    assert [p.index for p in done] == [0]
    # 50 days later: periods 0, 1, 2 are complete, period 3 is still running
    assert [p.index for p in periods.completed_periods(anchor, local(2026, 12, 23, 12), ZONE)] == [0, 1, 2]


def test_a_daylight_saving_change_keeps_the_days():
    # Palestine moves the clocks back in late October: the period is 1 hour longer, same local days
    p = periods.period(date(2026, 10, 20), 0, ZONE)
    assert p.start.hour == 0 and p.end.hour == 0
    assert p.end - p.start in (timedelta(days=14), timedelta(days=14, hours=1))
    assert (p.end_day - p.start_day).days == 14


def test_period_ids_never_change_and_previous_period():
    anchor = date(2026, 1, 5)
    a = periods.period(anchor, 7, ZONE)
    b = periods.period(anchor, 7, ZONE)
    assert periods.report_id("p", a) == periods.report_id("p", b)
    assert periods.previous(a, anchor).index == 6
    assert periods.previous(periods.period(anchor, 0, ZONE), anchor) is None
    with pytest.raises(ValueError):
        periods.period(anchor, -1, ZONE)


# ---------------------------------------------------------------- enrollment


@pytest.fixture
def db():
    return FakeFirestore()


def test_no_data_means_not_enrolled(db):
    assert enrollment.anchor_for(db, "p1", ZONE, now=local(2026, 12, 1)) is None
    assert db.collection("reportEnrollment").document("p1").get().exists is False


def test_anchor_is_the_day_of_the_earliest_stored_record(db):
    db.put("patients", "p1", "readings", "r1", {"value": 120, "at": local(2026, 11, 20, 9).astimezone(timezone.utc)})
    db.put("patients", "p1", "weights", "w1", {"kg": 70, "at": local(2026, 11, 18, 23, 30).astimezone(timezone.utc)})
    db.put("patients", "p1", "doses", "d1", {"day": "2026-11-19", "time": "08:00", "taken": True, "versionId": "v"})
    assert enrollment.anchor_for(db, "p1", ZONE, now=local(2026, 12, 1)) == date(2026, 11, 18)
    stored = db.collection("reportEnrollment").document("p1").get().to_dict()
    assert stored["anchorDay"] == "2026-11-18"
    assert stored["rule"] == "earliest_stored_health_record"
    assert stored["timezone"] == "Asia/Hebron"


def test_a_utc_time_near_midnight_counts_on_the_local_day(db):
    # 22:30 UTC on 17 Nov is 00:30 on 18 Nov in Hebron (UTC+2)
    db.put("patients", "p1", "readings", "r1", {"value": 100, "at": datetime(2026, 11, 17, 22, 30, tzinfo=timezone.utc)})
    assert enrollment.anchor_for(db, "p1", ZONE, now=local(2026, 12, 1)) == date(2026, 11, 18)


def test_the_anchor_never_moves(db):
    db.put("patients", "p1", "readings", "r1", {"value": 120, "at": local(2026, 11, 20, 9)})
    first = enrollment.anchor_for(db, "p1", ZONE, now=local(2026, 12, 1))
    # an older record added later, the original record deleted, links and sharing changed, a restart...
    db.put("patients", "p1", "readings", "r0", {"value": 90, "at": local(2026, 10, 1, 9)})
    db.collection("patients").document("p1").collection("readings").document("r1").delete()
    db.put("doctors", "doc1", "patients", "p1", {"patientUid": "p1", "seq": 1})
    db.put("patients", "p1", "reportSharing", "doc1", {"status": "revoked"})
    again = enrollment.anchor_for(db, "p1", ZONE, now=local(2026, 12, 30))
    assert first == again == date(2026, 11, 20)


def test_a_record_dated_in_the_future_does_not_push_the_anchor_forward(db):
    db.put("patients", "p1", "readings", "r1", {"value": 120, "at": local(2027, 3, 1)})
    assert enrollment.anchor_for(db, "p1", ZONE, now=local(2026, 12, 1, 10)) == date(2026, 12, 1)


def test_two_runs_enrolling_at_once_keep_the_first_anchor(db, monkeypatch):
    db.put("patients", "p1", "readings", "r1", {"value": 120, "at": local(2026, 11, 20, 9)})
    # another run writes its anchor between our read and our create
    real = enrollment.earliest_record_day

    def racing(*a, **k):
        db.put("reportEnrollment", "p1", {"anchorDay": "2026-11-19", "rule": "earliest_stored_health_record"})
        return real(*a, **k)

    monkeypatch.setattr(enrollment, "earliest_record_day", racing)
    assert enrollment.anchor_for(db, "p1", ZONE, now=local(2026, 12, 1)) == date(2026, 11, 19)


# ---------------------------------------------------------------- collection


def _rx(**over):
    base = {
        "prescriptionId": "rx-a", "versionId": "rx-a@c1", "consultationId": "c1", "drugName": "Metformin",
        "dose": 500, "unit": "mg", "frequency": "twice_daily", "times": ["08:00", "19:00"],
        "startDate": "2026-11-01", "endDate": None, "status": "active",
    }
    return {**base, **over}


def test_collect_keeps_only_the_period_and_valid_records(db):
    p = periods.period(date(2026, 11, 3), 0, ZONE)
    rd = db.collection("patients").document("p1").collection("readings")
    db.put("patients", "p1", "readings", "before", {"value": 100, "at": local(2026, 11, 2, 23, 59)})
    db.put("patients", "p1", "readings", "first", {"value": 101, "at": local(2026, 11, 3, 0, 0)})
    db.put("patients", "p1", "readings", "cgm", {"value": 150, "at": local(2026, 11, 10, 8), "source": "dexcom"})
    db.put("patients", "p1", "readings", "last", {"value": 102, "at": local(2026, 11, 16, 23, 59)})
    db.put("patients", "p1", "readings", "after", {"value": 103, "at": local(2026, 11, 17, 0, 0)})
    db.put("patients", "p1", "readings", "absurd", {"value": 5000, "at": local(2026, 11, 5)})
    db.put("patients", "p1", "readings", "text", {"value": "high", "at": local(2026, 11, 5)})
    db.put("patients", "p1", "weights", "w1", {"kg": 70.5, "heightCm": 172, "at": local(2026, 11, 4, 8), "source": "mi_scale_2"})
    db.put("patients", "p1", "weights", "w2", {"kg": 70, "heightCm": 0, "at": local(2026, 11, 12, 8), "source": "manual"})
    db.put("patients", "p2", "readings", "other", {"value": 300, "at": local(2026, 11, 5)})
    assert rd is not None
    data = collect.collect(db, "p1", p, ZONE, now=collect.settled_at(p))
    assert [r.value for r in data.readings] == [101, 150, 102]
    assert [r.cgm for r in data.readings] == [False, True, False]
    assert [(w.kg, w.height_cm, w.source) for w in data.weights] == [(70.5, 172, "mi_scale_2"), (70, None, "manual")]


def test_collect_leaves_out_sensor_simulator_readings(db):
    """Simulator readings are test data: they are not in a report's readings, so they cannot change its statistics.
    Every other source (manual, sensors, a missing or unknown source) is kept as before."""
    p = periods.period(date(2026, 11, 3), 0, ZONE)
    db.put("patients", "p1", "readings", "m", {"value": 110, "at": local(2026, 11, 5, 8), "source": "manual"})
    db.put("patients", "p1", "readings", "s1", {"value": 47, "at": local(2026, 11, 5, 9), "source": "simulator"})
    db.put("patients", "p1", "readings", "s2", {"value": 300, "at": local(2026, 11, 5, 10), "source": "Simulator"})
    db.put("patients", "p1", "readings", "c", {"value": 150, "at": local(2026, 11, 5, 11), "source": "dexcom"})
    db.put("patients", "p1", "readings", "n", {"value": 120, "at": local(2026, 11, 5, 12)})
    data = collect.collect(db, "p1", p, ZONE, now=collect.settled_at(p))
    assert [r.value for r in data.readings] == [110, 150, 120]
    assert [r.cgm for r in data.readings] == [False, True, False]
    assert all(r.source != "simulator" for r in data.readings)
    s = summary.summarize(data)
    assert s["glucose"]["count"] == 3 and (s["glucose"]["lowest"], s["glucose"]["highest"]) == (110, 150)


def test_a_period_with_only_simulator_readings_has_no_readings(db):
    p = periods.period(date(2026, 11, 3), 0, ZONE)
    db.put("patients", "p1", "readings", "s1", {"value": 47, "at": local(2026, 11, 5, 9), "source": "simulator"})
    data = collect.collect(db, "p1", p, ZONE, now=collect.settled_at(p))
    assert data.readings == []


def test_collect_medications_and_doses_from_the_backend_schedule(db):
    p = periods.period(date(2026, 11, 3), 0, ZONE)
    db.put("conversations", "doc1_p1", {"doctorUid": "doc1", "patientUid": "p1"})
    db.put("conversations", "doc1_p1", "prescriptions", "rx-a@c1", _rx())
    db.put("conversations", "doc1_p1", "prescriptions", "ins@c1", _rx(
        prescriptionId="ins", versionId="ins@c1", drugName="Insulin glargine", dose=10, unit="units",
        frequency="once_daily", times=["22:00"]))
    db.put("conversations", "doc1_p1", "prescriptions", "old@c0", _rx(
        prescriptionId="old", versionId="old@c0", drugName="Gliclazide", startDate="2026-10-01", endDate="2026-10-20"))
    db.put("doctors", "doc1", "patients", "p1", "consultations", "c1", {"at": int(local(2026, 11, 1, 10).timestamp())})
    db.put("patients", "p1", "doses", "a", {"versionId": "rx-a@c1", "day": "2026-11-03", "time": "08:00", "taken": True})
    db.put("patients", "p1", "doses", "b", {"versionId": "ins@c1", "day": "2026-11-03", "time": "22:00", "taken": True})
    data = collect.collect(db, "p1", p, ZONE, now=collect.settled_at(p))
    assert [m.drug for m in data.medications] == ["Insulin glargine", "Metformin"]
    assert data.medications[0].insulin is True and data.medications[0].dose == "10 units"
    assert data.doses_due == 14 * 3  # 2 + 1 a day for 14 days
    assert data.doses_taken == 2


# ---------------------------------------------------------------- summary rules


def _period():
    return periods.period(date(2026, 11, 3), 0, ZONE)


def _readings(values, cgm=False, start=None, step=timedelta(hours=8)):
    t = start or local(2026, 11, 3, 8)
    return [Reading(t + i * step, float(v), cgm) for i, v in enumerate(values)]


def test_no_data_at_all_is_an_empty_period():
    assert PeriodData(_period()).empty is True


def test_few_readings_show_facts_only():
    s = summary.summarize(PeriodData(_period(), readings=_readings([60, 120, 200])))
    g = s["glucose"]
    assert (g["count"], g["lowest"], g["highest"]) == (3, 60, 200)
    assert g["mean"] is None
    assert g["bands"]["in_range"] == {"n": 1, "pct": None}
    assert g["timeInRange"] is None and g["gmi"] is None
    assert "glucose_insufficient" in s["missing"] and "tir_insufficient" in s["missing"]


def test_ten_manual_readings_give_mean_and_percentages_but_no_time_in_range():
    s = summary.summarize(PeriodData(_period(), readings=_readings([50, 60, 100, 120, 140, 160, 180, 200, 260, 110])))
    g = s["glucose"]
    assert g["mean"] == 138
    assert g["bands"]["very_low"] == {"n": 1, "pct": 10.0}
    assert g["bands"]["in_range"] == {"n": 6, "pct": 60.0}
    assert g["bands"]["high"]["n"] == 1 and g["bands"]["very_high"]["n"] == 1
    assert g["timeInRange"] is None and g["cgmCoverage"] is None
    assert "glucose_insufficient" not in s["missing"]


# A mean that ends in .5 rounds UP, as the dashboard does (Python's own round() would go to the even number: 182.5 -> 182,
# which made the PDF and the dashboard show different means for the same readings).


@pytest.mark.parametrize(
    "value, expected",
    [(0.5, 1), (1.5, 2), (2.5, 3), (180.4, 180), (180.5, 181), (182.5, 183), (182.6, 183), (182.4999999999999, 183)],
)
def test_means_round_half_up(value, expected):
    assert summary._r0(value) == expected


def test_the_overall_mean_rounds_half_up():
    for values, mean in (([180, 185] * 5, 183), ([180, 181] * 5, 181), ([100, 101] * 5, 101)):  # 182.5, 180.5, 100.5
        s = summary.summarize(PeriodData(_period(), readings=_readings(values)))
        assert s["glucose"]["mean"] == mean, values


def test_the_daily_mean_rounds_half_up():
    out = summary.daily_means(_readings([180, 181]), ZONE, date(2026, 11, 3), 14)  # both on 3 Nov: 180.5
    assert out == [{"day": "2026-11-03", "mean": 181, "n": 2}]


def test_the_timing_group_mean_rounds_half_up():
    t = local(2026, 11, 3, 8)
    fasting = [Reading(t + timedelta(hours=i), float(v), False, "fasting") for i, v in enumerate([180, 181] * 3)]
    assert summary.by_timing(fasting)["fasting"]["mean"] == 181  # 180.5


def test_the_sensor_daily_mean_in_the_readings_table_rounds_half_up():
    t = local(2026, 11, 3, 8)
    sensor = [Reading(t + timedelta(minutes=5 * i), float(v), True) for i, v in enumerate([180, 181])]
    assert summary.readings_table(sensor, ZONE)["sensorDaily"][0]["mean"] == 181  # 180.5


def test_time_in_range_needs_70_percent_sensor_coverage():
    per_day = 288
    low = _readings([150] * (per_day * 9), cgm=True, step=timedelta(minutes=5))  # 9 of 14 days = 64%
    s = summary.summarize(PeriodData(_period(), readings=low))
    assert s["glucose"]["cgmCoverage"] == pytest.approx(64.3, abs=0.1)
    assert s["glucose"]["timeInRange"] is None and s["glucose"]["gmi"] is None
    enough = _readings([150] * (per_day * 10) + [250] * (per_day // 2), cgm=True, step=timedelta(minutes=5))
    s = summary.summarize(PeriodData(_period(), readings=enough))
    tir = s["glucose"]["timeInRange"]
    assert tir is not None and tir["in_range"] == pytest.approx(95.2, abs=0.1)
    assert s["glucose"]["gmi"] == pytest.approx(round(3.31 + 0.02392 * ((150 * 2880 + 250 * 144) / 3024), 1))


def test_weight_change_needs_two_weights_and_bmi_needs_a_height():
    one = PeriodData(_period(), weights=[Weight(local(2026, 11, 5, 8), 70.0, None, "manual")])
    s = summary.summarize(one)
    assert s["weight"]["change"] is None and s["weight"]["latest"]["bmi"] is None
    assert "weight_change_insufficient" in s["missing"] and "bmi_no_height" in s["missing"]
    two = PeriodData(_period(), weights=[
        Weight(local(2026, 11, 5, 8), 71.0, 172, "manual"),
        Weight(local(2026, 11, 12, 8), 70.45, 172, "mi_scale_2"),
    ])
    s = summary.summarize(two)
    assert s["weight"]["change"] == -0.55
    assert s["weight"]["latest"]["bmi"] == 23.8
    assert s["weight"]["latest"]["at"] == "2026-11-12T08:00+02:00"


def test_meals_are_always_reported_as_not_recorded():
    s = summary.summarize(PeriodData(_period(), readings=_readings([100])))
    assert s["meals"] == {"status": "not_recorded"}
    assert "meals_not_recorded" in s["missing"]


def test_comparison_only_for_values_both_periods_have():
    prev_p = periods.period(date(2026, 11, 3), 0, ZONE)
    cur_p = periods.period(date(2026, 11, 3), 1, ZONE)
    prev = PeriodData(prev_p, readings=_readings([150] * 10), weights=[Weight(local(2026, 11, 5), 72, None, "manual")])
    cur = PeriodData(cur_p, readings=_readings([130] * 10, start=local(2026, 11, 17, 8)))
    s = summary.summarize(cur, prev)
    assert s["comparison"]["meanGlucose"] == {"current": 130, "previous": 150, "difference": -20}
    assert s["comparison"]["latestWeight"] is None  # no weight this period
    assert s["comparison"]["timeInRange"] is None
    # nothing in common: no comparison at all
    assert summary.summarize(PeriodData(cur_p, readings=_readings([130] * 3)), prev)["comparison"] is None


def test_the_summary_is_json_safe_and_versioned():
    import json

    s = summary.summarize(PeriodData(_period(), readings=_readings([100] * 12)))
    assert json.loads(json.dumps(s)) == s
    assert s["templateVersion"] == summary.TEMPLATE_VERSION
    assert s["period"] == {"index": 0, "firstDay": "2026-11-03", "lastDay": "2026-11-16", "days": 14, "timezone": "Asia/Hebron"}


# ---------------------------------------------------------------- PDF


GENERATED = local(2026, 11, 17, 3, 0)


def _full_summary(**kw):
    weights = [Weight(local(2026, 11, 5, 8), 71.0, 172, "manual"), Weight(local(2026, 11, 12, 8), 70.45, 172, "mi_scale_2")]
    readings = _readings([60, 100, 120, 150, 180, 200, 90, 110, 130, 140, 260])
    readings[2] = Reading(readings[2].at, readings[2].value, False, timing="fasting", note="Walked 30 minutes")
    data = PeriodData(_period(), readings=readings, weights=weights,
                      profile=collect.Profile("Sobhi", date(1990, 6, 15), "Type 2"))
    data.medications = [collect.Medication("Metformin", "500 mg", "twice_daily", False, ("08:00", "19:00"),
                                           due=28, taken=25)]
    data.doses_due, data.doses_taken = 28, 25
    return summary.summarize(data, doctors=["Dr. Roa"], reference="R-1234ABCD", **kw)


def drawn(s, *, lang="en", monkeypatch=None, **kw) -> str:
    """Every string the renderer draws on the PDF canvas, one per line (the PDF embeds a font subset, so the text
    cannot be searched in its bytes). Arabic comes out in display order: compare with ``pdf.visual``."""
    from reportlab.pdfgen.canvas import Canvas

    seen: list[str] = []
    originals = {n: getattr(Canvas, n) for n in ("drawString", "drawRightString", "drawCentredString")}

    def spy(name):
        def f(self, x, y, text, *a, **k):
            seen.append(text)
            return originals[name](self, x, y, text, *a, **k)
        return f

    for n in originals:
        setattr(Canvas, n, spy(n))
    try:
        out = pdf.render(s, generated_at=GENERATED, lang=lang, **kw)
    finally:
        for n, f in originals.items():
            setattr(Canvas, n, f)
    assert out.startswith(b"%PDF")
    return "\n".join(seen)


def test_pdf_has_every_required_section_in_english():
    text = drawn(_full_summary())
    for part in (
        "Patient Health Report", "DMS", "Patient information", "Sobhi", "R-1234ABCD", "Jun 15, 1990", "Type 2",
        "Dr. Roa", "Nov 3, 2026 - Nov 16, 2026 (14 days)", "Nov 17, 2026, 3:00 AM", "Asia/Hebron",
        "Health summary", "Blood glucose", "Readings by range", "Low (54-69)", "Readings by timing", "Fasting",
        "Detailed glucose readings", "Walked 30 minutes", "Weight and BMI", "70.45", "BMI (calculated)",
        "Mi Smart Scale 2", "Medications and adherence", "Metformin", "500 mg", "08:00, 19:00", "89.3%",
        "Patient notes, symptoms and meals", "Important observations", "Readings above 250 mg/dL: 1.",
        "3 of 28 scheduled doses were not marked as taken.", "Data not available",
        "Not enough sensor data for Time in Range or GMI.", "Doctor notes", "not a diagnosis",
        "Time in Range (sensor)", "no continuous sensor data",
    ):
        assert part in text, part
    assert "TEST REPORT" not in text


def test_pdf_never_shows_internal_ids():
    s = _full_summary()
    text = drawn(s)
    for secret in ("p1", "uid", "token"):
        assert secret not in text.lower().split(), secret


def test_pdf_in_arabic_is_shaped_right_to_left_and_keeps_numbers_readable():
    s = _full_summary()
    text = drawn(s, lang="ar")
    for logical in ("التقرير الصحي للمريض", "معلومات المريض", "منخفض (54-69)", "ملاحظات مهمة", "ملاحظات الطبيب",
                    "الأدوية والالتزام"):
        assert pdf.visual(logical, True) in text, logical
    # numbers, ranges, dates and units stay in reading order inside Arabic text
    assert pdf.visual("منخفض (54-69)", True).startswith("(54-69)")
    assert "R-1234ABCD" in text and "Metformin" in text and "89.3%" in text and "2026" in text
    # shaped: presentation forms, not the plain letters
    assert any("\ufe70" <= ch <= "\ufeff" for ch in text)


def test_visual_order_of_mixed_text():
    assert pdf.visual("منخفض (54-69)", True)[:7] == "(54-69)"
    assert pdf.visual("الفرق -35", True).startswith("-35")
    assert pdf.visual("Low (54-69)", False) == "Low (54-69)"
    assert pdf.visual("Sobhi صبحي", False).startswith("Sobhi ")


def test_a_test_report_is_labelled_on_every_page():
    text = drawn(_full_summary(test=True))
    assert text.count("TEST REPORT") >= 2  # banner on page 1 and the header of every later page
    ar = drawn(_full_summary(test=True), lang="ar")
    assert pdf.visual("تقرير تجريبي", True) in ar


def test_pdf_of_an_almost_empty_period_never_invents_numbers():
    s = summary.summarize(PeriodData(_period(), weights=[Weight(local(2026, 11, 5, 8), 70.0, None, "manual")]))
    text = drawn(s, patient_name="P")
    assert "No glucose readings were recorded in this period." in text
    assert "No medication was prescribed" in text
    assert "Not available (2 weights needed)" in text
    assert "No height stored with the latest weight: no BMI." in text
    glucose = text.split("Weight and BMI")[0].split("Blood glucose")[1]
    assert "mg/dL" not in glucose


def test_pdf_is_deterministic_and_small():
    a = pdf.render(_full_summary(), patient_name="Sobhi", generated_at=GENERATED)
    b = pdf.render(_full_summary(), patient_name="Sobhi", generated_at=GENERATED)
    assert a == b
    assert len(a) < 300_000
    assert len(pdf.render(_full_summary(), generated_at=GENERATED, lang="ar")) < 300_000


def test_texts_are_replaceable():
    texts = {**pdf.EN, "title": "TEST TITLE"}
    text = drawn(_full_summary(), texts=texts)
    assert "TEST TITLE" in text and "Patient Health Report" not in text


def test_both_languages_have_every_text():
    assert set(pdf.EN) == set(pdf.AR)


# ---------------------------------------------------------------- PDF store


def test_store_round_trip_of_a_real_report(db):
    out = pdf.render(_full_summary(), patient_name="Sobhi", generated_at=GENERATED)
    store = FirestorePdfStore(db)
    rec = store.save("p1_2026-11-03", out)
    assert rec == StoredPdf(len(out), 1, hashlib.sha256(out).hexdigest())
    assert store.load("p1_2026-11-03", StoredPdf.from_dict(rec.to_dict())) == out


def test_store_chunks_a_large_pdf_and_puts_it_back_together(db):
    big = bytes(range(256)) * (2_100_000 // 256 + 1)
    big = big[:2_100_000]
    store = FirestorePdfStore(db)
    rec = store.save("r", big)
    assert rec.chunks == 3
    chunks = db.collection("healthReports").document("r").collection("pdfChunks")
    sizes = [len(s.to_dict()["data"]) for s in chunks.stream()]
    assert sizes == [CHUNK_BYTES, CHUNK_BYTES, 2_100_000 - 2 * CHUNK_BYTES]
    assert all(s < FIRESTORE_DOC_LIMIT for s in sizes)
    assert store.load("r", rec) == big


def test_store_refuses_damaged_missing_or_oversized_pdfs(db):
    store = FirestorePdfStore(db)
    rec = store.save("r", b"%PDF-1.4 hello" * 100_000)  # 1.4 MB: 2 chunks
    # a changed byte
    db.put("healthReports", "r", "pdfChunks", "001", {"i": 1, "data": b"x" * 10})
    with pytest.raises(PdfIntegrityError):
        store.load("r", rec)
    # a missing chunk
    db.collection("healthReports").document("r").collection("pdfChunks").document("001").delete()
    with pytest.raises(PdfIntegrityError):
        store.load("r", rec)
    # a wrong checksum on record
    good = store.save("s", b"%PDF small")
    with pytest.raises(PdfIntegrityError):
        store.load("s", StoredPdf(good.size, good.chunks, "0" * 64))
    with pytest.raises(PdfTooLargeError):
        store.save("t", b"x" * (MAX_PDF_BYTES + 1))
    assert db.collection("healthReports").document("t").collection("pdfChunks").document("000").get().exists is False


def test_a_period_is_final_3_hours_after_it_ends():
    p = periods.period(date(2026, 11, 3), 0, ZONE)
    assert collect.settled_at(p) == local(2026, 11, 17, 3, 0)


# ---------------------------------------------------------------- dose boundaries: [start, end) by scheduled time
#
# Period 0 from 3 Nov runs from 3 Nov 00:00 to 17 Nov 00:00 (Hebron). It settles at 17 Nov 03:00.


def _boundary_db(times: list[str], logged: list[tuple[str, str]] = ()):
    """One daily prescription at ``times`` (from 1 Nov), and dose logs (day, time) marked as taken."""
    db = FakeFirestore()
    db.put("conversations", "doc1_p1", {"doctorUid": "doc1", "patientUid": "p1"})
    db.put("conversations", "doc1_p1", "prescriptions", "rx@c1", _rx(
        prescriptionId="rx", versionId="rx@c1", frequency="once_daily", times=times))
    for day, t in logged:
        db.put("patients", "p1", "doses", f"rx@c1_{day}_{t}", {"versionId": "rx@c1", "day": day, "time": t, "taken": True})
    return db


def _doses(db):
    p = periods.period(date(2026, 11, 3), 0, ZONE)
    data = collect.collect(db, "p1", p, ZONE, now=collect.settled_at(p))
    return data.doses_due, data.doses_taken


def test_a_late_dose_on_the_last_day_marked_during_the_grace_counts_as_taken():
    # 23:30 on 16 Nov, marked at e.g. 00:40 on 17 Nov (before the period settles at 03:00)
    db = _boundary_db(["23:30"], logged=[("2026-11-16", "23:30")])
    assert _doses(db) == (14, 1)  # 14 days x 1 dose, one marked


def test_a_late_dose_on_the_last_day_not_marked_counts_as_missed():
    db = _boundary_db(["23:30"])
    assert _doses(db) == (14, 0)  # still in the denominator: due in the period, never marked


def test_a_dose_scheduled_exactly_at_the_period_end_belongs_to_the_next_period():
    # 00:00 every day: 3 Nov 00:00 (= start) is in, 17 Nov 00:00 (= end) is out
    db = _boundary_db(["00:00"], logged=[("2026-11-03", "00:00"), ("2026-11-17", "00:00")])
    assert _doses(db) == (14, 1)
    next_p = periods.period(date(2026, 11, 3), 1, ZONE)
    nxt = collect.collect(db, "p1", next_p, ZONE, now=collect.settled_at(next_p))
    assert (nxt.doses_due, nxt.doses_taken) == (14, 1)  # the 17 Nov 00:00 dose, counted there once


def test_a_dose_after_midnight_on_the_next_day_is_not_in_the_period():
    # 00:30: 17 Nov 00:30 is after the end, even though it is before the period settles
    db = _boundary_db(["00:30"])
    assert _doses(db) == (14, 0)  # 3 Nov ... 16 Nov 00:30 only


def test_a_dose_marked_during_the_grace_but_scheduled_after_the_end_is_not_counted():
    # marked as taken in the grace window (17 Nov 00:30), but scheduled in the next period
    db = _boundary_db(["00:30"], logged=[("2026-11-17", "00:30")])
    assert _doses(db) == (14, 0)


def test_each_scheduled_dose_is_counted_once():
    # two times a day; a duplicate log of the same dose and a log for a time that is not prescribed change nothing
    db = _boundary_db(["08:00", "20:00"], logged=[("2026-11-05", "08:00"), ("2026-11-05", "20:00")])
    db.put("patients", "p1", "doses", "dup", {"versionId": "rx@c1", "day": "2026-11-05", "time": "08:00", "taken": True})
    db.put("patients", "p1", "doses", "odd", {"versionId": "rx@c1", "day": "2026-11-05", "time": "13:00", "taken": True})
    assert _doses(db) == (28, 2)


def test_a_period_cannot_be_collected_before_it_settles():
    p = periods.period(date(2026, 11, 3), 0, ZONE)
    db = _boundary_db(["23:30"])
    for too_early in (p.end - timedelta(minutes=1), p.end, collect.settled_at(p) - timedelta(seconds=1)):
        with pytest.raises(collect.PeriodNotSettled):
            collect.collect(db, "p1", p, ZONE, now=too_early)
    assert collect.collect(db, "p1", p, ZONE, now=collect.settled_at(p)).doses_due == 14


def test_the_chart_never_draws_a_line_across_a_day_without_readings():
    # days 0, 1, 2, then nothing on 3, then 4, 5, then nothing on 6-8, then 9
    pts = [(0, 100), (1, 110), (2, 120), (4, 130), (5, 140), (9, 150)]
    assert pdf.segments(pts) == [[(0, 100), (1, 110), (2, 120)], [(4, 130), (5, 140)], [(9, 150)]]
    assert pdf.segments([(3, 1), (1, 2)]) == [[(1, 2)], [(3, 1)]]  # order does not matter
    assert pdf.segments([]) == []


def test_the_generated_time_shows_the_year():
    assert "Nov 17, 2026, 3:00 AM" in drawn(_full_summary())

