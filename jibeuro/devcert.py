"""시연용 자체 서명 인증서 (python run.py --https).

휴대폰 브라우저는 https 주소에서만 현재 위치(GPS)·마이크를 허용합니다. 같은 와이파이에서
http://192.168.x.x 로 열면 막히므로, 이 인증서로 https://192.168.x.x 로 띄웁니다.
처음 열 때 '안전하지 않음' 경고가 나오면 [고급] → [계속]을 누르면 됩니다(시연용).
인증서는 data/runtime/ 에 저장되고 저장소에는 올라가지 않습니다.
"""
import datetime
import ipaddress
import os
import shutil
import subprocess

from .reference import ROOT

DIR = os.path.join(ROOT, "data", "runtime")


def ensure(ip: str):
    """(cert, key) 경로. LAN IP 가 바뀌면 새로 만든다. 만들 수 없으면 None."""
    os.makedirs(DIR, exist_ok=True)
    cert, key, tag = (os.path.join(DIR, n) for n in ("dev-cert.pem", "dev-key.pem", "dev-cert.ip"))
    if os.path.exists(cert) and os.path.exists(key) and os.path.exists(tag) and open(tag).read() == ip:
        return cert, key
    if _with_cryptography(ip, cert, key) or _with_openssl(ip, cert, key):
        with open(tag, "w") as f:
            f.write(ip)
        return cert, key
    return None


def _with_cryptography(ip, cert, key):
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
    except ImportError:
        return False
    k = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "jibeuro-dev")])
    now = datetime.datetime.now(datetime.timezone.utc)
    san = x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                                       x509.IPAddress(ipaddress.ip_address(ip))])
    c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
         .not_valid_after(now + datetime.timedelta(days=365)).add_extension(san, critical=False).sign(k, hashes.SHA256()))
    with open(key, "wb") as f:
        f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    with open(cert, "wb") as f:
        f.write(c.public_bytes(serialization.Encoding.PEM))
    return True


def _with_openssl(ip, cert, key):
    exe = shutil.which("openssl")
    if not exe:
        return False
    r = subprocess.run([exe, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                        "-keyout", key, "-out", cert, "-days", "365", "-subj", "/CN=jibeuro-dev",
                        "-addext", f"subjectAltName=DNS:localhost,IP:127.0.0.1,IP:{ip}"], capture_output=True)
    return r.returncode == 0
