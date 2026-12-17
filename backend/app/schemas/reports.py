"""Response shapes of the health report endpoints. Times are Unix seconds, days are "YYYY-MM-DD"."""

from pydantic import BaseModel


class PatientReportOut(BaseModel):
    id: str
    firstDay: str
    lastDay: str
    generatedAt: int
    sentToDoctor: bool  # a doctor linked now can open it
    test: bool = False  # a TEST REPORT (testing mode), not a medical record


class DoctorReportOut(BaseModel):
    id: str
    patientId: int  # the patient's number for this doctor
    firstDay: str
    lastDay: str
    generatedAt: int
    deliveredAt: int
    reviewed: bool  # the doctor marked its notification (id "report-<id>") as reviewed
    test: bool = False  # a TEST REPORT (testing mode), not a medical record
