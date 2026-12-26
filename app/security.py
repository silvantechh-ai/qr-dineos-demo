import secrets, hashlib, pyotp
from passlib.context import CryptContext
pwd=CryptContext(schemes=['bcrypt'],deprecated='auto')
def hash_password(p): return pwd.hash(p)
def verify_password(p,h): return pwd.verify(p,h)
def new_token(): return secrets.token_urlsafe(48)
def token_hash(t): return hashlib.sha256(t.encode()).hexdigest()
def new_totp_secret(): return pyotp.random_base32()
def verify_totp(secret,code): return pyotp.TOTP(secret).verify(code,valid_window=1)
def totp_uri(secret,username): return pyotp.TOTP(secret).provisioning_uri(name=username,issuer_name='QR DineOS')
