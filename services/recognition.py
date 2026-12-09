import cv2
from flask import current_app
from werkzeug.exceptions import Conflict
from models.student import student
from services.training import model_path


def match(face):
    if not model_path().exists():
        raise Conflict("Train the face model before starting a scan.")
    model = cv2.face.LBPHFaceRecognizer_create()
    model.read(str(model_path()))
    sid, distance = model.predict(face)
    if sid < 0 or distance > current_app.config['THRESHOLD']:
        return None
    record = student(sid)
    return record if record['consent'] else None
