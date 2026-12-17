from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    APP_NAME: str = "Diabetes Management System"
    API_V1_PREFIX: str = "/api/v1"

    FIREBASE_CREDENTIALS_PATH: str = str(
        BASE_DIR / "secrets" / "firebase-service-account.json"
    )

    # Web pages allowed to call this API from a browser (the doctor dashboard).
    # In .env write it as JSON, e.g.
    # CORS_ORIGINS=["http://127.0.0.1:5500","http://localhost:5500"]
    CORS_ORIGINS: list[str] = [
        "http://127.0.0.1:5500",
        "http://localhost:5500",
        "http://127.0.0.1:8080",
        "http://localhost:8080",
    ]

    # `flutter run -d chrome` opens the Patient App on a different port every time, so any
    # port of localhost / 127.0.0.1 is allowed too. For a hosted server set this to an empty
    # value (CORS_ORIGIN_REGEX=) and list the real addresses in CORS_ORIGINS.
    CORS_ORIGIN_REGEX: str = r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"

    # The time zone the doctor's dose times are read in ("08:00" is 08:00 there). A prescription says "08:00",
    # not an absolute time, so the schedule of doses is worked out in the clinic's own zone. On Windows the zone
    # names need the `tzdata` package (in requirements.txt); without it UTC is used and a warning is logged.
    CLINIC_TIMEZONE: str = "Asia/Hebron"

    # Only used by scripts/get_token.py to sign in with email + password.
    # It is the "apiKey" of the web app in patient_interface/lib/firebase_options.dart.
    # It identifies the Firebase project and is not a secret, but keep it in .env.
    FIREBASE_WEB_API_KEY: str = ""

    # ---- Automatic 14-day health reports (app/reports, scripts/run_reports.py)
    # Shared secret for POST /api/v1/internal/reports/run (for a hosted scheduler such as Cloud Scheduler). Empty:
    # the endpoint answers 404 and reports run only from scripts/run_reports.py (Windows Task Scheduler).
    REPORTS_JOB_TOKEN: str = ""
    # Also write a "report ready" alert into the patient's in-app notification list. Off until the Patient App
    # knows the alert type (it has no text for it yet); the report itself is generated either way.
    REPORTS_PATIENT_ALERTS: bool = False
    # Attempts to generate one report before it is marked failed (with growing waits in between).
    REPORTS_MAX_ATTEMPTS: int = 5
    # The 30-minute TEST REPORT runner (scripts/run_test_reports.py) refuses to start unless this is true.
    # Off by default; never needed by the real 14-day job.
    REPORTS_TEST_MODE: bool = False

    # ---- Android push notifications (Firebase Cloud Messaging, app/services/push.py)
    # Notify the patient's phone when the doctor writes in the chat. Always off against the Firestore emulator.
    PUSH_NOTIFICATIONS: bool = True

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
