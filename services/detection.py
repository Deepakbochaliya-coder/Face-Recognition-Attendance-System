import struct
import cv2
import numpy as np
from werkzeug.exceptions import BadRequest

def face_crop(data):
    # Check JPEG dimensions before allocating a decompressed image.
    from PIL import Image
    from io import BytesIO
    try:
        with Image.open(BytesIO(data)) as img:
            if img.format != 'JPEG' or max(img.size) > 1600:
                raise ValueError
    except (OSError, ValueError, Image.DecompressionBombError, struct.error):
        raise BadRequest("Send a JPEG frame up to 1600 pixels wide and tall.")
    try:
        gray = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    except cv2.error:
        gray = None
    if gray is None:
        raise BadRequest("Unreadable frame.")
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
    faces = detector.detectMultiScale(gray, 1.15, 5, minSize=(60, 60))
    if len(faces) != 1:
        raise BadRequest("Position exactly one face in the frame.")
    x, y, w, h = faces[0]
    return cv2.equalizeHist(cv2.resize(gray[y:y+h, x:x+w], (128, 128)))
