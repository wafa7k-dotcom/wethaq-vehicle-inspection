"""
Wethaq — Vehicle Damage Detection (CarDD) training script
-----------------------------------------------------------
Run this on Kaggle Notebook / Google Colab / any machine with a GPU.

1. Install deps:
   pip install ultralytics

2. This script uses cardd.yaml as-is (your uploaded data.yaml), which
   already points to the Kaggle-mounted dataset paths:
     /kaggle/input/cardd-with-yolo-annotations-images-labels/{train,val,test}/images
   -> Run this inside a Kaggle Notebook with the dataset attached, and it
      works with no path edits.
   -> Running locally instead? Edit cardd.yaml's train/val/test lines to
      point at your local image folders (labels must sit in a sibling
      "labels" folder per YOLO convention, e.g. .../train/images and
      .../train/labels).

3. Run:
   python train_cardd.py
"""

from pathlib import Path
from ultralytics import YOLO

# ---- CONFIG -----------------------------------------------------------
YAML_PATH = "cardd.yaml"
MODEL = "yolov8n.pt"                 # nano for fast iteration; try yolov8s/m for accuracy
EPOCHS = 100
IMG_SIZE = 640
BATCH = 16
PROJECT_NAME = "wethaq_cardd"
RUN_NAME = "vehicle_damage_v1"
# ------------------------------------------------------------------------


def main():
    model = YOLO(MODEL)

    model.train(
        data=YAML_PATH,
        epochs=EPOCHS,
        imgsz=IMG_SIZE,
        batch=BATCH,
        project=PROJECT_NAME,
        name=RUN_NAME,
        patience=20,          # early stopping
        device=0,              # GPU 0; use "cpu" if no GPU
        # Augmentation tuned for small-object damage classes (dent/scratch/crack)
        mosaic=1.0,
        mixup=0.1,
        degrees=5.0,
        translate=0.1,
        scale=0.5,
        fliplr=0.5,
    )

    # Validate on the held-out split
    metrics = model.val()
    print(metrics)

    # Export best weights to ONNX for easy integration into Wethaq's inspection pipeline
    best_weights = Path(PROJECT_NAME) / RUN_NAME / "weights" / "best.pt"
    if best_weights.exists():
        YOLO(str(best_weights)).export(format="onnx")
        print(f"Exported ONNX model next to: {best_weights}")


if __name__ == "__main__":
    main()
