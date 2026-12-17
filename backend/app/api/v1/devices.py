"""The signed-in patient's Android devices for push notifications (Firebase Cloud Messaging).

The Patient App registers its device token after sign-in and whenever Firebase gives it a new one, and removes it at
sign-out. Patients only, and only for themselves: the token is stored for the uid of the caller's own Firebase ID
token, never for a uid sent by the app. The tokens are used by app/services/push.py.
"""

from fastapi import APIRouter, Depends, status

from app.auth.deps import require_patient
from app.auth.models import CurrentUser
from app.core.firebase import get_db
from app.repositories.device_repository import DeviceRepository
from app.schemas.doctor import DeviceIn, DeviceOut

router = APIRouter(tags=["patient"])


@router.put("/me/devices", status_code=status.HTTP_204_NO_CONTENT)
def register_device(body: DeviceIn, patient: CurrentUser = Depends(require_patient), db=Depends(get_db)):
    """This device now gets this patient's notifications (and no other account's)."""
    DeviceRepository(db).register(patient.uid, body.token, body.lang, body.platform)


@router.post("/me/devices/remove", status_code=status.HTTP_204_NO_CONTENT)
def remove_device(body: DeviceOut, patient: CurrentUser = Depends(require_patient), db=Depends(get_db)):
    """Sign-out: this device stops getting this patient's notifications. Removing a device that is not (or no longer)
    the caller's changes nothing."""
    DeviceRepository(db).unregister(patient.uid, body.token)
