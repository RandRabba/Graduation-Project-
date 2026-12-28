from pathlib import Path

from pydantic import SecretStr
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

    # ---- Meal Analysis: nutrition data sources (app/services/nutrition) ----
    # The Bahrain Food Composition Database (read only; never edited). The loader refuses a file whose SHA-256 is
    # not BAHRAIN_FCT_SHA256, so a changed or different file is never used silently: a new release needs a reviewed
    # change of both settings.
    BAHRAIN_FCT_PATH: str = str(BASE_DIR / "data" / "bahrain_food_database.json")
    BAHRAIN_FCT_SHA256: str = "8d63f77cd2b024f5e296981acd9f23ac07b9b318511dd9afd35896685c7af74a"

    # USDA FoodData Central (https://fdc.nal.usda.gov). Off unless enabled and a key is set in .env; the key is sent
    # in a request header and never logged.
    USDA_FDC_ENABLED: bool = False
    USDA_FDC_API_KEY: SecretStr = SecretStr("")
    USDA_FDC_TIMEOUT_SECONDS: float = 5.0
    USDA_FDC_CACHE_TTL_SECONDS: int = 7 * 24 * 3600        # nutrition records only; kept in memory
    USDA_FDC_NEGATIVE_CACHE_TTL_SECONDS: int = 24 * 3600   # "no result" answers

    # ---- Meal Analysis: photo recognition with Claude (app/services/meal_analysis) ----
    # The photo is processed in memory only and never stored, cached or logged. Off until a key is set in .env.
    ANTHROPIC_API_KEY: SecretStr = SecretStr("")
    MEAL_VISION_MODEL: str = "claude-opus-5-5"
    MEAL_VISION_EFFORT: str = "medium"             # low | medium | high | xhigh | max
    MEAL_VISION_MAX_TOKENS: int = 8000
    MEAL_VISION_TIMEOUT_SECONDS: float = 60.0
    MEAL_VISION_MAX_RETRIES: int = 0                # each retry is billed; 0 = fail fast with a clear error
    MEAL_VISION_REFUSAL_FALLBACK: bool = False      # server-side fallback model if the main model declines (needs approval)
    MEAL_IMAGE_MAX_UPLOAD_BYTES: int = 15 * 1024 * 1024
    MEAL_IMAGE_MAX_EDGE: int = 1568                 # long edge (px) of the image sent to Claude
    MEAL_IMAGE_MAX_PIXELS: int = 50_000_000         # decoded size limit (decompression-bomb guard)
    # Thresholds below which an identification or a portion estimate is not used for nutrition totals.
    MEAL_MIN_IDENTIFICATION_CONFIDENCE: float = 0.6
    MEAL_MIN_PORTION_CONFIDENCE: float = 0.4

    # ---- Glucose forecasting: the independent ML service (app/services/glucose_forecast; Phase 5.1 client only) ----
    # Off by default. Only this server calls the ML service; the apps never see its URL or key.
    # SYNTHETIC TEST DATA ONLY (decision D-01): never send real patient readings.
    ML_SERVICE_ENABLED: bool = False
    ML_SERVICE_BASE_URL: str = ""                       # e.g. http://127.0.0.1:<ML port>; plain http only to loopback
    ML_SERVICE_API_KEY: SecretStr = SecretStr("")       # the ML service's DMS_ML_API_KEY; sent as X-API-Key, never logged
    ML_SERVICE_CONNECT_TIMEOUT_SECONDS: float = 1.0     # loopback connects take microseconds: fail fast if it is down
    ML_SERVICE_READ_TIMEOUT_SECONDS: float = 5.0        # A1 takes milliseconds; the ML body timeout is 10 s
    # The patient route POST /api/v1/me/glucose-forecast/fasting (Phase 5.4). Off by default; separate from
    # ML_SERVICE_ENABLED (that one only configures the client). Even when on, only VERIFIED synthetic test accounts
    # get past the route, and production verifies none.
    GLUCOSE_FORECAST_ROUTE_ENABLED: bool = False

    # ---- GMP (Generate My Plan): patient-data API for the SEPARATE GMP Backend (app/api/v1/gmp_data.py) ----
    # Shared secret of the short-lived service assertions (same value as DMS_GMP_SERVICE_SECRET on the GMP Backend,
    # >= 32 characters). Empty = the GMP endpoints answer 503 (off). Never logged.
    GMP_SERVICE_SECRET: SecretStr = SecretStr("")
    GMP_BACKEND_BASE_URL: str = ""                     # where glucose events would be sent (client only, not wired)
    GMP_READINGS_WINDOW_DAYS: int = 90                 # readings / meals included in the bundle (product setting)
    # ---- GMP patient information (app/api/v1/patient_info.py). Every default is the SAFE one; changing any of them
    # is a clinical / product decision (see docs in app/services/patient_info.py), not a technical one. ----
    # May allergy / dietary-restriction information the PATIENT entered (not reviewed by a clinician) be sent to GMP
    # as confirmed? False = it is sent as "unknown" (patient-reported, unreviewed) and GMP refuses to plan.
    GMP_ACCEPT_UNREVIEWED_PATIENT_ALLERGIES: bool = False
    GMP_ACCEPT_UNREVIEWED_PATIENT_RESTRICTIONS: bool = False
    # Doctors (Firebase uids) allowed to APPROVE clinician-entered nutrition targets. Empty = nobody can approve:
    # targets can be entered and submitted, and GMP receives them as "pending_approval" (it refuses to plan).
    # In .env as JSON, e.g. GMP_NUTRITION_TARGET_APPROVER_UIDS=["uid1","uid2"]
    GMP_NUTRITION_TARGET_APPROVER_UIDS: list[str] = []
    # May the doctor who entered a target set also approve it? False = a second approver is needed.
    GMP_NUTRITION_TARGET_ALLOW_SELF_APPROVAL: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
