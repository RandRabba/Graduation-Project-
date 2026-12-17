"""Automatic biweekly patient health reports.

* ``periods``     consecutive 14-day periods from a patient's anchor day, in the clinic's time zone
* ``enrollment``  the patient's anchor day: set once, from the earliest stored health record
* ``collect``     the patient's stored data for one period (nothing is estimated)
* ``summary``     the numbers a report may show, each only when the data is sufficient
* ``pdf``         the PDF of a summary (English first; the texts are kept apart for other languages)
* ``store``       the PDF bytes in private Firestore documents, chunked, checked with SHA-256

See backend/README.md, "Health reports".
"""
