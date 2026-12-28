from fastapi import APIRouter

from app.api.v1 import (chat, clinical, doses, glucose_forecast, gmp_data, link_codes, me, meal_analyses, patient_info, patients,
                        reminders)

api_router = APIRouter()
api_router.include_router(me.router)
api_router.include_router(patients.router)
api_router.include_router(chat.router)
api_router.include_router(clinical.router)
api_router.include_router(doses.router)
api_router.include_router(link_codes.router)
api_router.include_router(reminders.router)
api_router.include_router(meal_analyses.router)
api_router.include_router(glucose_forecast.router)
api_router.include_router(gmp_data.router)
api_router.include_router(patient_info.router)
