"""Use MediaPipe face landmarks with MuseTalk's upstream 1.5 renderer."""
import runpy
import sys
from pathlib import Path
from types import ModuleType


def read_imgs(image_paths):
    import cv2

    frames = [cv2.imread(path) for path in image_paths]
    if not frames or any(frame is None for frame in frames):
        raise ValueError('The presenter frames could not be decoded.')
    return frames


def get_landmark_and_bbox(image_paths, _shift=0):
    import cv2
    import mediapipe as mp

    frames = read_imgs(image_paths)
    options = mp.tasks.vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path='models/face_landmarker.task'), num_faces=2,
        running_mode=mp.tasks.vision.RunningMode.VIDEO, min_face_detection_confidence=0.25,
        min_face_presence_confidence=0.25, min_tracking_confidence=0.25,
    )
    boxes = []
    with mp.tasks.vision.FaceLandmarker.create_from_options(options) as detector:
        for index, frame in enumerate(frames):
            height, width = frame.shape[:2]
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            detected = detector.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), index * 40)
            if len(detected.face_landmarks) != 1:
                problem = 'Multiple faces are visible' if detected.face_landmarks else 'A face could not be tracked'
                raise ValueError(f'{problem} at {index / 25:.1f}s. Trim or retake that section.')
            points = detected.face_landmarks[0]
            left = max(0, int(min(point.x for point in points) * width))
            right = min(width, int(max(point.x for point in points) * width) + 1)
            chin = min(height, int(max(point.y for point in points) * height) + 1)
            nose = int(points[4].y * height)
            top = max(0, 2 * nose - chin)
            if min(right - left, chin - top) < 30:
                raise ValueError(f'The face is too small at {index / 25:.1f}s. Move closer or adjust the crop.')
            boxes.append((left, top, right, chin))
    return boxes, frames


if __name__ == '__main__':
    # Python puts this script's folder first on the path, and SutraMotion's own musetalk.py lives there,
    # which would hide the MuseTalk repository's `musetalk` package. Drop that folder before importing it.
    here = Path(__file__).resolve().parent
    sys.path[:] = [entry for entry in sys.path if not entry or Path(entry).resolve() != here]
    sys.path.insert(0, str(Path.cwd()))
    if '--gpu_id' in sys.argv:
        import torch

        if torch.cuda.device_count() != 1:
            raise RuntimeError("MuseTalk requires exactly one visible AMD GPU")
        torch.cuda.set_device(int(sys.argv[sys.argv.index('--gpu_id') + 1]))
    name = 'musetalk.utils.preprocessing'
    preprocessing = ModuleType(name)
    preprocessing.coord_placeholder = (0, 0, 0, 0)
    preprocessing.get_landmark_and_bbox = get_landmark_and_bbox
    preprocessing.read_imgs = read_imgs
    sys.modules[name] = preprocessing
    from musetalk.utils.face_parsing.resnet import Resnet18

    def use_full_parser_checkpoint(_backbone, _pretraining_path):
        # FaceParsing strictly loads the entire trained network, including the backbone.
        # Skip the redundant legacy tar initialization so torch.load stays weights-only.
        return None

    Resnet18.init_weight = use_full_parser_checkpoint
    runpy.run_module('scripts.inference', run_name='__main__')

