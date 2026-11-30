from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.firebase import (
    initialize_firebase,
    get_firestore_client,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_firebase()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    lifespan=lifespan,
)

# The doctor dashboard and the Patient App on Chrome are separate web pages, so the
# browser needs permission to call this API from their addresses
# (settings.CORS_ORIGINS and CORS_ORIGIN_REGEX, never "*": the dashboard sends credentials).
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_origin_regex=settings.CORS_ORIGIN_REGEX or None,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(api_router, prefix=settings.API_V1_PREFIX)


@app.get("/")
def root():
    return {
        "message": "Diabetes Management System API is running"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy"
    }


@app.get("/health/firebase")
def firebase_health_check():
    try:
        db = get_firestore_client()

        # Attempt to access Firestore
        list(db.collections())

        return {
            "status": "connected",
            "service": "Firestore"
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Firestore connection failed"
        )