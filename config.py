
import os
import cv2
from pathlib import Path


# ==========================================
# PROJECT CONFIGURATION
# ==========================================

BASE_DIR = Path(__file__).resolve().parent

PROJECT_NAME = "PLICKERS_2.0"
DEBUG = False


# ==========================================
# FOLDER CONFIGURATION
# ==========================================

OUTPUT_DIR = BASE_DIR / "output"

QR_FOLDER = OUTPUT_DIR / "qr_codes"

CARD_FOLDER = OUTPUT_DIR / "cards"

LOG_FOLDER = BASE_DIR / "logs"


# ==========================================
# DATABASE CONFIGURATION
# ==========================================

DATABASE_DIR = BASE_DIR / "database"

DATABASE_PATH = Path(os.environ.get("DATABASE_PATH", str(BASE_DIR / "rotqr.db"))).expanduser()

DATABASE_URL = f"sqlite:///{DATABASE_PATH.as_posix()}"


# ==========================================
# QR CODE CONFIGURATION
# ==========================================

QR_VERSION = 1

QR_ERROR_CORRECTION = "M"

QR_BOX_SIZE = 16

QR_BORDER = 4


# ==========================================
# QR CARD CONFIGURATION
# ==========================================

CARD_WIDTH = 900

CARD_HEIGHT = 900

QR_SIZE = 720

CARD_QR_TOP = 120

CARD_DEFAULT_SIZE_CM = 15.5

CARD_MIN_SIZE_CM = 15.5

MARKER_SIZE = 40


# ==========================================
# OPENCV / ARUCO CONFIGURATION
# ==========================================

ARUCO_DICTIONARY = cv2.aruco.DICT_5X5_1000

ARUCO_MARKER_ID = 0  # Student database ID 1 maps to marker ID 0

SUPPORTED_ANSWERS = ["A", "B", "C", "D"]

ORIENTATION_MAPPING = {
    "TOP": "A",
    "RIGHT": "B",
    "BOTTOM": "C",
    "LEFT": "D"
}


# ==========================================
# CAMERA CONFIGURATION
# ==========================================

CAMERA_INDEX = 0

FRAME_WIDTH = 1280

FRAME_HEIGHT = 720

CAMERA_FPS = 30


# ==========================================
# SCANNER CONFIGURATION
# ==========================================

ENABLE_MULTI_CARD_SCANNING = True

ALLOW_DUPLICATE_RESPONSES = False

MIN_QR_CONFIDENCE = 0.5


# ==========================================
# FLASK CONFIGURATION
# ==========================================

HOST = "127.0.0.1"

PORT = 5000

SECRET_KEY = os.environ.get(
    "SECRET_KEY",
    "change-this-development-secret"
)
# ==========================================
# AUTHENTICATOR ENCRYPTION CONFIGURATION
# ==========================================

FERNET_KEY = os.environ.get("FERNET_KEY")


# ==========================================
# CREATE REQUIRED DIRECTORIES
# ==========================================

REQUIRED_DIRECTORIES = [
    OUTPUT_DIR,
    QR_FOLDER,
    CARD_FOLDER,
    LOG_FOLDER,
    DATABASE_DIR
]


def create_directories():
    """Create required project directories."""

    for directory in REQUIRED_DIRECTORIES:
        directory.mkdir(parents=True, exist_ok=True)
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)


# Create folders when configuration is imported.
create_directories()
