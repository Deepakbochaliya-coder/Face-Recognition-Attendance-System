"""Show local face detections. Press Q in the preview window to stop."""
import sys

import cv2


def preview():
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
    if detector.empty():
        print('Could not load the OpenCV face detector.', file=sys.stderr)
        return 1
    backend = cv2.CAP_AVFOUNDATION if sys.platform == 'darwin' else cv2.CAP_ANY
    camera = cv2.VideoCapture(0, backend)
    window = 'Face Detection'
    try:
        if not camera.isOpened():
            print('Cannot open the camera. Check camera permissions and close other camera previews.', file=sys.stderr)
            return 1
        while True:
            success, frame = camera.read()
            if not success:
                print('Camera stopped providing frames.', file=sys.stderr)
                return 1
            gray = cv2.equalizeHist(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
            faces = detector.detectMultiScale(gray, scaleFactor=1.05, minNeighbors=3, minSize=(40, 40))
            print(f'Faces detected: {len(faces)}', end='\r', flush=True)
            for x, y, w, h in faces:
                cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 0), 3)
            cv2.imshow(window, frame)
            if cv2.waitKey(1) & 0xFF in (ord('q'), ord('Q')) or cv2.getWindowProperty(window, cv2.WND_PROP_VISIBLE) < 1:
                return 0
    except cv2.error as error:
        print(f'OpenCV preview error: {error}', file=sys.stderr)
        return 1
    finally:
        camera.release()
        cv2.destroyAllWindows()
        print()


if __name__ == '__main__':
    raise SystemExit(preview())
