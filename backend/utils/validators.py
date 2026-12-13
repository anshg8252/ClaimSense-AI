"""Validation and sanitization utilities for ClaimSense AI (Hardened)."""
import os
import re
import secrets
import string
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from PIL import Image
from werkzeug.utils import secure_filename

DEFAULT_MAX_IMAGE_PIXELS = 25_000_000


def _resolve_default_max_image_pixels() -> int:
    try:
        from backend.config import Config

        val = int(getattr(Config, "MAX_IMAGE_PIXELS", DEFAULT_MAX_IMAGE_PIXELS))
        return val if val > 0 else DEFAULT_MAX_IMAGE_PIXELS
    except Exception:
        return DEFAULT_MAX_IMAGE_PIXELS


def _resolve_default_max_content_length() -> int:
    try:
        from backend.config import Config

        val = int(getattr(Config, "MAX_CONTENT_LENGTH", 16 * 1024 * 1024))
        return val if val > 0 else 16 * 1024 * 1024
    except Exception:
        return 16 * 1024 * 1024


def _resolve_effective_max_image_pixels(max_pixels: Optional[int] = None) -> int:
    """Resolve effective Pillow pixel cap from explicit arg, active Flask app, or Config."""
    if max_pixels is not None and int(max_pixels) > 0:
        return int(max_pixels)
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            val = current_app.config.get("MAX_IMAGE_PIXELS")
            if val and int(val) > 0:
                return int(val)
    except Exception:
        pass
    default_limit = _resolve_default_max_image_pixels()
    current_pil = getattr(Image, "MAX_IMAGE_PIXELS", None)
    if isinstance(current_pil, int) and 0 < current_pil < default_limit:
        return current_pil
    return default_limit


def configure_pillow_limits(max_pixels: Optional[int] = None) -> int:
    """Apply Pillow MAX_IMAGE_PIXELS cap globally to prevent decompression bombs."""
    limit = _resolve_effective_max_image_pixels(max_pixels)
    Image.MAX_IMAGE_PIXELS = limit
    return limit


def _measure_stream_size(stream) -> Optional[int]:
    """Return stream byte length and rewind to start without consuming content."""
    if not hasattr(stream, "seek") or not hasattr(stream, "tell"):
        return None
    try:
        stream.seek(0, os.SEEK_END)
        size = int(stream.tell())
        stream.seek(0)
        return size
    except Exception:
        try:
            stream.seek(0)
        except Exception:
            pass
        return None


def validate_image_stream(
    stream,
    ext: str,
    *,
    max_size_bytes: Optional[int] = None,
    max_pixels: Optional[int] = None,
) -> Tuple[bool, Optional[str]]:
    """Validate an uploaded image stream before writing anything to disk."""
    ext_lower = (ext or "").strip().lower().lstrip(".")
    if ext_lower not in ALLOWED_IMAGE_EXTENSIONS:
        return (
            False,
            f"Invalid file format '.{ext_lower}'. Allowed formats: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}.",
        )

    size_limit = (
        int(max_size_bytes)
        if max_size_bytes is not None and int(max_size_bytes) > 0
        else _resolve_default_max_content_length()
    )
    byte_size = _measure_stream_size(stream)
    if byte_size is not None:
        if byte_size <= 0:
            return False, "Uploaded image file is empty (0 bytes)."
        if byte_size > size_limit:
            return False, f"Uploaded image exceeds maximum allowed size ({size_limit} bytes)."

    try:
        if hasattr(stream, "seek"):
            stream.seek(0)
        header = stream.read(512)
        if hasattr(stream, "seek"):
            stream.seek(0)
    except Exception:
        return False, "Could not read uploaded image stream."

    if not header:
        return False, "Uploaded image file is empty (0 bytes)."

    if not is_valid_magic_bytes(stream, ext_lower):
        return False, f"Image content signature does not match declared extension '.{ext_lower}'."

    pixel_limit = configure_pillow_limits(max_pixels)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            if hasattr(stream, "seek"):
                stream.seek(0)
            with Image.open(stream) as img:
                width, height = img.size
                if width <= 0 or height <= 0 or (width * height) > pixel_limit:
                    return (
                        False,
                        f"Image pixel dimensions ({width}x{height}) exceed safety limit ({pixel_limit} pixels).",
                    )
                img.verify()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        return (
            False,
            f"Image exceeds maximum allowed pixel dimensions ({pixel_limit} pixels) and was blocked.",
        )
    except Exception as exc:
        return False, f"Corrupt or invalid image file: {exc}"
    finally:
        if hasattr(stream, "seek"):
            try:
                stream.seek(0)
            except Exception:
                pass

    return True, None

# Allowed file extensions per document category
ALLOWED_DOCUMENT_EXTENSIONS = {"pdf", "docx", "png", "jpg", "jpeg"}
ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg"}

# Required form fields
REQUIRED_TEXT_FIELDS = [
    "claimant_name",
    "policy_number",
    "vehicle_number",
    "accident_date",
    "claim_description",
]

# Required upload files
REQUIRED_FILE_FIELDS = [
    "policy_document",
    "claim_form",
    "invoice_document",
    "vehicle_image",
]


def generate_claim_id() -> str:
    """Generates a standardized Claim ID in the format: CLM-YYYYMMDD-XXXX."""
    date_str = datetime.now(timezone.utc).strftime("%Y%m%d")
    chars = string.ascii_uppercase + string.digits
    random_suffix = "".join(secrets.choice(chars) for _ in range(4))
    return f"CLM-{date_str}-{random_suffix}"


def is_valid_claim_id_format(claim_id: str) -> bool:
    """Verifies if a claim ID matches the CLM-YYYYMMDD-XXXX pattern."""
    if not claim_id or not isinstance(claim_id, str):
        return False
    return bool(re.match(r"^CLM-\d{8}-[A-Z0-9]{4}$", claim_id))


def get_file_extension(filename: str) -> str:
    """Returns lowercase file extension without leading dot."""
    if filename and "." in filename:
        return filename.rsplit(".", 1)[1].lower()
    return ""


def validate_claim_form_fields(data: Dict[str, str]) -> Tuple[bool, List[str]]:
    """Validates presence, length, and basic format of required claim text fields."""
    errors = []
    for field in REQUIRED_TEXT_FIELDS:
        value = data.get(field, "").strip() if data.get(field) else ""
        if not value:
            errors.append(f"Missing required field: '{field}'")
        elif len(value) > 2000:
            errors.append(f"Field '{field}' exceeds maximum allowed length.")

    # Validate date format (YYYY-MM-DD or common standard separators)
    accident_date = data.get("accident_date", "").strip() if data.get("accident_date") else ""
    if accident_date:
        valid_date = False
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
            try:
                dt = datetime.strptime(accident_date, fmt)
                # Ensure date is reasonable (not in far future)
                if dt.year < 1990 or dt.year > 2100:
                    break
                valid_date = True
                break
            except ValueError:
                continue
        if not valid_date:
            errors.append(
                f"Invalid date format for 'accident_date': '{accident_date}'. Expected YYYY-MM-DD."
            )

    return (len(errors) == 0, errors)


MAGIC_BYTES = {
    "pdf": [b"%PDF"],
    "jpg": [b"\xff\xd8\xff"],
    "jpeg": [b"\xff\xd8\xff"],
    "png": [b"\x89PNG"],
    "docx": [b"PK\x03\x04"],
}


def is_valid_magic_bytes(stream, ext: str) -> bool:
    """Verifies that the file stream matches known magic byte signatures."""
    signatures = MAGIC_BYTES.get(ext.lower())
    if not signatures:
        return True
    try:
        header = stream.read(512)
        if hasattr(stream, "seek"):
            stream.seek(0)
    except Exception:
        return False
    return any(header.startswith(sig) for sig in signatures)


def validate_claim_files(files_dict) -> Tuple[bool, List[str]]:
    """Validates file presence, extensions, non-zero size, and magic byte signatures."""
    errors = []

    for file_key in REQUIRED_FILE_FIELDS:
        file_obj = files_dict.get(file_key)
        if not file_obj or not file_obj.filename or file_obj.filename.strip() == "":
            errors.append(f"Missing required file: '{file_key}'")
            continue

        filename = file_obj.filename
        ext = get_file_extension(filename)

        if not ext:
            errors.append(f"File '{file_key}' must have a valid file extension.")
            continue

        # Extension check
        if file_key == "vehicle_image":
            if ext not in ALLOWED_IMAGE_EXTENSIONS:
                errors.append(
                    f"File '{file_key}' has invalid format '.{ext}'. Allowed formats: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}."
                )
                continue
        else:
            if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
                errors.append(
                    f"File '{file_key}' has invalid format '.{ext}'. Allowed formats: {', '.join(sorted(ALLOWED_DOCUMENT_EXTENSIONS))}."
                )
                continue

        # File content inspection (0-byte check & signature verification)
        stream = getattr(file_obj, "stream", file_obj)
        if hasattr(stream, "read") and hasattr(stream, "seek"):
            try:
                header = stream.read(512)
                stream.seek(0)
            except Exception as e:
                errors.append(f"Could not read content from '{file_key}'.")
                continue

            if len(header) == 0:
                errors.append(f"File '{file_key}' is empty (0 bytes).")
                continue

            if not is_valid_magic_bytes(stream, ext):
                errors.append(
                    f"File '{file_key}' content signature does not match declared extension '.{ext}'."
                )
                continue

            if file_key == "vehicle_image" or ext in ALLOWED_IMAGE_EXTENSIONS:
                pixel_limit = configure_pillow_limits()
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter("error", Image.DecompressionBombWarning)
                        stream.seek(0)
                        with Image.open(stream) as img:
                            w, h = img.size
                            if w <= 0 or h <= 0 or (w * h) > pixel_limit:
                                errors.append(
                                    f"File '{file_key}' dimensions ({w}x{h}) exceed safety limit ({pixel_limit} pixels)."
                                )
                except (Image.DecompressionBombError, Image.DecompressionBombWarning):
                    errors.append(
                        f"File '{file_key}' exceeds maximum allowed pixel dimensions ({pixel_limit} pixels)."
                    )
                except OSError:
                    # Non-decodable streams with valid magic headers are handled downstream.
                    pass
                finally:
                    try:
                        stream.seek(0)
                    except Exception:
                        pass

    return (len(errors) == 0, errors)


def sanitize_and_resolve_path(base_dir: Path, filename: str) -> Path:
    """Secures filename and prevents path traversal attacks."""
    if not filename or "\x00" in filename:
        filename = f"file_{secrets.token_hex(4)}.bin"

    if ".." in filename or filename.startswith("/") or filename.startswith("\\"):
        raise ValueError(f"Path traversal detected for filename: {filename}")

    clean_name = secure_filename(filename)
    if not clean_name:
        clean_name = f"file_{secrets.token_hex(4)}.bin"

    base_resolved = base_dir.resolve()
    target_path = (base_dir / clean_name).resolve()

    # Verify target stays strictly inside base_dir
    try:
        target_path.relative_to(base_resolved)
    except ValueError:
        raise ValueError(f"Path traversal detected for filename: {filename}")

    return target_path
