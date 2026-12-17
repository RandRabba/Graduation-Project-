from fastapi import APIRouter

from app.api.v1 import chat, clinical, dashboard, devices, doses, link_codes, me, patients, reminders, reports

api_router = APIRouter()
api_router.include_router(me.router)
api_router.include_router(patients.router)
api_router.include_router(chat.router)
api_router.include_router(clinical.router)
api_router.include_router(doses.router)
api_router.include_router(link_codes.router)
api_router.include_router(reminders.router)
api_router.include_router(reports.router)
api_router.include_router(dashboard.router)
api_router.include_router(devices.router)
