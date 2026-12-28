from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    APP_NAME: str = "QR DineOS"
    ENV: str = "development"
    SECRET_KEY: str = "dev-secret"
    MONGO_URI: str = "mongodb://localhost:27017"
    MONGO_DB: str = "qr_dineos"
    REDIS_URL: str = "redis://localhost:6379/0"

    ADMIN_IDLE_MINUTES: int = 30
    ADMIN_ABSOLUTE_HOURS: int = 8
    KITCHEN_IDLE_MINUTES: int = 120
    KITCHEN_ABSOLUTE_HOURS: int = 12
    CASHIER_IDLE_MINUTES: int = 30
    CASHIER_ABSOLUTE_HOURS: int = 8
    WAITER_IDLE_MINUTES: int = 60
    WAITER_ABSOLUTE_HOURS: int = 10

    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/auth/google/callback"
    ADMIN_GOOGLE_WHITELIST: str = ""
    RESEND_API_KEY: str = ""
    EMAIL_FROM: str = "QR DineOS <noreply@example.com>"
    EVOLUTION_GO_URL: str = "http://localhost:8080"
    EVOLUTION_GO_API_KEY: str = ""
    EVOLUTION_INSTANCE: str = "restaurant"
    N8N_WEBHOOK_SECRET: str = "change-me"
    DEMO_MODE: bool = False
    N8N_WEBHOOK_URL: str = ""
    N8N_ORDER_WEBHOOK_URL: str = ""
    PUBLIC_BASE_URL: str = ""
    OWNER_WHATSAPP: str = ""
    KITCHEN_WHATSAPP: str = ""
    OWNER_EMAIL: str = ""
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    RAZORPAY_WEBHOOK_SECRET: str = ""

    class Config:
        env_file = ".env"


settings = Settings()
