import shutil
from pathlib import Path
import cv2
import numpy as np
from flask import current_app
from werkzeug.exceptions import Conflict
from database import db
from models.student import SELECT


def folder(name):
    return Path(current_app.config['DATA_ROOT']) / name


def model_path():
    return folder('trained_models') / 'faces.yml'


def erase(sid):
    # Invalidate first so even an interrupted removal cannot use an old model.
    model_path().unlink(missing_ok=True)
    path = folder('dataset') / str(sid)
    if path.exists():
        shutil.rmtree(path)


def add_sample(sid, face):
    path = folder('dataset') / str(sid)
    path.mkdir(mode=0o700, exist_ok=True)
    count = len(list(path.glob('*.png')))
    if count >= 30:
        raise Conflict("Sample limit reached. Train the model.")
    if not cv2.imwrite(str(path / f'{count:02}.png'), face):
        raise IOError("Could not save the sample.")
    return count + 1


def train():
    images, labels = [], []
    for s in db().execute(SELECT):
        files = sorted((folder('dataset') / str(s['id'])).glob('*.png'))
        if s['consent'] and len(files) >= 5:
            for path in files:
                images.append(cv2.imread(str(path), cv2.IMREAD_GRAYSCALE))
                labels.append(s['id'])
    if not labels:
        raise Conflict("Capture at least five samples for one consenting student.")
    model = cv2.face.LBPHFaceRecognizer_create()
    model.train(images, np.array(labels, dtype=np.int32))
    temp = model_path().with_suffix('.tmp.yml')
    try:
        model.write(str(temp))
        temp.replace(model_path())
    finally:
        temp.unlink(missing_ok=True)
    return dict(students=len(set(labels)), samples=len(images))
