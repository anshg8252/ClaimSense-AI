"""Regression tests for ClaimSense AI Application Security Phase 1 hardening."""
import io
import os
import random
import shutil
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from PIL import Image
from werkzeug.middleware.proxy_fix import ProxyFix

# Ensure repository root is importable
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app import create_app
from backend.config import Config
from backend.database.db import init_database, get_db_session, close_engine
from backend.database.models import User, Claim
from backend.services.receipt import validate_vehicle_image
from backend.services.vision.preprocessing import load_and_preprocess_image
from backend.utils.validators import configure_pillow_limits, validate_image_stream


def _make_photographic_jpeg_bytes(width: int = 320, height: int = 240) -> bytes:
    """Create a noisy natural-looking JPEG that satisfies vehicle photo entropy checks."""
    rng = random.Random(42)
    img = Image.new("RGB", (width, height))
    pixels = []
    for y in range(height):
        for x in range(width):
            pixels.append((
                (x * 3 + rng.randint(0, 60)) % 256,
                (y * 5 + rng.randint(0, 60)) % 256,
                ((x + y) * 2 + rng.randint(0, 60)) % 256,
            ))
    img.putdata(pixels)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def _make_synthetic_jpeg_bytes(width: int = 320, height: int = 240) -> bytes:
    """Create a solid-color graphic JPEG rejected by forensic photo validation."""
    img = Image.new("RGB", (width, height), color=(250, 250, 250))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def _make_png_bytes(width: int, height: int) -> bytes:
    """Create a compressed PNG of arbitrary pixel dimensions with tiny byte payload."""
    img = Image.new("RGB", (width, height), color=(120, 140, 160))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class AppSecurityPhase1TestCase(unittest.TestCase):
    """Comprehensive tests for Audit Priorities 1, 2, and 3."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="claimsense_sec1_")
        self.tmp_path = Path(self.test_dir)
        self.db_path = self.tmp_path / "sec_phase1.db"
        self.upload_dir = self.tmp_path / "uploads"
        self.reports_dir = self.tmp_path / "reports"
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.addCleanup(configure_pillow_limits, Config.MAX_IMAGE_PIXELS)

    def tearDown(self):
        close_engine()
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def _build_app(
        self,
        *,
        csrf_enabled: bool = False,
        ratelimit_enabled: bool = False,
        cookie_secure: bool = False,
        max_image_pixels: int = Config.MAX_IMAGE_PIXELS,
        session_lifetime_minutes: int = 480,
    ):
        db_uri = f"sqlite:///{self.db_path.as_posix()}"

        class Phase1SecConfig(Config):
            TESTING = True
            SECRET_KEY = "test-phase1-security-secret-key-32-chars!"
            UPLOAD_FOLDER = self.upload_dir
            REPORTS_FOLDER = self.reports_dir
            DATA_FOLDER = self.tmp_path / "data"
            DATABASE_PATH = self.db_path
            SQLALCHEMY_DATABASE_URI = db_uri
            SESSION_COOKIE_SECURE = cookie_secure
            ENABLE_CSRF_FOR_TESTS = csrf_enabled
            ENABLE_RATELIMIT_FOR_TESTS = ratelimit_enabled
            RATELIMIT_ENABLED = ratelimit_enabled
            RATELIMIT_STORAGE_URI = "memory://"
            MAX_IMAGE_PIXELS = max_image_pixels
            PERMANENT_SESSION_LIFETIME_MINUTES = session_lifetime_minutes
            PERMANENT_SESSION_LIFETIME = timedelta(minutes=session_lifetime_minutes)

        app = create_app(Phase1SecConfig)
        with app.app_context():
            init_database(db_uri)
        return app

    def _seed_user(self, username: str, role: str = "user", is_active: bool = True) -> int:
        with get_db_session() as db:
            user = User(
                username=username,
                email=f"{username}@claimsense.test",
                full_name=f"User {username}",
                role=role,
                is_active=is_active,
            )
            user.set_password("StrongPassword123!")
            db.add(user)
            db.commit()
            return user.id

    def _submit_sample_claim(self, client, headers=None) -> str:
        photo_bytes = _make_photographic_jpeg_bytes()
        payload = {
            "claimant_name": "Phase1 Security Claimant",
            "policy_number": "POL-2026-SEC01",
            "vehicle_number": "KA-01-AB-1234",
            "accident_date": "2026-11-10",
            "claim_description": (
                "While slowing near MG Road junction on 2026-11-10, another vehicle struck "
                "the front bumper and left headlamp causing clear external damage."
            ),
            "policy_document": (io.BytesIO(b"%PDF-1.4 policy document payload"), "policy.pdf"),
            "claim_form": (io.BytesIO(b"%PDF-1.4 claim form payload"), "claim_form.pdf"),
            "invoice_document": (io.BytesIO(b"%PDF-1.4 invoice payload"), "invoice.pdf"),
            "vehicle_image": (io.BytesIO(photo_bytes), "vehicle_damage.jpg"),
        }
        res = client.post(
            "/api/claims",
            data=payload,
            content_type="multipart/form-data",
            headers=headers or {},
        )
        self.assertEqual(res.status_code, 201, res.get_json())
        return res.get_json()["claim_id"]

    # 1. ProxyFix + per-IP rate limiting
    def test_proxy_fix_extracts_forwarded_ip_and_isolates_rate_limits(self):
        app = self._build_app(ratelimit_enabled=True, csrf_enabled=False)
        self.assertIsInstance(app.wsgi_app, ProxyFix)
        self._seed_user("ratelimit_user")

        client = app.test_client()
        # Hit login 10 times from attacker client IP (with forged leftmost XFF entry)
        attacker_headers = {
            "X-Forwarded-For": "203.0.113.99, 198.51.100.10",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "claims.example.com",
        }
        for _ in range(10):
            res = client.post(
                "/api/auth/login",
                json={"identifier": "ratelimit_user", "password": "wrong"},
                headers=attacker_headers,
            )
            self.assertEqual(res.status_code, 401)

        # 11th attempt from same single-hop proxy client IP is rate-limited
        throttled = client.post(
            "/api/auth/login",
            json={"identifier": "ratelimit_user", "password": "wrong"},
            headers=attacker_headers,
        )
        self.assertEqual(throttled.status_code, 429)

        # Different rightmost client IP behind the single Nginx proxy is NOT throttled
        # (even if leftmost forged XFF matches the throttled IP 203.0.113.99)
        separate_client_res = client.post(
            "/api/auth/login",
            json={"identifier": "ratelimit_user", "password": "StrongPassword123!"},
            headers={"X-Forwarded-For": "203.0.113.99, 198.51.100.20"},
        )
        self.assertEqual(separate_client_res.status_code, 200)

    # 2. CSRF cookie Secure flag matches SESSION_COOKIE_SECURE
    def test_csrf_cookie_secure_flag_respects_session_cookie_secure(self):
        app_secure = self._build_app(csrf_enabled=True, cookie_secure=True)
        self._seed_user("cookie_user")
        client_secure = app_secure.test_client()

        for path in ("/api/auth/csrf-token", "/"):
            res = client_secure.get(path)
            self.assertEqual(res.status_code, 200)
            set_cookies = [h for h in res.headers.getlist("Set-Cookie") if "claimsense_csrf_token=" in h]
            self.assertTrue(set_cookies, f"Missing claimsense_csrf_token cookie on {path}")
            self.assertIn("Secure", set_cookies[-1])

        # Also check authenticated request after_request cookie refresh
        csrf_token = client_secure.get("/api/auth/csrf-token").get_json()["csrf_token"]
        login_res = client_secure.post(
            "/api/auth/login",
            json={"identifier": "cookie_user", "password": "StrongPassword123!"},
            headers={"X-CSRFToken": csrf_token},
        )
        self.assertEqual(login_res.status_code, 200)
        set_cookies_after = [
            h for h in login_res.headers.getlist("Set-Cookie") if "claimsense_csrf_token=" in h
        ]
        self.assertTrue(set_cookies_after)
        self.assertIn("Secure", set_cookies_after[-1])

        # With SESSION_COOKIE_SECURE=False (local HTTP testing)
        app_http = self._build_app(csrf_enabled=True, cookie_secure=False)
        client_http = app_http.test_client()
        http_res = client_http.get("/api/auth/csrf-token")
        set_cookies_http = [
            h for h in http_res.headers.getlist("Set-Cookie") if "claimsense_csrf_token=" in h
        ]
        self.assertTrue(set_cookies_http)
        self.assertNotIn("Secure", set_cookies_http[-1])

    # 3. Permanent session lifetime and login session lifecycle
    def test_permanent_session_lifetime_and_login_lifecycle(self):
        app = self._build_app(csrf_enabled=False, session_lifetime_minutes=120)
        self.assertEqual(app.config["PERMANENT_SESSION_LIFETIME"], timedelta(minutes=120))
        self.assertTrue(app.config["SESSION_REFRESH_EACH_REQUEST"])
        self._seed_user("session_user")

        client = app.test_client()
        res = client.post(
            "/api/auth/login",
            json={"identifier": "session_user", "password": "StrongPassword123!"},
        )
        self.assertEqual(res.status_code, 200)

        with client.session_transaction() as sess:
            self.assertTrue(sess.permanent)
            self.assertEqual(sess["username"], "session_user")

        set_cookies = res.headers.getlist("Set-Cookie")
        session_cookies = [c for c in set_cookies if c.startswith(f"{app.config['SESSION_COOKIE_NAME']}=")]
        self.assertTrue(session_cookies)
        self.assertIn("Expires=", session_cookies[-1])

    # 4. Five un-exempted POST claim endpoints require CSRF token
    def test_unexempted_claim_endpoints_enforce_csrf_protection(self):
        app = self._build_app(csrf_enabled=True)
        self._seed_user("csrf_owner")
        client = app.test_client()

        token = client.get("/api/auth/csrf-token").get_json()["csrf_token"]
        login_res = client.post(
            "/api/auth/login",
            json={"identifier": "csrf_owner", "password": "StrongPassword123!"},
            headers={"X-CSRFToken": token},
        )
        self.assertEqual(login_res.status_code, 200)

        # Refresh token after login session rotation
        token = client.get("/api/auth/csrf-token").get_json()["csrf_token"]
        claim_id = self._submit_sample_claim(client, headers={"X-CSRFToken": token})

        # Without X-CSRFToken, all 5 formerly exempt routes MUST return 400 CSRF error
        photo_bytes = _make_photographic_jpeg_bytes()
        post_cases = [
            (
                f"/api/claims/{claim_id}/replace-image",
                {
                    "data": {"vehicle_image": (io.BytesIO(photo_bytes), "replacement.jpg")},
                    "content_type": "multipart/form-data",
                },
            ),
            (f"/api/claims/{claim_id}/analyze-damage", {"json": {}}),
            (f"/api/claims/{claim_id}/analyze-description", {"json": {}}),
            (f"/api/claims/{claim_id}/verify-cross-source", {"json": {}}),
            (f"/api/claims/{claim_id}/verdict", {"json": {}}),
        ]

        for url, kwargs in post_cases:
            res = client.post(url, **kwargs)
            self.assertEqual(res.status_code, 400, f"Expected 400 CSRF failure on {url}, got {res.status_code}")
            body = res.get_json()
            self.assertIn("CSRF", str(body))

        # With valid X-CSRFToken, requests pass CSRF check cleanly
        token = client.get("/api/auth/csrf-token").get_json()["csrf_token"]
        nlp_ok = client.post(
            f"/api/claims/{claim_id}/analyze-description",
            json={},
            headers={"X-CSRFToken": token},
        )
        self.assertEqual(nlp_ok.status_code, 200, nlp_ok.get_json())

        rep_ok = client.post(
            f"/api/claims/{claim_id}/replace-image",
            data={"vehicle_image": (io.BytesIO(_make_photographic_jpeg_bytes()), "replacement.jpg")},
            content_type="multipart/form-data",
            headers={"X-CSRFToken": token},
        )
        self.assertEqual(rep_ok.status_code, 200, rep_ok.get_json())

    # 5. Active-user authorization consistently blocks deactivated users across claim routes
    def test_deactivated_user_rejected_across_claim_endpoints(self):
        app = self._build_app(csrf_enabled=False)
        user_id = self._seed_user("active_then_disabled", role="admin", is_active=True)
        client = app.test_client()

        login_res = client.post(
            "/api/auth/login",
            json={"identifier": "active_then_disabled", "password": "StrongPassword123!"},
        )
        self.assertEqual(login_res.status_code, 200)
        claim_id = self._submit_sample_claim(client)

        # Deactivate user in DB while their browser cookie remains set
        with get_db_session() as db:
            user = db.query(User).filter_by(id=user_id).first()
            user.is_active = False
            db.commit()

        endpoints = [
            ("GET", f"/api/claims/{claim_id}"),
            ("GET", "/api/my-claims"),
            ("GET", "/api/claims/search?q=POL-2026-SEC01"),
            ("GET", "/api/claims/policy/POL-2026-SEC01"),
            ("GET", f"/api/claims/{claim_id}/receipt?format=json"),
            ("GET", f"/api/claims/{claim_id}/status"),
            ("POST", f"/api/claims/{claim_id}/replace-image"),
            ("POST", f"/api/claims/{claim_id}/analyze-damage"),
            ("POST", f"/api/claims/{claim_id}/analyze-description"),
            ("POST", f"/api/claims/{claim_id}/verify-cross-source"),
            ("POST", f"/api/claims/{claim_id}/verdict"),
            ("POST", f"/api/claims/{claim_id}/freeze-report"),
        ]

        for method, url in endpoints:
            # Ensure session keeps attacker's old cookie state across checks
            with client.session_transaction() as sess:
                sess["user_id"] = user_id
                sess["role"] = "admin"
            res = client.open(url, method=method)
            self.assertEqual(res.status_code, 401, f"Expected 401 for deactivated user on {method} {url}")
            with client.session_transaction() as sess:
                self.assertNotIn("user_id", sess, f"Session not cleared on {method} {url}")

    # 6. replace_claim_image performs ALL validation BEFORE writing to disk
    def test_replace_claim_image_does_not_write_to_disk_on_rejected_uploads(self):
        app = self._build_app(csrf_enabled=False, max_image_pixels=500_000)
        self._seed_user("img_owner")
        client = app.test_client()
        client.post("/api/auth/login", json={"identifier": "img_owner", "password": "StrongPassword123!"})
        claim_id = self._submit_sample_claim(client)

        images_dir = self.upload_dir / claim_id / "images"
        baseline_files = sorted(p.name for p in images_dir.iterdir())
        self.assertGreaterEqual(len(baseline_files), 1)

        invalid_uploads = [
            (b"", "empty.jpg"),
            (b"MZ\x90\x00not-a-real-jpeg", "fake_exe.jpg"),
            (b"\xff\xd8\xff\xe0corrupt_jpeg_body", "corrupt.jpg"),
            (_make_synthetic_jpeg_bytes(200, 200), "synthetic_card.jpg"),
            (_make_png_bytes(1000, 1000), "bomb.png"),  # 1,000,000 px > 500,000 limit
        ]

        for payload_bytes, filename in invalid_uploads:
            res = client.post(
                f"/api/claims/{claim_id}/replace-image",
                data={"vehicle_image": (io.BytesIO(payload_bytes), filename)},
                content_type="multipart/form-data",
            )
            self.assertEqual(res.status_code, 400, f"Expected 400 for {filename}, got {res.status_code}")
            current_files = sorted(p.name for p in images_dir.iterdir())
            self.assertEqual(
                current_files,
                baseline_files,
                f"Rejected upload '{filename}' wrote unexpected files to disk: {current_files}",
            )

        # Valid upload writes new replacement image cleanly
        valid_res = client.post(
            f"/api/claims/{claim_id}/replace-image",
            data={"vehicle_image": (io.BytesIO(_make_photographic_jpeg_bytes()), "valid_photo.jpg")},
            content_type="multipart/form-data",
        )
        self.assertEqual(valid_res.status_code, 200, valid_res.get_json())
        after_files = sorted(p.name for p in images_dir.iterdir())
        self.assertGreater(len(after_files), len(baseline_files))
        self.assertTrue(any("valid_photo.jpg" in name for name in after_files))

    # 7. Pillow decompression-bomb guard blocks oversized pixel dimensions
    def test_pillow_decompression_bomb_protection(self):
        configure_pillow_limits(10_000)
        bomb_png = _make_png_bytes(200, 200)  # 40,000 pixels > 10,000 cap

        ok, err = validate_image_stream(io.BytesIO(bomb_png), "png", max_pixels=10_000)
        self.assertFalse(ok)
        self.assertIn("pixel", err.lower())

        validation = validate_vehicle_image(io.BytesIO(bomb_png), filename="bomb.png")
        self.assertFalse(validation["is_valid_vehicle_photo"])
        self.assertEqual(validation["status"], "decompression_bomb")

        with self.assertRaises(ValueError):
            load_and_preprocess_image(bomb_png)

        # Claim submission also blocks oversized images cleanly with 400
        app = self._build_app(csrf_enabled=False, max_image_pixels=10_000)
        self._seed_user("bomb_submitter")
        client = app.test_client()
        client.post("/api/auth/login", json={"identifier": "bomb_submitter", "password": "StrongPassword123!"})
        res = client.post(
            "/api/claims",
            data={
                "claimant_name": "Bomb Test",
                "policy_number": "POL-2026-BOMB1",
                "vehicle_number": "KA-01-XX-9999",
                "accident_date": "2026-11-10",
                "claim_description": "Testing image pixel guard on submission endpoint with valid text.",
                "policy_document": (io.BytesIO(b"%PDF-1.4 policy"), "policy.pdf"),
                "claim_form": (io.BytesIO(b"%PDF-1.4 claim"), "claim.pdf"),
                "invoice_document": (io.BytesIO(b"%PDF-1.4 invoice"), "invoice.pdf"),
                "vehicle_image": (io.BytesIO(bomb_png), "bomb.png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("pixel", str(res.get_json()).lower())

    # 8. Internal metrics and vision model status endpoints require auth & avoid path/OS leaks
    def test_internal_metrics_and_vision_status_restricted(self):
        app = self._build_app(csrf_enabled=False)
        claimant_id = self._seed_user("plain_claimant", role="user")
        assessor_id = self._seed_user("sec_assessor", role="assessor")
        client = app.test_client()

        # Unauthenticated calls rejected with 401
        self.assertEqual(client.get("/api/health/metrics").status_code, 401)
        for vp in ("/api/vision/status", "/api/vision/metrics", "/api/model/status", "/api/phase5/metrics"):
            self.assertEqual(client.get(vp).status_code, 401, f"{vp} must require auth")

        # Standard claimant can view vision status (sanitized), but NOT system metrics (403)
        with client.session_transaction() as sess:
            sess["user_id"] = claimant_id
            sess["role"] = "user"
        self.assertEqual(client.get("/api/health/metrics").status_code, 403)
        vs = client.get("/api/vision/status")
        self.assertEqual(vs.status_code, 200)
        vs_json = vs.get_json()
        self.assertNotIn("model_path", vs_json)
        self.assertIn("model_configured", vs_json)

        # Assessor can view /api/health/metrics, without OS/kernel platform leakage
        with client.session_transaction() as sess:
            sess["user_id"] = assessor_id
            sess["role"] = "assessor"
        hm = client.get("/api/health/metrics")
        self.assertEqual(hm.status_code, 200)
        hm_json = hm.get_json()
        self.assertNotIn("platform", hm_json)
        self.assertIn("queue", hm_json)

    # 9. Production DEBUG override, CORS wildcard prevention, and secret/URL log redaction
    def test_production_debug_override_cors_wildcard_and_log_redaction(self):
        from backend.utils.logger import redact_url_credentials

        redacted = redact_url_credentials("redis://default:SuperSecretRedisPass123@redis:6379/0")
        self.assertNotIn("SuperSecretRedisPass123", redacted)
        self.assertIn("@redis:6379/0", redacted)

        # CORS wildcard must be stripped when supports_credentials=True
        db_uri = f"sqlite:///{self.db_path.as_posix()}"

        class WildcardCorsConfig(Config):
            TESTING = True
            SECRET_KEY = "test-cors-wildcard-secret-key-32chars!"
            UPLOAD_FOLDER = self.upload_dir
            REPORTS_FOLDER = self.reports_dir
            DATA_FOLDER = self.tmp_path / "data"
            DATABASE_PATH = self.db_path
            SQLALCHEMY_DATABASE_URI = db_uri
            CORS_ALLOWED_ORIGINS = "*, https://claims.example.com"

        app = create_app(WildcardCorsConfig)
        with app.app_context():
            init_database(db_uri)
        res = app.test_client().get("/api/health", headers={"Origin": "https://evil.example"})
        self.assertNotEqual(res.headers.get("Access-Control-Allow-Origin"), "*")
        self.assertIsNone(res.headers.get("Access-Control-Allow-Origin"))

        # Dev fallback secret is disallowed in production checks
        self.assertIn("dev-insecure-secret-key-claimsense-ai-local-only", Config.KNOWN_INSECURE_SECRETS)

    # 10. Docker Compose security hardening constraints check
    def test_docker_compose_security_hardening(self):
        compose_text = (ROOT_DIR / "docker-compose.yml").read_text(encoding="utf-8")
        # Parse top-level service blocks cleanly using indentation (stdlib only)
        services = {}
        in_services = False
        current_svc = None
        for line in compose_text.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if line == "services:":
                in_services = True
                continue
            if in_services:
                if not line.startswith(" "):
                    break
                if line.startswith("  ") and not line.startswith("    ") and line.rstrip().endswith(":"):
                    current_svc = line.strip().rstrip(":")
                    services[current_svc] = []
                elif current_svc:
                    services[current_svc].append(line)

        for svc_name in ("redis", "app", "worker", "nginx"):
            self.assertIn(svc_name, services)
            block = "\n".join(services[svc_name])
            self.assertIn("no-new-privileges:true", block, f"{svc_name} missing no-new-privileges")
            self.assertIn("cap_drop:", block, f"{svc_name} missing cap_drop")
            self.assertIn("- ALL", block, f"{svc_name} missing cap_drop ALL")
            self.assertIn("read_only: true", block, f"{svc_name} missing read_only")
            self.assertIn("tmpfs:", block, f"{svc_name} missing tmpfs")
            self.assertIn("mem_limit:", block, f"{svc_name} missing mem_limit")
            self.assertIn("pids_limit:", block, f"{svc_name} missing pids_limit")

        for internal_svc in ("redis", "app", "worker"):
            block = "\n".join(services[internal_svc])
            self.assertNotIn("\n    ports:", "\n" + block, f"{internal_svc} must not publish host ports")


if __name__ == "__main__":
    unittest.main()
