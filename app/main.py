from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
import os
from dotenv import load_dotenv

# ----------------------------------------------------
# 🔐 LOAD .ENV
# ----------------------------------------------------
load_dotenv(override=True)

# I messaggi informativi dei nostri moduli (es. "RevenueCat Pro: … Pro fino al …")
# finiscono nei log di Railway.
import logging
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

from app.db import engine
from models import Base

# Routers
from routers import purchase, auth_partner
from routers import auth_admin, admin, payouts_admin, admin_partners
from routers import partner_portal, partner_payments_admin, admin_licenses
from routers import trial_requests, admin_trial_requests, free_tours, admin_free_tours
from routers import free_tours_unsubscribe
from app.free_tours_reminders import start_reminder_loop
from app import play_voided  # rimborsi di Google Play letti da Google (piano B)
from routers import admin_partner_requests, partner_requests
from routers import checkout
from routers import app_licenses  # "Le mie licenze" nell'app
from routers import stripe_webhook  # ✅ Webhooks Stripe
from routers import revenuecat_webhook  # acquisti in app (RevenueCat)
from routers import app_tour_purchases  # acquisto dei tour a tappe in app
from routers import app_audio  # audio ripulito delle tappe
# Chat del sito tolta il 2026-10-20: su voiceguideapp.com risponde IoAlly.

# ----------------------------------------------------
# 🚀 FASTAPI APP
# ----------------------------------------------------
app = FastAPI(
    title="VoiceGuide Backend Sito",
    version="1.0.0",
)

# ----------------------------------------------------
# 🌐 CORS CONFIG
# ----------------------------------------------------
cors_env = os.getenv(
    "CORS_ORIGINS",
    ",".join(
        [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "https://www.voiceguideapp.com",
            "https://voiceguideapp.com",
            "https://voiceguide-admin-production.up.railway.app",
            "https://voiceguide-partner-production.up.railway.app",
        ]
    ),
)

origins = [o.strip() for o in cors_env.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    # Anteprime del sito su Vercel (sito nuovo 2026-12) e sito in locale
    allow_origin_regex=os.getenv(
        "CORS_ORIGIN_REGEX",
        r"^https://nextjs-boilerplate-[a-z0-9-]+\.vercel\.app$|^http://localhost:30[0-9]{2}$",
    ),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ----------------------------------------------------
# 🟢 OPTIONS HANDLER SOLO PER WEBHOOKS
# (evita interferenze/405 sul resto delle route)
# ----------------------------------------------------
@app.options("/webhooks/{path:path}")
async def options_webhooks(path: str):
    return Response(status_code=204)

# ----------------------------------------------------
# 🗄️ DB INIT (SOLO DEV)
# ----------------------------------------------------
if os.getenv("ENV", "dev") == "dev" and os.getenv("DB_AUTO_CREATE") == "1":
    Base.metadata.create_all(bind=engine)

# ----------------------------------------------------
# 🔌 ROUTERS
# ----------------------------------------------------
app.include_router(purchase.router)
app.include_router(auth_partner.router)

app.include_router(auth_admin.router)
app.include_router(admin.router)
app.include_router(payouts_admin.router)
app.include_router(admin_partners.router)

app.include_router(partner_portal.router)
app.include_router(partner_payments_admin.router)
app.include_router(admin_licenses.router)

app.include_router(trial_requests.router)
app.include_router(admin_trial_requests.router)
app.include_router(free_tours.router)
app.include_router(free_tours.app_router)  # Area guide: 3 tour gratis con l'account
app.include_router(admin_free_tours.router)
app.include_router(free_tours_unsubscribe.router)

app.include_router(admin_partner_requests.router)
app.include_router(partner_requests.router)

app.include_router(checkout.router)
app.include_router(app_licenses.router)

app.include_router(stripe_webhook.router)  # ✅ webhooks
app.include_router(revenuecat_webhook.router)  # acquisti in app
app.include_router(app_tour_purchases.router)  # acquisto dei tour in app
app.include_router(app_audio.router)  # audio ripulito delle tappe
app.include_router(play_voided.router)  # rimborsi Google Play (controllo a mano)

# ----------------------------------------------------
# 🏠 BASE
# ----------------------------------------------------
@app.get("/")
def root():
    return {"message": "Backend VoiceGuide Sito attivo e pronto!"}


# Promemoria a 7 giorni per i tour gratuiti non usati (app/free_tours_reminders.py)
@app.on_event("startup")
async def free_tours_reminders():
    if os.getenv("FREE_TOURS_REMINDERS") == "1":
        start_reminder_loop()


# Rimborsi di Google Play ogni 6 ore (app/play_voided.py)
@app.on_event("startup")
async def play_voided_sync():
    play_voided.start_voided_loop()


# Avvisi ai follower: tour nuovi delle guide seguite, ogni 5 minuti (app/follower_alerts.py)
@app.on_event("startup")
async def follower_alerts():
    from app.follower_alerts import start_follower_alerts_loop

    start_follower_alerts_loop()


# "Riprendi da dove eri": promemoria del giorno dopo per i tour lasciati a metà (app/resume_reminders.py)
@app.on_event("startup")
async def resume_reminders():
    from app.resume_reminders import start_resume_reminders_loop

    start_resume_reminders_loop()


@app.get("/health")
def health():
    return {"ok": True}
